"""Choose the next topic and hook from real results. Few videos means mostly exploring."""
import json
import math

from . import config, db

FACTS = json.loads((config.ROOT / "knowledge" / "facts.json").read_text(encoding="utf-8"))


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


def choose() -> dict:
    rows = results()
    made = db.query("SELECT topic, hook_style FROM videos ORDER BY id DESC")
    pick, table = {}, {}
    for key, arms in (("topic", list(FACTS["topics"])), ("hook_style", list(config.HOOK_STYLES))):
        used = [m[key] for m in made]
        scored = []
        for a in arms:
            s, n = score(a, key, rows)
            # Made but not measured yet still counts as tried; the last one used is not repeated.
            s -= 0.5 * (used.count(a) - n) + (1.0 if used[:1] == [a] else 0)
            scored.append((round(s, 3), a, n))
        scored.sort(key=lambda x: -x[0])
        pick[key], table[key] = scored[0][1], [{"option": a, "score": s, "measured_videos": n} for s, a, n in scored]
    best = max(rows, key=lambda r: r["views_per_hour"], default=None)
    return {**pick, "scores": table, "based_on_videos": len(rows),
            "best_so_far": {"title": best["title"], "views_per_hour": round(best["views_per_hour"], 1)} if best else None}
