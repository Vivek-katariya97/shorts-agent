"""Batches, approval, the queue, and never two of the same job at once."""
import json
import subprocess
import sys
import time
from datetime import datetime, timedelta

import pytest
from streamlit.testing.v1 import AppTest

from agent import batch, config, db, graph, jobs, locks, publish, review, schedule, strategy, trends, youtube


def video(title="v", source="agent", passed=None, status="ready") -> int:
    vid = db.insert("videos", created_at=db.now(), title=title, source=source, status=status, topic=None, hook_style="howto", path="x.mp4",
                    script={"title": title, "description": "d", "tags": [], "shots": []}, critique={}, decision={})
    if passed is not None:
        db.insert("reviews", video_id=vid, at=db.now(), passed=int(passed), problems=[] if passed else ["blurry"], seen={})
    return vid


@pytest.fixture
def uploads(monkeypatch):
    sent = []

    def upload(path, title, *a):
        if title == "broken":
            raise RuntimeError("no internet")
        sent.append(title)
        return {"id": f"yt{len(sent)}", "privacy": "public"}
    monkeypatch.setattr(youtube, "upload", upload)
    monkeypatch.setattr(publish.predict, "before_publishing", lambda vid: None)
    monkeypatch.setattr(config, "MAX_PER_DAY", 3)
    monkeypatch.setattr(config, "PUBLISH_TIMES", ["11:00", "18:30", "21:30"])
    return sent


def at(hour, minute=0):
    return datetime.now().replace(hour=hour, minute=minute, second=0, microsecond=0)


def human(step):
    return db.query("SELECT COUNT(*) n FROM steps WHERE step=? AND actor='human'", step)[0]["n"]


def test_queue_publishes_one_approved_video_per_slot(uploads):
    ids = [video(t, passed=True) for t in "abcde"]
    for i in (ids[2], ids[0], ids[3], ids[4]):
        schedule.approve(i)
    assert human("approve video") == 4
    for now in (at(10, 59), at(11), at(11, 5), at(18, 31), at(21, 30), at(22)):
        schedule.tick("approved", now)
    assert uploads == ["a", "c", "d"] or uploads == ["c", "a", "d"]
    assert [v["title"] for v in schedule.queue()] == ["e"] and [v["title"] for v in schedule.undecided()] == ["b"]
    assert human("approve video") == 4  # publishing later does not count a second time


def test_approved_mode_never_sends_an_unapproved_video(uploads, monkeypatch):
    video("passed", passed=True)
    monkeypatch.setattr(config, "AUTO_PUBLISH", True)
    monkeypatch.setattr(graph, "run", lambda *a, **k: pytest.fail("it must not make a video either"))
    schedule.tick("approved", at(11))
    assert not uploads
    with pytest.raises(RuntimeError, match="no longer approved"):
        publish.publish(1, "approved")


def test_failed_upload_goes_behind_the_others(uploads):
    for t in ("broken", "good"):
        schedule.approve(video(t))
    schedule.tick("approved", at(11))
    schedule.tick("approved", at(18, 30))
    assert uploads == ["good"] and schedule.queue()[0]["error"] == "no internet"


def test_full_mode_waits_while_videos_are_being_made(uploads, monkeypatch):
    monkeypatch.setattr(graph, "run", lambda *a, **k: uploads.append("made") or {"outcome": "x"})
    real = locks.hold
    monkeypatch.setattr(locks, "hold", lambda name, what, wait=0.2: real(name, what, 0.2))
    with real("make", "making videos"):
        schedule.tick("full", at(11))
        assert not uploads
    schedule.tick("full", at(11, 40))
    schedule.tick("full", at(11, 45))
    assert uploads == ["made"]


def test_rejected_video_can_come_back(uploads):
    vid = video()
    schedule.approve(vid)
    schedule.decline(vid)
    assert not schedule.queue() and not schedule.undecided() and human("reject video") == 1
    schedule.restore(vid)
    assert len(schedule.undecided()) == 1


def test_planned_times_keep_the_daily_limit(monkeypatch, uploads):
    monkeypatch.setattr(config, "MAX_PER_DAY", 2)
    plan = schedule.upcoming(3, at(12))
    assert [(p.hour, (p.date() - at(12).date()).days) for p in plan] == [(18, 0), (21, 0), (11, 1)]


def test_batch_goes_on_after_a_failure_and_changes_topic(monkeypatch):
    seen, answers = [], iter(["ok", RuntimeError("no model"), "rejected after 6 drafts", "ok", "ok"])

    def run(wait, avoid):
        seen.append(list(avoid))
        a = next(answers)
        if isinstance(a, Exception):
            raise a
        return {"plan": {"topic": f"t{len(seen)}"}, "outcome": "waiting for approval" if a == "ok" else a}
    monkeypatch.setattr(graph, "run", run)
    with locks.hold("make", "x"):
        assert batch.run(3) == 3
        info = locks.status("make")
    assert seen[-1] == ["t1", "t3", "t4"] and len(info["problems"]) == 2 and info["done"] == 3 and human("start videos") == 1


def test_batch_stops_when_asked(monkeypatch):
    monkeypatch.setattr(graph, "run", lambda **k: locks.ask_stop("make") or {"plan": {"topic": "t"}, "outcome": "waiting for approval"})
    with locks.hold("make", "x"):
        assert batch.run(5) == 1


def test_topics_of_a_batch_differ(monkeypatch):
    monkeypatch.setattr(config, "TOPICS", "projects")
    used = []
    for _ in range(5):
        used.append(strategy.choose(used)["topic"])
    assert len(set(used)) == 5
    for k in ("a", "b"):
        db.insert("topics", key=k, name=k, title=k, facts=[trends.OWN + "x"], source="", heat="", why="", score=5, found_at=db.now())
    db.insert("videos", topic="a", title="x", status="ready")
    assert trends.next_topic() == "b"


def other(code: str) -> subprocess.Popen:
    """Another process with the same data folder."""
    return subprocess.Popen([sys.executable, "-c", code], cwd=config.ROOT, env={**__import__("os").environ, "AGENT_DATA": str(config.DATA)},
                            stdout=subprocess.PIPE, text=True)


def test_lock_holds_across_processes_and_ends_with_the_process():
    p = other("import time\nfrom agent import locks\nwith locks.hold('make','drawing'):\n print('in',flush=True)\n time.sleep(60)")
    assert p.stdout.readline() == "in\n"
    s = locks.status("make")
    assert s["on"] and s["what"] == "drawing"
    with pytest.raises(locks.Busy, match="drawing"):
        with locks.hold("make", "x", wait=0.3):
            pass
    with pytest.raises(locks.Busy):
        jobs.start("batch", "2")
    p.kill()
    p.wait()
    s = locks.status("make")
    assert not s["on"] and s["lost"]


def test_agent_started_before_locks_existed_is_found(monkeypatch):
    rows = [(1, r'"D:\x\.venv\Scripts\python.exe"  -m agent autopilot'), (2, r"python.exe -m streamlit run dashboard.py"),
            (3, "pythonw.exe -m agent.app")]
    monkeypatch.setattr(locks, "processes", lambda: rows)
    assert locks.older() == (["autopilot"], True)
    with pytest.raises(locks.Busy, match="older agent window"):
        locks.refuse_older()
    with locks.hold("autopilot", "x"):  # a new one holds the lock, so it is not an old one
        assert locks.older() == ([], True)
    monkeypatch.setattr(locks, "processes", lambda: rows[1:] + [(4, "")])
    assert locks.older() == ([], False)
    monkeypatch.setattr(locks, "processes", lambda: None)
    assert locks.older() == ([], False)


def test_job_result_and_safe_error_text():
    class HttpError(Exception):
        resp, content = type("R", (), {"status": 403}), b""
    with pytest.raises(HttpError), locks.hold("make", "x"):
        raise HttpError("https://x?key=SECRET")
    s = locks.status("make")
    assert s["ok"] is False and "SECRET" not in json.dumps(s) and not s["on"] and not s["lost"]


def test_keys_are_saved_without_touching_other_lines():
    config.ENV.write_text("# note\nGEMINI_API_KEY=\nPRIVACY=public\n")
    old = config.GEMINI_API_KEY, config.AUTO_PUBLISH
    try:
        config.save("GEMINI_API_KEY", "AIza_x-1")
        config.save("AUTO_PUBLISH", "true")
        assert config.ENV.read_text() == "# note\nGEMINI_API_KEY=AIza_x-1\nPRIVACY=public\nAUTO_PUBLISH=true\n"
        assert config.AUTO_PUBLISH is True
        for bad in ("a b", "a\nPRIVACY=public", ""):
            with pytest.raises(ValueError):
                config.save("GEMINI_API_KEY", bad)
    finally:
        config.GEMINI_API_KEY, config.AUTO_PUBLISH = old
        for k in ("GEMINI_API_KEY", "AUTO_PUBLISH"):
            __import__("os").environ.pop(k, None)


def studio(monkeypatch) -> AppTest:
    monkeypatch.setattr(config, "GEMINI_API_KEY", "x")
    monkeypatch.setattr(config, "YOUTUBE_API_KEY", "x")
    monkeypatch.setattr(locks, "processes", lambda: [])
    db.set_setting("channel_id", "c")
    at = AppTest.from_file(str(config.ROOT / "dashboard.py"), default_timeout=60)
    return at.run()


def test_studio_asks_before_publishing(monkeypatch, uploads):
    started = []
    monkeypatch.setattr(jobs, "start", lambda *a: started.append(a))
    a, b = video("one", passed=True), video("two", passed=False)
    app = studio(monkeypatch)
    app.button(key=f"approve_{a}").click().run()
    assert [v["id"] for v in schedule.queue()] == [a] and not started
    app.button(key=f"now_{a}").click().run()
    assert not started
    app.button(key=f"yes_now_{a}").click().run()
    app.button(key="make").click().run()
    app.button(key="on").click().run()
    assert started == [("publish", str(a)), ("batch", "5"), ("autopilot", "--approved")] and not app.exception
    app.button(key=f"reject_{b}").click().run()
    assert not schedule.undecided() and not app.exception


def test_full_mode_needs_a_trusted_reviewer_and_a_second_click(monkeypatch, uploads):
    started, saved = [], []
    monkeypatch.setattr(jobs, "start", lambda *a: started.append(a))
    monkeypatch.setattr(config, "save", lambda *a: saved.append(a))
    app = studio(monkeypatch)
    app.radio(key="mode").set_value("full").run()
    assert app.button(key="on").disabled
    monkeypatch.setattr(review, "trusted", lambda: True)
    app.run()
    app.button(key="on").click().run()
    assert not started and not saved
    app.button(key="yes_full").click().run()
    assert started == [("autopilot",)] and saved == [("AUTO_PUBLISH", "true")]


def test_older_window_turns_the_buttons_off(monkeypatch, uploads):
    app = studio(monkeypatch)
    monkeypatch.setattr(locks, "processes", lambda: [(1, "python -m agent autopilot")])
    __import__("streamlit").cache_data.clear()
    app.run()
    assert app.button(key="make").disabled and app.button(key="on").disabled
    __import__("streamlit").cache_data.clear()


def test_schedule_turns_off_when_asked(monkeypatch, uploads):
    db.set_setting("channel_id", "c")
    monkeypatch.setattr(publish, "measure", lambda: locks.ask_stop("autopilot") or 0)
    started = time.monotonic()
    schedule.run("approved")
    assert time.monotonic() - started < 10 and human("turn on schedule") == 1 and locks.status("autopilot")["ok"]


def test_click_is_not_lost_when_the_agent_logs_something_first(monkeypatch, uploads):
    vid = video("one", passed=True)
    app = studio(monkeypatch)
    db.step("write script")  # arrives between drawing the page and the click
    app.button(key=f"approve_{vid}").click().run()
    assert [v["id"] for v in schedule.queue()] == [vid]
