"""Say how a Short will do before it is published, then check it against the real views.

The prediction is stored before the upload and is never changed. After 24 hours code compares it with the real views
and with a simple guess. The miss corrects the next prediction and helps to choose the next topic and hook.
"""
import json
import math
import statistics
from datetime import datetime, timezone

from . import audience, db, llm, strategy

HOURS = 24


def views_at(video_id: int, hours: float = HOURS) -> float | None:
    """Views at this age, on a straight line between the two nearest measurements. None while it is too early."""
    v = db.query("SELECT published_at FROM videos WHERE id=?", video_id)
    if not v or not v[0]["published_at"]:
        return None
    start, before = datetime.fromisoformat(v[0]["published_at"].replace("Z", "+00:00")), (0.0, 0)
    for m in db.query("SELECT taken_at, views FROM metrics WHERE video_id=? ORDER BY id", video_id):
        age = (datetime.fromisoformat(m["taken_at"]) - start).total_seconds() / 3600
        if age >= hours:
            share = (hours - before[0]) / max(age - before[0], 1e-6)
            return before[1] + share * (m["views"] - before[1])
        before = (max(age, 0.0), m["views"])
    return None


def miss(actual: float, predicted: float) -> float:
    """Above 0 means better than predicted. 0.7 is about double."""
    return math.log((actual + 10) / (predicted + 10))


def history() -> list[dict]:
    """Published videos for this audience whose first 24 hours are known, oldest first."""
    rows = db.query("SELECT v.id, v.title, v.topic, v.hook_style, p.mid, p.low, p.high, p.actual, p.baseline FROM videos v "
                    "LEFT JOIN predictions p ON p.video_id=v.id WHERE v.published_at IS NOT NULL AND v.audience=? ORDER BY v.published_at", audience.current()["id"])
    out = []
    for r in rows:
        actual = r["actual"] if r["actual"] is not None else views_at(r["id"])
        if actual is not None:
            out.append({**r, "actual": round(actual), "miss": miss(actual, r["mid"]) if r["mid"] is not None else None})
    return out


def lines(past: list[dict]) -> str:
    return "\n".join(f"- {p['title']} (hook {p['hook_style']}): {p['actual']:,} views in {HOURS} hours"
                     + (f", predicted {p['mid']:,}" if p["mid"] is not None else "") for p in past[-12:]) or "none yet"


def correction(past: list[dict]) -> float:
    """Usual miss so far, pulled toward 1 while there are few videos."""
    misses = [p["miss"] for p in past if p["miss"] is not None]
    return math.exp(sum(misses) / (len(misses) + 2)) if misses else 1.0


def before_publishing(video_id: int) -> dict | None:
    """Store a prediction once. Never raises, because a missing prediction must not stop a video."""
    if db.query("SELECT video_id FROM predictions WHERE video_id=?", video_id):
        return None
    v = db.query("SELECT * FROM videos WHERE id=?", video_id)[0]
    with audience.keep(v["audience"]):
        script, past = json.loads(v["script"]), history()
    schema = {"type": "object", "required": ["low", "expected", "high", "why", "biggest_doubt"], "properties": {
        "low": {"type": "integer"}, "expected": {"type": "integer"}, "high": {"type": "integer"},
        "why": {"type": "string"}, "biggest_doubt": {"type": "string"}}}
    try:
        about = strategy.topic(v["topic"]) if v["topic"] else {}
        opening = " ".join(s["say"] for s in (script.get("shots") or script.get("scenes") or [])[:3])
        p = llm.ask_json("predict views", (
            f"Predict how many views this YouTube Short gets in its first {HOURS} hours. The channel is a few days old and has "
            "almost no subscribers. Most Shorts on such channels stay small, and a few take off, so be sober. Give low, "
            "expected and high, where the real number should land between low and high 8 times out of 10. why: at most 20 "
            "words. biggest_doubt: what would most likely make you wrong, at most 15 words.\n\n"
            f"Title: {v['title']}\nOpening: {opening}\nHook: {v['hook_style']}\nTopic signal: {about.get('heat') or 'none'}\n\n"
            f"Earlier videos of this channel:\n{lines(past)}"), schema, 0.2)
        factor = correction(past)
        low, mid, high = (max(0, round(x * factor)) for x in sorted((p["low"], p["expected"], p["high"])))
        known = [x["actual"] for x in past]
        db.insert("predictions", video_id=video_id, at=db.now(), low=low, mid=mid, high=high, why=p["why"], doubt=p["biggest_doubt"],
                  baseline=round(statistics.median(known)) if known else None, factor=round(factor, 2))
        db.step("predict views", "agent", video_id, detail=f"{low} to {high}")
        print(f"  prediction for {HOURS} hours: about {mid:,} views ({low:,} to {high:,}). {p['why']}")
        return {"low": low, "mid": mid, "high": high}
    except Exception as e:
        print(f"  no prediction this time ({type(e).__name__})")
        return None


def judge() -> int:
    """Fill in the real views for predictions that are old enough."""
    count = 0
    for p in db.query("SELECT video_id FROM predictions WHERE actual IS NULL"):
        actual = views_at(p["video_id"])
        if actual is not None:
            db.execute("UPDATE predictions SET actual=?, judged_at=? WHERE video_id=?", round(actual), db.now(), p["video_id"])
            count += 1
    return count


def surprise(key: str, arm: str, past: list[dict]) -> float:
    """How much better than predicted this hook does, pulled toward 0 while there are few videos."""
    mine = [p["miss"] for p in past if p[key] == arm and p["miss"] is not None]
    return sum(mine) / (len(mine) + 2)
