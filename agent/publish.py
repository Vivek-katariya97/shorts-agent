import json
import time

from . import config, create, db, locks, predict, review, schedule, strategy, youtube

FOOTER = "\n\nMade with an AI agent I built."


def published_today() -> int:
    return db.query("SELECT COUNT(*) n FROM videos WHERE status IN ('published','uploaded') "
                    "AND date(published_at,'localtime')=date('now','localtime')")[0]["n"]


def retitle(video_id: int, title: str) -> None:
    """Change the title of a video that is not published yet. Logged as human work."""
    title = title.strip()
    rows = db.query("SELECT * FROM videos WHERE id=?", video_id)
    if not rows:
        raise RuntimeError(f"There is no video {video_id}.")
    v = rows[0]
    if v["status"] != "ready":
        raise RuntimeError(f"Video {video_id} is '{v['status']}'. Only a video that is 'ready' can be renamed here.")
    if not 0 < len(title) <= 100:
        raise RuntimeError("A YouTube title needs 1 to 100 characters.")
    extra = create.numbers(title) - create.numbers(strategy.fact_text(v["topic"])) - create.numbers(v["title"])
    if extra:
        raise RuntimeError(f"These numbers are not in the facts: {sorted(extra)}.")
    db.update("videos", video_id, title=title, script={**json.loads(v["script"]), "title": title})
    db.step("change title", "human", video_id, detail=f"was: {v['title']}")
    print(f"  video {video_id} is now: {title}")


def publish(video_id: int, actor: str = "agent") -> str:
    """actor: "human" publishes now, "approved" was approved earlier, "agent" needs the agent's own review."""
    with locks.hold("upload", f"publishing video {video_id}", wait=600):
        return _publish(video_id, actor)


def _publish(video_id: int, actor: str) -> str:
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
    if actor == "approved" and not db.query("SELECT 1 FROM approvals WHERE video_id=?", video_id):
        raise RuntimeError(f"Video {video_id} is no longer approved.")
    if actor == "agent":
        checked = review.latest(video_id)
        if not checked or not checked["passed"]:
            raise RuntimeError(f"Video {video_id} has not passed the agent's review, so it was not published.")
        if not review.trusted():
            raise RuntimeError(f'The reviewer has not passed its trial yet. Run ".venv\\Scripts\\python -m agent trial {video_id}" first.')
    predict.before_publishing(video_id)
    script = json.loads(v["script"])
    started = time.time()
    source = strategy.topic(v["topic"]).get("source") if v["topic"] else None
    r = youtube.upload(v["path"], v["title"], script["description"] + (f"\n\nSource: {source}" if source else "") + FOOTER, script["tags"])
    db.update("videos", video_id, youtube_id=r["id"], privacy=r["privacy"], published_at=db.now(),
              status="published" if r["privacy"] == "public" else "uploaded")
    if actor == "human":
        schedule.log_approval(video_id)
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
    predict.judge()
    db.step("measure views", seconds=time.time() - started, detail=f"{count} videos")
    return count
