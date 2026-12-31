"""The audience setting: one place, kept apart in the data, and never changed under a running job."""
import json
import sqlite3

import pytest
from streamlit.testing.v1 import AppTest

from agent import audience, batch, config, create, db, graph, learn, llm, predict, report, research, schedule, strategy, trends

ANSWER = {"viewers": "people who make indie games", "viewer": "a person who makes indie games",
          "relevance": "10 is making games. 6 is game tools. Below 6 is gameplay.",
          "searches": [f"indie game {i}" for i in range(16)], "extra_searches": [f"godot {i}" for i in range(12)],
          "areas": [{"name": "Engines", "covers": "game engines"}, {"name": "Art", "covers": "making art for games"}],
          "leave_out": "gameplay and reviews", "words": ["game", "games", "engine"], "news_searches": ["Godot", "game engine"],
          "project_searches": ["topic:godot"], "shorts_searches": ["indie game dev"], "enough_news": True}


@pytest.fixture
def games(monkeypatch) -> int:
    monkeypatch.setattr(llm, "ask_json", lambda *a, **k: json.loads(json.dumps(ANSWER)))
    return audience.add(audience.draft("Indie game developers"))


def channel(cid: str, who: int, **more) -> None:
    db.insert("accounts", audience=who, channel_id=cid, title=cid, url="u", qualified=1, first3_median=5, first3=[
        {"id": "a", "title": "t", "views": 5, "seconds": 20, "url": "u"}], first_upload_at=db.now(), subscribers=1,
              like_rate=.1, reason="r", note="n", researched_at=db.now(), **more)


def test_older_database_keeps_everything_for_the_first_audience():
    con = sqlite3.connect(config.DB_PATH)
    con.executescript("""
      CREATE TABLE accounts(channel_id TEXT PRIMARY KEY, title TEXT, url TEXT, created_at TEXT, first_upload_at TEXT, subscribers INTEGER,
        video_count INTEGER, total_views INTEGER, first3 TEXT, first3_median INTEGER, first3_min INTEGER, like_rate REAL, relevance INTEGER,
        reason TEXT, qualified INTEGER, note TEXT, researched_at TEXT);
      CREATE TABLE insights(id INTEGER PRIMARY KEY, created_at TEXT, stats TEXT, playbook TEXT);
      CREATE TABLE videos(id INTEGER PRIMARY KEY, created_at TEXT, source TEXT, topic TEXT, hook_style TEXT, title TEXT, script TEXT,
        critique TEXT, decision TEXT, path TEXT, duration REAL, status TEXT, youtube_id TEXT, published_at TEXT, privacy TEXT);
      CREATE TABLE topics(key TEXT PRIMARY KEY, name TEXT, title TEXT, facts TEXT, source TEXT, heat TEXT, why TEXT, score INTEGER, found_at TEXT);
      INSERT INTO accounts(channel_id, title, qualified, relevance) VALUES('x', 'X', 1, 9), ('y', 'Y', 0, 2);
      INSERT INTO insights(playbook) VALUES('{"patterns": ["old"]}');
      INSERT INTO videos(title, status) VALUES('v', 'ready');""")
    con.commit()
    con.close()
    assert db.query("SELECT audience, channel_id, title, relevance FROM accounts ORDER BY channel_id") == [
        {"audience": 1, "channel_id": "x", "title": "X", "relevance": 9}, {"audience": 1, "channel_id": "y", "title": "Y", "relevance": 2}]
    assert audience.researched(1) == 1 and learn.latest() == {"patterns": ["old"]}
    assert db.query("SELECT audience FROM videos") == [{"audience": 1}]
    db.insert("accounts", audience=2, channel_id="x", title="X", qualified=1)
    db.insert("accounts", channel_id="x", title="X2", qualified=1)
    assert db.query("SELECT COUNT(*) n FROM accounts")[0]["n"] == 3


def test_research_playbook_topics_and_results_stay_apart(games):
    channel("same", 1)
    channel("same", games)
    channel("only first", 1)
    db.insert("insights", created_at=db.now(), stats=[], playbook={"patterns": ["for builders"], "title_rules": [], "avoid": []})
    db.insert("topics", key="t1", name="T", title="t", facts=[trends.OWN + "x"], score=9, found_at=db.now())
    db.insert("videos", title="old", status="published", topic="t1", youtube_id="y", published_at="2026-01-01T00:00:00+00:00")
    db.insert("metrics", video_id=1, taken_at="2026-01-05T00:00:00+00:00", views=9)
    assert audience.researched(games) == 1 and learn.latest() is None and predict.history() == []
    assert list(research.saved_accounts()) == ["same"]
    assert research.rating_key({"channel_id": "c"}) != "rating:c"
    db.execute("DELETE FROM videos")
    assert trends.waiting() == []
    assert "indie games" in report.research_md() and "**Target audience:** Indie game developers" in report.research_md()
    audience.choose(1)
    assert audience.researched(1) == 2 and learn.latest()["patterns"] == ["for builders"] and [t["key"] for t in trends.waiting()] == ["t1"]
    assert research.rating_key({"channel_id": "c"}) == "rating:c"


def test_prompts_name_the_chosen_audience(games, monkeypatch):
    db.insert("topics", key="t2", name="Godot", title="t", facts=["Godot is a game engine."], score=9, found_at=db.now(), audience=games)
    seen = []
    monkeypatch.setattr(llm, "ask_json", lambda purpose, prompt, *a: seen.append(prompt) or {"picks": [], "shots": [], **{k: 8 for k in create.SCORES}, "problems": []})
    from agent import skit
    plan = {"topic": "t2", "hook_style": "failure"}
    skit.write(plan)
    create.write(plan)
    create.critique({"shots": []}, plan)
    trends.pick([{"title": "Godot", "heat": "h"}], [])
    assert len(seen) == 4 and all("indie games" in p for p in seen) and not any("AI agents" in p.split("An example of the format")[0] for p in seen)
    assert trends.on_subject("A new engine.") and not trends.on_subject("An agent framework.")


def test_running_job_keeps_its_audience(games, monkeypatch):
    db.insert("insights", created_at=db.now(), stats=[], playbook={}, audience=games)
    used = []

    class Fake:
        def invoke(self, state, limits):
            used.append(audience.current()["id"])
            audience.choose(1)  # a person changes it in the app
            used.append(audience.current()["id"])
            return {"plan": {"topic": "x"}, "outcome": "waiting for approval"}
    monkeypatch.setattr(graph, "build", Fake)
    batch.run(2)
    assert used == [games] * 4 and audience.current()["id"] == 1


def test_new_audience_needs_research_first(games, monkeypatch):
    monkeypatch.setattr(graph, "build", lambda: pytest.fail("must not start"))
    for start in (graph.run, lambda: batch.run(5)):
        with pytest.raises(RuntimeError, match="no research yet"):
            start()
    assert db.query("SELECT 1 FROM steps WHERE step='start videos'") == []


def test_full_schedule_does_not_send_videos_of_another_audience(games, monkeypatch):
    from datetime import datetime

    from agent import publish
    vid = db.insert("videos", title="old", source="agent", status="ready")
    db.insert("reviews", video_id=vid, at=db.now(), passed=1, problems=[], seen={})
    sent = []
    monkeypatch.setattr(publish, "publish", lambda i, *a: sent.append(i))
    monkeypatch.setattr(config, "PUBLISH_TIMES", ["11:00", "18:30"])
    schedule.tick("full", datetime(2026, 12, 31, 11, 1))
    assert sent == []
    audience.choose(1)
    schedule.tick("full", datetime(2026, 12, 31, 18, 31))
    assert sent == [vid]


def test_builder_stories_are_only_for_builders(games, monkeypatch):
    db.insert("topics", key="t3", name="T", title="t", facts=[], score=9, found_at=db.now(), audience=games)
    monkeypatch.setattr(trends, "next_topic", lambda: "t3")
    monkeypatch.setattr(config, "TOPICS", "projects")
    assert strategy.choose()["topic"] == "t3"
    audience.choose(1)
    assert strategy.choose()["topic"] in strategy.FACTS["topics"]


def test_bad_descriptions_and_answers_change_nothing(monkeypatch):
    monkeypatch.setattr(llm, "ask_json", lambda *a, **k: {**ANSWER, "searches": []})
    with pytest.raises(ValueError):
        audience.draft("x")
    with pytest.raises(ValueError, match="already"):
        audience.draft("ai agent builders and developers")
    with pytest.raises(RuntimeError, match="not complete"):
        audience.draft("Indie game developers")
    assert audience.chosen()["id"] == 1 and len(audience.every()) == 1


def test_page_shows_the_plan_before_anything_changes(monkeypatch):
    from dashboard_ui import control
    monkeypatch.setattr(llm, "ask_json", lambda *a, **k: json.loads(json.dumps(ANSWER)))
    monkeypatch.setattr(config, "GEMINI_API_KEY", "k")
    monkeypatch.setattr(config, "YOUTUBE_API_KEY", "k")
    monkeypatch.setattr(control, "older", lambda folder: ([], True))
    db.set_setting("channel_id", "c")
    at = AppTest.from_file("../dashboard.py", default_timeout=60)
    at.session_state["nav"] = "Audience"
    at.run()
    at.text_input(key="audience_name").set_value("Indie game developers")
    next(b for b in at.button if b.label == "Show me the plan").click()
    at.run()
    assert not at.exception and audience.chosen()["id"] == 1
    at.button(key="use_draft").click().run()
    assert not at.exception and audience.chosen()["name"] == "Indie game developers"
    assert [s["actor"] for s in db.query("SELECT actor FROM steps WHERE step='change audience'")] == ["human"]
    at.session_state["nav"] = "Studio"
    at.run()
    assert at.button(key="make").disabled
    at.session_state["nav"] = "Audience"
    at.run()
    at.button(key="audience_1").click().run()
    assert not at.exception and audience.chosen()["id"] == 1
