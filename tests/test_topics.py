"""Topics must be useful to agent builders, and a video must add something to its source."""
import copy
import json

import pytest

from agent import config, db, llm, skit, trends

PAGE = ("<p>ToolX is a free command line agent for developers. You start it with one command: npx toolx init in your project. "
        "It does not work on Windows yet. Use it today.</p>" + "<p>More text about ToolX and how it works.</p>" * 20)
FACTS = [{"fact": "ToolX is a free command line agent.", "quote": "ToolX is a free command line agent for developers"},
         {"fact": "You start it with npx toolx init.", "quote": "You start it with one command: npx toolx init in your project"},
         {"fact": "It does not work on Windows yet.", "quote": "It does not work on Windows yet"}]
ADVICE = "Try it on a small side project first, and check every change it makes."


@pytest.fixture
def world(monkeypatch):
    w = {"facts": FACTS, "advice": ADVICE, "prompts": [], "page": PAGE,
         "picks": [{"id": 0, "name": "PhotoFun", "area": "other", "angle": "a", "why": "w", "score": 10},
                   {"id": 1, "name": "ToolX", "area": "coding tools", "angle": "Try it", "why": "w", "score": 5}]}
    link = {"source": "https://toolx.dev/a", "read": "https://toolx.dev/a", "heat": "900 points", "rank": 900}
    monkeypatch.setattr(trends, "collect", lambda: ([{**link, "title": "PhotoFun makes party pictures"}, {**link, "title": "ToolX: a free coding agent"}], []))
    monkeypatch.setattr(trends, "fetch", lambda url: w["page"])

    def ask(purpose, prompt, schema, temperature=0.8):
        w["prompts"].append(prompt)
        return {"picks": copy.deepcopy(w["picks"])} if purpose == "pick trends" else {"facts": w["facts"], "advice": w["advice"]}
    monkeypatch.setattr(llm, "ask_json", ask)
    return w


def test_popular_topics_outside_the_audience_are_left_out(world):
    assert trends.find() == 1
    assert [t["name"] for t in trends.waiting()] == ["ToolX"]


def test_the_picker_reads_the_research(world):
    db.insert("insights", created_at=db.now(), playbook={"patterns": ["Titles that start with How did better"], "target_seconds": 35})
    trends.find()
    assert "Titles that start with How did better" in world["prompts"][0]


@pytest.mark.parametrize("advice", ["", "Use it today.", "It does not work on Windows yet. Use it today.", "Use it, because it makes any agent 70% faster than before."])
def test_no_topic_without_advice_of_our_own(world, advice):
    world["advice"] = advice
    assert trends.find() == 0


def test_a_page_that_is_not_for_builders_is_dropped(world):
    world["page"] = "<p>ToolX paints your cat. It is free for everyone. It is blue and very pretty.</p>" + "<p>More text about cats.</p>" * 40
    world["facts"] = [{"fact": q, "quote": q} for q in ("ToolX paints your cat", "It is free for everyone", "It is blue and very pretty")]
    assert trends.find() == 0


def test_topics_from_the_older_version_are_found_again(world):
    db.insert("topics", key="trend-toolx-1231", name="ToolX", title="old", facts=["a", "b", "c"], source="https://toolx.dev/a", score=9, found_at=db.now())
    assert trends.waiting() == [] and trends.find() == 1
    assert trends.waiting()[0]["facts"].count("own advice") == 1
    assert trends.find() == 0  # but not a third time


def test_script_must_say_our_advice(world):
    trends.find()
    key = trends.waiting()[0]["key"]
    s = json.loads((config.ROOT / "skits" / "01-loophole.json").read_text(encoding="utf-8"))
    found = lambda: " ".join(skit.problems(s, key))
    assert "takeaway must be our own advice" in found()
    s["takeaway"] = s["shots"][-3]["say"] = "ToolX is a free command line agent"
    assert "only repeats a fact" in found()
    s["shots"][-3]["say"] = "Try it on a small side project first."
    s["takeaway"] = "Try it on a small project first"
    assert "takeaway" not in " ".join(skit.problems(skit.tidy(s, "trend"), key)) and s["takeaway"] == s["shots"][-3]["say"]
