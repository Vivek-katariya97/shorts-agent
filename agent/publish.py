import json
import time

from . import config, db, youtube

FOOTER = "\n\nMade with an AI agent I built."


def published_today() -> int:
    return db.query("SELECT COUNT(*) n FROM videos WHERE status IN ('published','uploaded') "
                    "AND date(published_at,'localtime')=date('now','localtime')")[0]["n"]


def publish(video_id: int, actor: str = "agent") -> str:
    rows = db.query("SELECT * FROM videos WHERE id=?", video_id)
    if not rows:
        raise RuntimeError(f"There is no video {video_id}.")
    v = rows[0]
    if v["youtube_id"]:
        raise RuntimeError(f"Video {video_id} is already uploaded: https://youtu.be/{v['youtube_id']}")
    if v["status"] != "ready":
        raise RuntimeError(f"Video {video_id} is '{v['status']}', not ready to publish.")
    if published_today() >= config.MAX_PER_DAY:
        raise RuntimeError(f"Daily maximum of {config.MAX_PER_DAY} reached.")
    script = json.loads(v["script"])
    started = time.time()
    r = youtube.upload(v["path"], v["title"], script["description"] + FOOTER, script["tags"])
    db.update("videos", video_id, youtube_id=r["id"], privacy=r["privacy"], published_at=db.now(),
              status="published" if r["privacy"] == "public" else "uploaded")
    if actor == "human":
        db.step("approve video", "human", video_id)
    db.step("publish video", "agent", video_id, time.time() - started, r["privacy"])
    url = f"https://youtube.com/shorts/{r['id']}"
    print(f"  uploaded: {url} ({r['privacy']})")
    if r["privacy"] != config.PRIVACY:
        print(f"  WARNING: YouTube set this video to {r['privacy']}, not {config.PRIVACY}. "
              "Check its visibility and your upload defaults in YouTube Studio.")
    return url


def measure(yt=None) -> int:
    """Store a new row of views, likes and comments for every uploaded video."""
    vids = db.query("SELECT id, youtube_id, status FROM videos WHERE youtube_id IS NOT NULL")
    if not vids:
        return 0
    started, count = time.time(), 0
    yt = yt or youtube.reader()
    by_id = {v["youtube_id"]: v for v in vids}
    for batch in youtube.chunks(list(by_id)):
        for item in yt.videos().list(part="statistics,status", id=",".join(batch)).execute().get("items", []):
            v, s = by_id[item["id"]], item["statistics"]
            db.insert("metrics", video_id=v["id"], taken_at=db.now(), views=int(s.get("viewCount", 0)),
                      likes=int(s.get("likeCount", 0)), comments=int(s.get("commentCount", 0)))
            privacy = item["status"]["privacyStatus"]
            db.update("videos", v["id"], privacy=privacy, status="published" if privacy == "public" else "uploaded")
            count += 1
    db.step("measure views", seconds=time.time() - started, detail=f"{count} videos")
    return count
