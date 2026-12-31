"""The dashboard must show what the log says, and must open with any amount of data."""
import pytest
from streamlit.testing.v1 import AppTest

from agent import config, db
from dashboard_ui import data

PAGES = ["Studio", "Replay", "Automation", "Decisions", "Results", "Research", "Log", "Setup"]


def seed() -> None:
    db.insert("videos", created_at=db.now(), source="starter", topic="doc-extraction", hook_style="failure", title="<b>A starter</b>",
              script={"title": "x", "shots": [{"who": "boss", "say": "No."}]}, critique={}, decision={"reason": "file"}, status="ready")
    db.step("write script", "human", 1, detail="a.json")
    db.step("make video", "agent", 1, 5, "24s")
    db.step("measure views")
    db.step("measure views")
    db.step("choose topic and hook", detail="llm-gateway/howto")
    db.step("write script")
    db.step("check quality", detail="Too long")


def open_page(name: str) -> AppTest:
    at = AppTest.from_file(str(config.ROOT / "dashboard.py"), default_timeout=60)
    at.session_state["nav"] = name
    return at.run()


@pytest.mark.parametrize("filled", [False, True])
@pytest.mark.parametrize("name", PAGES)
def test_every_page_opens(name, filled):
    if filled:
        seed()
    assert not open_page(name).exception


def test_best_draft_is_not_counted_as_sent_back():
    db.insert("videos", topic="llm-gateway", title="New", source="agent", status="ready", decision={}, critique={}, script={})
    db.step("choose topic and hook", detail="llm-gateway/howto")
    db.step("check quality", detail="Too long")
    db.step("check quality", detail="best of 2 drafts")
    db.step("make video", "agent", 1)
    page = str([getattr(x, "body", "") or getattr(x, "value", "") for x in open_page("Decisions").main])
    assert "checked 2 drafts and sent 1 back" in page and "used the best one" in page and "<li>best of" not in page


def test_split_matches_the_automation_rate():
    seed()
    d = data.split()
    assert (d["agent"], d["human"], d["left_out"]) == (4, 1, 2)
    assert data.project(d["agent"], d["human"], 0, False) == db.automation_rate()


def test_steps_before_a_video_exists_join_its_run():
    seed()
    done, open_run = data.runs()
    assert done["video"]["id"] == 1 and open_run["video"] is None and len(open_run["steps"]) == 3
    assert data.logged_state()["next"] == "write"
    db.insert("videos", created_at=db.now(), topic="llm-gateway", title="New", status="rendering")
    db.step("write script")
    db.step("check quality", detail="passed")
    assert data.runs()[-1]["video"]["id"] == 2 and data.logged_state()["next"] == "make"
    db.step("make video", "agent", 2, 700, "30s")
    db.update("videos", 2, status="ready")
    assert len(data.runs()) == 2 and len(data.runs()[-1]["steps"]) == 6 and data.logged_state()["next"] is None


def test_view_checks_in_a_row_are_one_event():
    seed()
    events = data.events(db.query("SELECT * FROM steps ORDER BY id"))
    assert [e["times"] for e in events] == [1, 1, 2, 1, 1, 1] and events[-1]["ok"] is False


def test_projection():
    assert data.videos_needed(9, 5, False) == 8
    assert data.videos_needed(9, 5, True) is None  # one approval for each video keeps it under 84%
    assert data.videos_needed(95, 5, False) == 0
