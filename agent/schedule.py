"""Publish one video at each time in PUBLISH_TIMES.

mode "approved": only videos that a person approved, in the order of approval.
mode "full": approved videos first, then videos that passed the agent's own review, and it makes a new one if none is left.
"""
import time
from datetime import datetime, timedelta

from . import audience, config, db, locks

WINDOW = 3600  # a slot that was missed is still used for this many seconds
MODES = ("approved", "full")


def approve(video_id: int) -> None:
    """A person watched this video and wants it published. Counts as one human step for each video."""
    rows = db.query("SELECT status FROM videos WHERE id=?", video_id)
    if not rows or rows[0]["status"] != "ready":
        raise RuntimeError(f"Video {video_id} is not waiting for a decision.")
    if db.query("SELECT 1 FROM approvals WHERE video_id=?", video_id):
        return
    db.insert("approvals", video_id=video_id, at=db.now(), failed=0, error="")
    log_approval(video_id)


def log_approval(video_id: int) -> None:
    if not db.query("SELECT 1 FROM steps WHERE video_id=? AND step='approve video'", video_id):
        db.step("approve video", "human", video_id)


def withdraw(video_id: int) -> None:
    with locks.hold("upload", "changing the queue"):  # not while this video is being uploaded
        db.execute("DELETE FROM approvals WHERE video_id=?", video_id)


def decline(video_id: int) -> None:
    with locks.hold("upload", "changing the queue"):
        if not db.query("SELECT 1 FROM videos WHERE id=? AND status='ready'", video_id):
            raise RuntimeError(f"Video {video_id} is not waiting for a decision.")
        db.execute("DELETE FROM approvals WHERE video_id=?", video_id)
        db.update("videos", video_id, status="declined")
    db.step("reject video", "human", video_id)


def restore(video_id: int) -> None:
    db.execute("UPDATE videos SET status='ready' WHERE id=? AND status='declined'", video_id)


def queue() -> list[dict]:
    """Approved videos, next one first. One that failed to upload goes behind the others."""
    return db.query("SELECT v.*, a.at AS approved_at, a.failed, a.error FROM approvals a JOIN videos v ON v.id=a.video_id "
                    "WHERE v.status='ready' ORDER BY a.failed, a.at, a.video_id")


def undecided() -> list[dict]:
    return db.query("SELECT * FROM videos WHERE status='ready' AND id NOT IN (SELECT video_id FROM approvals) ORDER BY id")


def slots(day: datetime) -> list[tuple[str, datetime]]:
    times = sorted(datetime.strptime(t, "%H:%M").time() for t in config.PUBLISH_TIMES)
    dues = [datetime.combine(day.date(), t) for t in times]
    return [(f"slot {d:%Y-%m-%d %H:%M}", d) for d in dues]


def is_open(key: str, due: datetime, now: datetime) -> bool:
    return 0 <= (now - due).total_seconds() < WINDOW and not db.get_setting(key)


def upcoming(count: int, now: datetime | None = None) -> list[datetime]:
    """When the next videos would go out, within the daily limit."""
    from . import publish
    now, out = now or datetime.now(), []
    if config.MAX_PER_DAY < 1 or not config.PUBLISH_TIMES:
        return out
    for n in range(400):
        day, left = now + timedelta(days=n), config.MAX_PER_DAY - (publish.published_today() if n == 0 else 0)
        for key, due in slots(day):
            if len(out) == count:
                return out
            if left > 0 and (due > now or is_open(key, due, now)):
                out.append(max(due, now))
                left -= 1
    return out


def tick(mode: str, now: datetime | None = None) -> None:
    """Use the slots that are due. Called every few seconds."""
    from . import graph, publish
    now = now or datetime.now()
    for key, due in slots(now):
        if not is_open(key, due, now):
            continue
        if publish.published_today() >= config.MAX_PER_DAY:
            db.set_setting(key, "done")
            print(f"{now:%H:%M} today's maximum of {config.MAX_PER_DAY} is reached")
            continue
        line = queue()
        try:
            if line:
                db.set_setting(key, "done")  # marked first, so a crash cannot publish twice
                try:
                    print(publish.publish(line[0]["id"], "approved"))
                except Exception as e:
                    db.execute("UPDATE approvals SET failed=failed+1, error=? WHERE video_id=?", locks.short(e), line[0]["id"])
                    raise
            elif mode == "approved":
                db.set_setting(key, "done")
                print(f"{now:%H:%M} no approved video is waiting, so nothing was published")
            else:
                # Only videos that the agent made and passed. Starter videos always wait for a person.
                ready = db.query("SELECT id FROM videos v WHERE status='ready' AND source='agent' AND audience=? AND 1=(SELECT passed "
                                 "FROM reviews WHERE video_id=v.id ORDER BY id DESC LIMIT 1) ORDER BY id LIMIT 1", audience.chosen()["id"])
                if ready:
                    db.set_setting(key, "done")
                    print(publish.publish(ready[0]["id"]))
                else:
                    with locks.hold("make", "making a video for the schedule"):
                        db.set_setting(key, "done")
                        print(graph.run().get("outcome"))
        except locks.Busy as e:
            if db.get_setting(key):
                print(f"  this slot failed: {e}")
                db.step("autopilot slot failed", detail=str(e)[:300])
            return  # videos are being made now. Look again soon, while the slot is open.
        except Exception as e:
            print(f"  this slot failed: {locks.short(e)}")
            db.step("autopilot slot failed", detail=locks.short(e)[:300])


def run(mode: str) -> None:
    """Keep the schedule until somebody stops it."""
    from . import publish, review
    if mode not in MODES:
        raise RuntimeError(f"Unknown mode {mode}.")
    if not db.get_setting("channel_id"):
        raise RuntimeError("Sign in to YouTube first.")
    if mode == "full" and not config.AUTO_PUBLISH:
        raise RuntimeError("Set AUTO_PUBLISH=true in .env first. This mode publishes without asking you.")
    if mode == "full" and not review.trusted():
        raise RuntimeError("The reviewer must pass its trial first.")
    with locks.hold("autopilot", "publishing on schedule"):
        locks.note("autopilot", mode=mode)
        db.step("turn on schedule", "human", detail=mode)
        print(f"The schedule is on, {'only for approved videos' if mode == 'approved' else 'without asking you'}. "
              f"Times: {', '.join(config.PUBLISH_TIMES)}. Press Ctrl+C to stop.")
        last_measure = 0.0
        while not locks.stopping("autopilot"):
            tick(mode)
            if time.time() - last_measure > 3600:
                last_measure = time.time()
                try:
                    print(f"{datetime.now():%H:%M} measured {publish.measure()} videos")
                except Exception as e:
                    print(f"  could not measure: {locks.short(e)}")
            for _ in range(15):
                if locks.stopping("autopilot"):
                    break
                time.sleep(2)
        print("The schedule is off.")
