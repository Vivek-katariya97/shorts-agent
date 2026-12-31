"""Turn the agent's own log into something a person can follow. Nothing here writes to the database."""
import json
from datetime import datetime, timezone

from agent import config, db, locks, schedule

STAGES = [("research", "Research"), ("learn", "Learn"), ("choose", "Choose"), ("write", "Write"), ("check", "Check"),
          ("make", "Make"), ("review", "Review"), ("publish", "Publish"), ("measure", "Measure")]
NOT_COUNTED = db.NOT_COUNTED
MAX_DRAFTS = config.MAX_DRAFTS
STEPS_PER_VIDEO = 5  # choose, write, check, make and publish, when the first draft passes
GOAL = 90

# step: (stage, what it says when the agent did it, what it says when a person did it)
STEPS = {
    "research accounts": ("research", "Researched new channels", "Researched new channels by hand"),
    "start videos": ("choose", "Started new videos", "A person asked for new videos"),
    "change audience": ("research", "Changed the audience", "A person changed the audience"),
    "turn on schedule": ("publish", "Turned on the schedule", "A person turned on the schedule"),
    "learn patterns": ("learn", "Learned what works for them", "Wrote the playbook by hand"),
    "choose topic and hook": ("choose", "Chose a topic and an opening", "Chose the topic"),
    "write script": ("write", "Wrote a script", "A person wrote the script"),
    "check quality": ("check", "Checked the script", "A person checked the script"),
    "reject drafts": ("check", "Dropped the video", "A person dropped the video"),
    "make video": ("make", "Made the video", "A person made the video"),
    "review video": ("review", "Watched the finished video", "A person watched the video"),
    "predict views": ("publish", "Predicted the views before publishing", "A person predicted the views"),
    "change title": ("review", "Changed the title", "A person changed the title"),
    "record voice": ("review", "Recorded the voice", "A person recorded the voice"),
    "reject video": ("review", "Rejected the video", "A person rejected the video"),
    "approve video": ("review", "Approved the video", "A person approved the video"),
    "publish video": ("publish", "Published on YouTube", "A person published the video"),
    "autopilot slot failed": ("publish", "Missed a publishing time", "Missed a publishing time"),
    "measure views": ("measure", "Counted the views", "A person counted the views"),
}


def parse(text: str | None) -> dict:
    try:
        value = json.loads(text or "{}")
    except ValueError:
        return {}
    return value if isinstance(value, dict) else {}


def ago(at: str) -> str:
    seconds = max(0, (datetime.now(timezone.utc) - datetime.fromisoformat(at)).total_seconds())
    for size, unit in ((86400, "day"), (3600, "hour"), (60, "minute")):
        if seconds >= size:
            n = int(seconds // size)
            return f"{n} {unit}{'s' if n > 1 else ''} ago"
    return "just now"


def clock(at: str) -> str:
    """Local time of the computer that runs the dashboard."""
    t = datetime.fromisoformat(at).astimezone()
    return f"{t.day} {t:%b}, {t.hour % 12 or 12}:{t:%M %p}"


def took(seconds: float | None) -> str:
    if not seconds or seconds < 1:
        return ""
    return f"{seconds:.0f} seconds" if seconds < 90 else f"{seconds / 60:.0f} minutes"


def signature() -> tuple:
    """Changes whenever the agent logs something, so the page knows when to refresh."""
    r = db.query("SELECT (SELECT MAX(id) FROM steps) s, (SELECT MAX(id) FROM metrics) m, (SELECT MAX(id) FROM insights) i, "
                 "(SELECT COUNT(*) FROM accounts WHERE qualified=1) a, (SELECT value FROM settings WHERE key='audience') who, "
                 "(SELECT group_concat(id || status || title) FROM videos) v")[0]
    waiting = db.query("SELECT COUNT(*) n, SUM(failed) f FROM approvals")[0]
    jobs = [(s["on"], s["lost"], s["stopping"], s.get("what"), s.get("ended")) for s in map(locks.status, locks.NAMES)]
    return (*r.values(), *waiting.values(), *jobs)


def runs() -> list[dict]:
    """Group the steps by video. The first steps of a run are logged before the video has a number."""
    videos = {v["id"]: v for v in db.query("SELECT * FROM videos ORDER BY id")}
    out: dict = {}
    unfinished: list[dict] = []
    current = None
    for s in db.query("SELECT * FROM steps ORDER BY id"):
        if s["step"] == "choose topic and hook":
            current = {"steps": [s], "video": None}
            unfinished.append(current)
        elif s["video_id"] is None:
            if current and s["step"] in ("write script", "check quality"):
                current["steps"].append(s)
        elif current and s["step"] in ("make video", "reject drafts") and s["video_id"] not in out:
            unfinished.remove(current)
            out[s["video_id"]] = {"steps": current["steps"] + [s], "video": videos.get(s["video_id"])}
            current = None
        else:
            out.setdefault(s["video_id"], {"steps": [], "video": videos.get(s["video_id"])})["steps"].append(s)
    # A video that is still rendering, or that failed, never logged "make video". Match it by topic and time.
    for r in unfinished:
        first = r["steps"][0]
        for v in videos.values():
            if v["id"] not in out and v["topic"] == first["detail"].rsplit("/", 1)[0] and v["created_at"] >= first["at"]:
                r["video"] = v
                out[v["id"]] = r
                break
    return sorted([*out.values(), *(r for r in unfinished if not r["video"])], key=lambda r: r["steps"][0]["id"])


def name(run: dict) -> str:
    if run["video"]:
        return f"Video {run['video']['id']}: {run['video']['title']}"
    return "Unfinished run: " + run["steps"][0]["detail"].rsplit("/", 1)[0].replace("-", " ")


def events(steps: list[dict]) -> list[dict]:
    """One entry for each step. View checks in a row become one entry."""
    titles = {v["id"]: v["title"] for v in db.query("SELECT id, title FROM videos")}
    out: list[dict] = []
    for s in steps:
        stage, by_agent, by_person = STEPS.get(s["step"], ("review", s["step"].capitalize(), s["step"].capitalize()))
        human = s["actor"] == "human"
        detail = s["detail"] or ""
        ok = True
        if s["step"] == "check quality" and not human:
            ok = detail == "passed" or detail.startswith("best of")
            detail = "It passed every check." if ok else "Sent back to be fixed: " + detail
        elif s["step"] == "choose topic and hook" and "/" in detail:
            topic, hook = detail.rsplit("/", 1)
            detail = f"Topic: {topic.replace('-', ' ')}. Opening style: {hook}."
        elif s["step"] == "review video":
            ok = detail == "passed"
            detail = "It passed the agent's own review." if ok else "Stopped: " + detail
        elif s["step"] == "predict views" and detail:
            detail = f"Expected in 24 hours: {detail} views."
        elif s["step"] == "make video" and detail:
            detail = f"The video is {detail.rstrip('s')} seconds long."
        elif s["step"] == "write script" and human:
            detail = f"Starter script: {detail}" if detail else ""
        elif s["step"] == "publish video" and detail:
            detail = f"Visibility: {detail}."
        elif s["step"] == "measure views":
            detail = ""
        if out and s["step"] == "measure views" and out[-1]["step"] == s["step"]:
            out[-1].update(times=out[-1]["times"] + 1, when=clock(s["at"]), id=s["id"])
            out[-1]["detail"] = f"{out[-1]['times']} times in a row."
            continue
        out.append({"id": s["id"], "step": s["step"], "stage": stage, "human": human, "ok": ok, "times": 1,
                    "title": by_person if human else by_agent, "detail": detail, "when": clock(s["at"]),
                    "took": took(s["seconds"]), "video": titles.get(s["video_id"], "")})
    return out


def when(t: datetime) -> str:
    """Today, 6:30 PM"""
    days = (t.date() - datetime.now().date()).days
    day = {0: "Today", 1: "Tomorrow"}.get(days, f"{t.day} {t:%b}")
    return f"{day}, {t.hour % 12 or 12}:{t:%M %p}"


def state() -> dict:
    """The log says what came last. The locks say what runs now."""
    s = logged_state()
    make, upload, auto = (locks.status(n) for n in locks.NAMES)
    if make["on"] or upload["on"]:
        what = (upload if upload["on"] else make).get("what") or "working"
        step = s["text"].split(". ")[0] + "." if s["next"] and make["on"] and not upload["on"] else ""
        return {"mood": "work", "text": f"Now {what}. {step}".strip(), "next": s["next"]}
    if auto["on"]:
        line, soon = schedule.queue(), schedule.upcoming(1)
        if line and soon:
            return {**s, "mood": "happy", "text": f"The schedule is on. Next: video {line[0]['id']}. {when(soon[0])}."}
        if auto.get("mode") == "approved":
            return {**s, "text": "The schedule is on, but no approved video is waiting."}
        return {**s, "mood": "happy", "text": "The schedule is on and publishes without asking."}
    if s["next"]:  # nothing runs, so there is no next step
        return {**s, "mood": "wait", "next": None, "text": "The newest video was not finished. " + s["text"].split(". ", 1)[1]}
    return s


def logged_state() -> dict:
    counted = db.query("SELECT * FROM steps ORDER BY id DESC LIMIT 1")
    if not counted:
        return {"mood": "wait", "text": "Nothing is logged yet. Open Setup to begin.", "next": None}
    last_at = max(r["at"] for r in counted + db.query("SELECT at FROM llm_calls ORDER BY id DESC LIMIT 1"))
    quiet = (datetime.now(timezone.utc) - datetime.fromisoformat(last_at)).total_seconds()
    every = runs()
    newest = every[-1] if every else None
    # Only the newest run can still be going, and only until it logs "make video" or "reject drafts".
    if newest and newest["steps"][0]["step"] == "choose topic and hook" and not (newest["video"] and newest["video"]["status"] != "rendering"):
        last = newest["steps"][-1]
        rendering = bool(newest["video"])
        drafts = sum(s["step"] == "write script" for s in newest["steps"])
        if last["step"] == "check quality" and last["detail"] != "passed" and not last["detail"].startswith("best of"):
            stage, text = ("write", "write a better draft") if drafts < MAX_DRAFTS else ("check", "drop the video")
        else:
            stage, text = {"choose topic and hook": ("write", "write the script"), "write script": ("check", "check the script"),
                           "check quality": ("make", "make the video")}.get(last["step"], ("make", "make the video"))
        if quiet < (5400 if rendering or stage == "make" else 900):  # drawing in 3D logs nothing until it ends
            return {"mood": "work", "text": f"Next step: {text}. Last activity {ago(last_at)}.", "next": stage}
        return {"mood": "wait", "text": f"The newest run stopped before it could {text}. Last activity {ago(last_at)}.", "next": None}
    ready = db.query("SELECT COUNT(*) n FROM videos WHERE status='ready'")[0]["n"]
    if ready:
        return {"mood": "wait", "text": f"{ready} finished video{'s are' if ready > 1 else ' is'} waiting to be published. "
                                        f"Last activity {ago(last_at)}.", "next": None}
    return {"mood": "happy", "text": f"Everything it started is finished. Last activity {ago(last_at)}.", "next": None}


def minutes_per_video() -> int | None:
    """The usual time for one video, from the log of the last five that the agent made."""
    done = [sum(s["seconds"] or 0 for s in r["steps"] if s["step"] not in ("publish video", "measure views")) / 60
            for r in runs() if r["video"] and r["video"]["source"] == "agent" and any(s["step"] == "make video" for s in r["steps"])]
    return max(1, round(sum(done[-5:]) / len(done[-5:]))) if done else None


def split() -> dict:
    """The rows behind db.automation_rate, by step."""
    marks = ",".join("?" * len(NOT_COUNTED))
    rows = db.query(f"SELECT step, SUM(actor='agent') agent, SUM(actor!='agent') human FROM steps "
                    f"WHERE step NOT IN ({marks}) GROUP BY step", *NOT_COUNTED)
    order = list(STEPS)
    rows.sort(key=lambda r: order.index(r["step"]) if r["step"] in order else 99)
    return {"rows": rows, "agent": sum(r["agent"] for r in rows), "human": sum(r["human"] for r in rows),
            "left_out": db.query(f"SELECT COUNT(*) n FROM steps WHERE step IN ({marks})", *NOT_COUNTED)[0]["n"]}


def project(agent: int, human: int, videos: int, approve: bool) -> float:
    agent += videos * STEPS_PER_VIDEO
    human += videos if approve else 0
    return 100 * agent / (agent + human) if agent + human else 0.0


def videos_needed(agent: int, human: int, approve: bool) -> int | None:
    return next((n for n in range(0, 201) if project(agent, human, n, approve) >= GOAL), None)
