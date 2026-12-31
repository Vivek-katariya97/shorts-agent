"""Choose the next topic and hook from real results. Few videos means mostly exploring."""
import json
import math

from . import audience, config, db

FACTS = json.loads((config.ROOT / "knowledge" / "facts.json").read_text(encoding="utf-8"))


def topic(key: str) -> dict:
    """title, facts, and for some topics: kind (story, howto or trend), name, source, hook."""
    if key in FACTS["topics"]:
        return {"kind": "story", **FACTS["topics"][key]}
    rows = db.query("SELECT * FROM topics WHERE key=?", key)
    if not rows:
        raise RuntimeError(f"Unknown topic {key}.")
    return {**rows[0], "facts": json.loads(rows[0]["facts"]), "kind": "trend"}


def fact_text(key: str) -> str:
    """Everything whose numbers a script may use."""
    t = topic(key)
    text = " ".join([*t["facts"], t.get("name") or ""])
    return text + " " + text.replace(".000", "000")


def results() -> list[dict]:
    """Published videos with their latest views and views per hour."""
    rows = db.query("""
        SELECT v.*, m.views, m.likes, m.comments, m.taken_at,
               MAX(1.0, (julianday(m.taken_at) - julianday(v.published_at)) * 24) AS hours
        FROM videos v JOIN metrics m ON m.id = (SELECT id FROM metrics WHERE video_id = v.id ORDER BY id DESC LIMIT 1)
        WHERE v.status = 'published'""")
    for r in rows:
        r["views_per_hour"] = r["views"] / r["hours"]
    return rows


def score(arm: str, key: str, rows: list[dict]) -> tuple[float, int]:
    """Mean log views per hour pulled toward the overall mean, plus a bonus for untried options."""
    logs = {r["id"]: math.log1p(r["views_per_hour"]) for r in rows}
    overall = sum(logs.values()) / len(logs) if logs else 0.0
    mine = [logs[r["id"]] for r in rows if r[key] == arm]
    mean = (sum(mine) + 2 * overall) / (len(mine) + 2)
    return mean + math.sqrt(math.log(len(rows) + 2) / (len(mine) + 1)), len(mine)


def choose(avoid: list[str] = ()) -> dict:
    """avoid: topics that this batch already used."""
    from . import predict
    who = audience.current()
    rows, past = [r for r in results() if r["audience"] == who["id"]], predict.history()
    made = db.query("SELECT topic, hook_style, status FROM videos WHERE audience=? ORDER BY id DESC", who["id"])
    pick, table = {}, {}
    arms_of_topic = list(FACTS["topics"])
    if config.TOPICS == "trends" or who["id"] != 1:  # knowledge/facts.json is about building AI agents
        from . import trends
        done = {m["topic"] for m in made if m["status"] not in ("failed", "rejected")} | set(avoid)
        first = [k for k, t in FACTS["topics"].items() if t.get("first") and k not in done and who["id"] == 1]
        arms_of_topic = [first[0] if first else trends.next_topic()]  # never one that already has a video
    else:
        arms_of_topic = [t for t in arms_of_topic if t not in avoid] or arms_of_topic
    for key, arms in (("topic", arms_of_topic), ("hook_style", list(config.HOOK_STYLES))):
        used = [m[key] for m in made]
        scored = []
        for a in arms:
            s, n = score(a, key, rows)
            s += predict.surprise(key, a, past)
            # Made but not measured yet still counts as tried; the last one used is not repeated.
            s -= 0.5 * (used.count(a) - n) + (1.0 if used[:1] == [a] else 0)
            scored.append((round(s, 3), a, n))
        scored.sort(key=lambda x: -x[0])
        pick[key], table[key] = scored[0][1], [{"option": a, "score": s, "measured_videos": n} for s, a, n in scored]
    pick["hook_style"] = topic(pick["topic"]).get("hook") or pick["hook_style"]
    best = max(rows, key=lambda r: r["views_per_hour"], default=None)
    return {**pick, "scores": table, "based_on_videos": len(rows), "past": predict.lines(past),
            "best_so_far": {"title": best["title"], "views_per_hour": round(best["views_per_hour"], 1)} if best else None}
