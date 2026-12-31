"""The outside services are faked here. Rules, storage, the graph and rendering are real."""
import copy
import itertools
import json
import re
from datetime import datetime, timedelta, timezone

import pytest

from agent import config, create, db, graph, learn, llm, publish, render, report, research, strategy

SEEDS = sorted((config.ROOT / "seeds").glob("*.json"))


def ago(days):
    return (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ")


class Call:
    def __init__(self, value):
        self.value = value

    def execute(self):
        return self.value


class FakeYouTube:
    """22 good channels, one with old uploads, one with weak views, one with only two videos."""

    def __init__(self):
        self.ch = {f"good{i}": (30, 5000, 3) for i in range(22)}
        self.ch |= {"old": (900, 9000, 3), "weak": (20, 50, 3), "short": (20, 9000, 2)}

    def search(self):
        return type("S", (), {"list": lambda _, **k: Call({"items": [{"snippet": {"channelId": c}} for c in self.ch]})})()

    def channels(self):
        return type("C", (), {"list": lambda _, **k: Call({"items": [{
            "id": c, "snippet": {"title": c, "publishedAt": ago(1000)},
            "statistics": {"videoCount": "5", "subscriberCount": "10", "viewCount": "100"},
            "contentDetails": {"relatedPlaylists": {"uploads": "UU" + c}}} for c in k["id"].split(",")]})})()

    def playlistItems(self):
        def items(_, playlistId, **k):
            c = playlistId[2:]
            days, _v, n = self.ch[c]
            newer = [{"contentDetails": {"videoId": f"{c}-new", "videoPublishedAt": ago(1)}}] if n == 3 else []
            return Call({"items": newer + [{"contentDetails": {"videoId": f"{c}-{i}", "videoPublishedAt": ago(days - i)}} for i in range(n)]})
        return type("P", (), {"list": items})()

    def videos(self):
        def items(_, id, **k):
            return Call({"items": [{"id": v, "snippet": {"title": f"Clip {v}?", "publishedAt": ago(self.ch[v.split('-')[0]][0] - int(v.split('-')[1]))},
                                    "contentDetails": {"duration": "PT35S"},
                                    "statistics": {"viewCount": str(self.ch[v.split('-')[0]][1]), "likeCount": "300"}} for v in id.split(",")]})
        return type("V", (), {"list": items})()


def fake_llm(purpose, prompt, schema, temperature=0.8):
    if purpose == "relevance":
        ids = [x[2:].split(" | ")[0] for x in prompt.splitlines() if x.startswith("- ")]
        return {"ratings": [{"channel_id": i, "relevance": 9, "reason": "agents"} for i in ids]}
    if purpose == "playbook":
        return {"observations": ["They promise a finished project"]}
    raise AssertionError(purpose)


def seed(i=0):
    s = json.loads(SEEDS[i].read_text(encoding="utf-8"))
    return s, s["topic"]


@pytest.mark.parametrize("i", range(len(SEEDS)))
def test_starters_pass_every_rule(i):
    assert create.rule_problems(*seed(i)) == []


@pytest.mark.parametrize("change,expected", [
    (lambda s: s["scenes"][5].update(say="Task success went from 80% to 99%."), "not in the facts"),
    (lambda s: s["scenes"][4].update(say="It got ninety percent better."), "Write numbers as digits"),
    (lambda s: s["scenes"][5]["visual"].update(to=99), "chart shows numbers"),
    (lambda s: s["scenes"][4]["visual"].update(lines=["x" * 60]), "lines allows"),
    (lambda s: s["scenes"][5]["visual"].pop("label"), "needs ['label']"),
    (lambda s: s.update(scenes=s["scenes"][:2]), "4 to 8 scenes"),
])
def test_rules_reject_bad_scripts(change, expected):
    s, topic = seed()
    change(s)
    assert any(expected in p for p in create.rule_problems(s, topic))


def test_rules_reject_copied_title():
    s, topic = seed()
    db.insert("accounts", channel_id="x", first3=[{"title": s["title"].upper()}])
    assert any("too close" in p for p in create.rule_problems(s, topic))


def test_research_uses_the_first_three_videos_and_filters(monkeypatch):
    monkeypatch.setattr(llm, "ask_json", fake_llm)
    assert research.run(FakeYouTube()) == 22
    rows = db.query("SELECT * FROM accounts WHERE qualified=1")
    assert {r["channel_id"] for r in rows} == {f"good{i}" for i in range(22)}
    assert [v["id"] for v in json.loads(rows[0]["first3"])] == [f"{rows[0]['channel_id']}-{i}" for i in range(3)]
    assert learn.run()["target_seconds"] == 30
    assert "22 accounts qualified" in report.research_md()


class Refused(Exception):
    """Shaped like googleapiclient's HttpError, whose text contains the key."""
    def __init__(self, status, why):
        super().__init__("https://youtube?key=SECRET")
        self.resp = type("R", (), {"status": status})()
        self.content = json.dumps({"error": {"errors": [{"reason": why}]}}).encode()


class Broken:
    def __init__(self, error):
        self.error, self.calls = error, 0

    def execute(self):
        self.calls += 1
        raise self.error


@pytest.fixture
def quick(monkeypatch):
    monkeypatch.setattr("agent.youtube.time.sleep", lambda s: None)
    monkeypatch.setattr(llm, "ask_json", fake_llm)


def test_research_makes_its_own_clients(quick, monkeypatch):
    """The way the command line calls it: nobody passes a client in."""
    made = []
    monkeypatch.setattr("agent.youtube.reader", lambda: made.append(1) or FakeYouTube())
    assert research.run() == 22
    assert 2 <= len(made) <= research.WORKERS + 1  # one for the main thread, one for each worker


def test_research_continues_after_a_stop(quick, monkeypatch, capsys):
    from agent import youtube
    yt = FakeYouTube()
    real, looked = research.look_at, []

    def stops(y, c):
        if len(looked) >= 10:
            raise KeyboardInterrupt
        looked.append(c["id"])
        return real(y, c)

    monkeypatch.setattr(research, "look_at", stops)
    with pytest.raises(KeyboardInterrupt):
        research.run(yt)
    searches = youtube.used_today()["searches"]
    saved = len(db.query("SELECT * FROM cache WHERE key LIKE 'channel:%'"))
    assert saved == len(looked) >= 10
    monkeypatch.setattr(research, "look_at", lambda y, c: looked.append(c["id"]) or real(y, c))
    assert research.run(yt) == 22
    assert len(looked) == len(set(looked)) == 25
    assert searches == len(config.SEARCH_QUERIES)
    # no search was paid for twice
    assert youtube.used_today()["searches"] == len(db.query("SELECT key FROM cache WHERE key LIKE 'search:%'"))
    out = capsys.readouterr().out
    assert "Search 1 of" in out and f"{saved} of 25 channels were already checked" in out


def account(i, **k):
    first3 = [{"title": f"Clip {i}-{n}", "views": 5000 + n, "seconds": 35, "url": "u"} for n in range(3)]
    return {"channel_id": f"saved{i}", "title": f"S{i}", "url": "u", "created_at": ago(90), "first_upload_at": ago(60),
            "subscribers": 500, "video_count": 9, "total_views": 9, "first3": first3, "first3_median": 5001,
            "first3_min": 5000, "like_rate": .02, "relevance": 9, "reason": "agents", "researched_at": "2026-12-30", **k}


def test_doubtful_channels_are_listed_but_not_counted(quick):
    brand = next(iter(config.EXCLUDED_CHANNELS))
    odd = [account(90, like_rate=.0001), account(91, subscribers=231_000), account(92, channel_id=brand),
           account(93, reason="[company] big brand")]
    for a in [account(i) for i in range(20)] + odd:
        db.insert("accounts", **a, qualified=1, note="old verdict")
    assert research.save(research.saved_accounts()) == 20
    text = report.research_md()
    assert "20 accounts qualified" in text and len(re.findall(r"\[S9\d\]", text)) == 4 and "Checked but not counted" in text
    assert learn.run() and "60 videos from 20 accounts" in db.query("SELECT detail FROM steps ORDER BY id DESC")[0]["detail"]


def test_research_only_tops_up_what_is_missing(quick):
    for i in range(23):
        db.insert("accounts", **account(i), qualified=1, note="")
    assert research.run(None) == 23  # enough saved channels, so YouTube is not asked at all
    db.execute("DELETE FROM accounts WHERE channel_id='saved0'")
    assert research.run(FakeYouTube()) == 44
    dates = {a["researched_at"] for a in db.query("SELECT researched_at FROM accounts WHERE channel_id LIKE 'saved%'")}
    assert dates == {"2026-12-30"}  # old numbers keep their own date


def test_playbook_gets_no_finding_that_rests_on_one_channel():
    v = lambda c, t, n, sec=40: {"channel": c, "title": t, "views": n, "seconds": sec}
    videos = [v("big", "How it works", 300_000)] * 3 + [v(f"c{i}", "How now", 100) for i in range(4)]
    videos += [v(f"d{i}", "Plain", 1000) for i in range(8)]
    table = {r["feature"]: r for r in learn.feature_table(videos)}
    assert table["starts with how"]["channels"] == 5 and not table["starts with how"]["solid"]
    videos = [v(f"a{i}", "Plain", 5000 + i, 40) for i in range(6)] + [v(f"b{i}", "Plain", 4000 + i, 90) for i in range(6)]
    videos += [v(f"e{i}", "Plain", 100, 20) for i in range(9)]
    stats = learn.feature_table(videos)
    assert sum(r["solid"] for r in stats if r["feature"] in learn.LENGTHS) >= 2
    assert "Videos of 30 seconds or less" in learn.rules(stats)["avoid"][0] and learn.rules(stats)["target_seconds"] == 35


@pytest.mark.parametrize("w,wo,expected", [(2337, 1000, "do this"), (1000, 2337, "avoid"), (2337, 1652, "too small to use")])
def test_code_decides_the_direction_of_a_finding(w, wo, expected):
    for name in learn.FEATURES:
        row = {"feature": name, "videos": 9, "channels": 6, "median_views_with": w, "median_views_without": wo, "solid": True}
        assert learn.verdict(row) == expected and learn.verdict({**row, "solid": False}) == "weak evidence"
        r = learn.rules([row])
        assert (len(r["patterns"]), len(r["avoid"])) == {"do this": (1, 0), "avoid": (0, 1)}.get(expected, (0, 0))


def test_playbook_works_without_gemini_and_drops_claims_about_numbers(quick, monkeypatch):
    for i in range(6):
        db.insert("accounts", **account(i), qualified=1, note="")
    monkeypatch.setattr(llm, "ask_json", lambda *a: {"observations": ["Videos over 60 seconds do worse", "They promise a finished project"]})
    assert learn.run(log=False)["patterns"] == ["Seen in the top titles, not measured: They promise a finished project"]
    assert db.query("SELECT * FROM steps") == []

    def busy(*a):
        raise llm.LLMError("busy")
    monkeypatch.setattr(llm, "ask_json", busy)
    assert learn.run()["patterns"] == []


def test_title_can_change_only_before_publishing():
    vid = ready()
    db.update("videos", vid, topic="doc-extraction")
    publish.retitle(vid, "How my AI read 31,000 as 31 and passed every check")
    v = db.query("SELECT * FROM videos WHERE id=?", vid)[0]
    assert v["title"] == json.loads(v["script"])["title"] == "How my AI read 31,000 as 31 and passed every check"
    with pytest.raises(RuntimeError, match="not in the facts"):
        publish.retitle(vid, "How 987654 agents broke")
    db.update("videos", vid, status="published")
    with pytest.raises(RuntimeError, match="Only a video"):
        publish.retitle(vid, "Too late")


def test_report_explains_a_file_that_is_open(monkeypatch):
    real = open

    def locked(path, *a, **k):
        if str(path).endswith("metrics.csv"):
            raise PermissionError
        return real(path, *a, **k)
    monkeypatch.setattr("builtins.open", locked)
    with pytest.raises(RuntimeError, match="metrics.csv. Close the file"):
        report.run()


def test_research_keeps_going_when_searches_run_out(quick, monkeypatch):
    from agent import youtube
    monkeypatch.setattr(youtube, "MAX_SEARCHES", 2)
    assert research.run(FakeYouTube()) == 22
    assert youtube.used_today()["searches"] == 2


def test_quota_error_is_not_mistaken_for_a_bad_channel(quick, monkeypatch):
    from agent import youtube
    yt = FakeYouTube()
    monkeypatch.setattr(yt, "playlistItems", lambda: type("P", (), {"list": lambda _, **k: Broken(Refused(403, "quotaExceeded"))})())
    with pytest.raises(youtube.DailyLimit):
        research.run(yt)
    assert db.query("SELECT * FROM cache WHERE key LIKE 'channel:%'") == []


@pytest.mark.parametrize("error,calls,kind", [
    (TimeoutError(), 3, "Unavailable"), (Refused(503, "backendError"), 3, "Unavailable"),
    (Refused(403, "quotaExceeded"), 1, "DailyLimit"), (Refused(404, "playlistNotFound"), 1, "Refused")])
def test_youtube_failures_are_limited_and_hide_the_key(quick, capsys, error, calls, kind):
    from agent import youtube
    b = Broken(error)
    with pytest.raises(Exception) as e:
        youtube.ask(b)
    assert type(e.value).__name__ == kind and b.calls == calls
    assert "SECRET" not in capsys.readouterr().out + youtube.reason(error)


def test_old_channels_stop_at_the_first_page(quick):
    from agent import youtube
    pages = []

    def items(_, pageToken=None, **k):
        pages.append(pageToken)
        return Call({"items": [{"contentDetails": {"videoId": "v", "videoPublishedAt": ago(900)}}], "nextPageToken": "x"})
    yt = type("Y", (), {"playlistItems": lambda s: type("P", (), {"list": items})()})()
    assert research.first_three(yt, "UU") is None and len(pages) == 1


def test_duration():
    assert research.duration_seconds("PT1M5S") == 65
    assert research.duration_seconds("P0D") == 0


def add_video(topic, hook, views=None, status="published"):
    vid = db.insert("videos", created_at=db.now(), topic=topic, hook_style=hook, title=f"{topic} {hook}", source="agent",
                    status=status, youtube_id=f"y{topic}{hook}", published_at=ago(1), script={}, decision={}, critique={})
    if views is not None:
        db.insert("metrics", video_id=vid, taken_at=db.now(), views=views, likes=1, comments=0)
    return vid


def test_strategy_explores_then_prefers_what_works(monkeypatch):
    monkeypatch.setattr(config, "TOPICS", "projects")
    monkeypatch.setitem(strategy.FACTS["topics"]["how-i-make-shorts"], "hook", None)
    first = strategy.choose()
    assert first["based_on_videos"] == 0
    for t in strategy.FACTS["topics"]:
        for h in config.HOOK_STYLES:
            add_video(t, h, 20000 if t == "rag-truth" else 50)
    add_video("tool-design", "result", 50)
    assert strategy.choose()["topic"] == "rag-truth"


def test_graph_revises_then_renders_and_waits(monkeypatch):
    monkeypatch.setattr(config, "FORMAT", "slides")
    good, _ = seed()
    bad = copy.deepcopy(good)
    bad["scenes"][4]["say"] = "Task success went from 80% to 99%."
    prompts = []

    def ask(purpose, prompt, schema, temperature=0.8):
        if purpose == "script":
            prompts.append(prompt)
            return copy.deepcopy(bad if len(prompts) == 1 else good)
        return {"hook": 8, "clarity": 8, "usefulness": 8, "accuracy": 9, "originality": 7, "problems": []}

    monkeypatch.setattr(llm, "ask_json", ask)
    monkeypatch.setattr(strategy, "choose", lambda: {"topic": "agent-reliability", "hook_style": "failure"})
    monkeypatch.setattr(render, "render", lambda s, p, n, r=None: 24.0)
    monkeypatch.setattr(render, "verify", lambda p, n: [])
    monkeypatch.setattr(config, "AUTO_PUBLISH", False)
    out = graph.run()
    assert out["outcome"] == "waiting for approval" and out["drafts"] == 2
    assert "99" in prompts[1] and "not in the facts" in prompts[1]
    assert db.query("SELECT status FROM videos")[0]["status"] == "ready"


def test_graph_rejects_after_the_last_draft(monkeypatch):
    monkeypatch.setattr(config, "FORMAT", "slides")
    bad, _ = seed()
    bad["scenes"] = bad["scenes"][:2]
    monkeypatch.setattr(llm, "ask_json", lambda *a, **k: copy.deepcopy(bad))
    out = graph.run()
    assert out["drafts"] == config.MAX_DRAFTS and "rejected" in out["outcome"]


@pytest.fixture(autouse=True)
def reviewer_that_passes(monkeypatch, request):
    """Most tests are not about the reviewer. Those that are ask for real_review."""
    from agent import predict, review
    if "real_review" in request.fixturenames:
        return
    monkeypatch.setattr(review, "video", lambda vid: {"passed": True, "technical": [], "content": [], "seen": {}})
    monkeypatch.setattr(review, "latest", lambda vid: {"passed": 1})
    monkeypatch.setattr(review, "trusted", lambda: True)
    monkeypatch.setattr(predict, "before_publishing", lambda vid: None)


@pytest.fixture
def real_review():
    pass


def ready():
    return db.insert("videos", title="T", script={"description": "d", "tags": []}, path="x.mp4", status="ready")


def test_publish_records_real_privacy_and_never_twice(monkeypatch):
    monkeypatch.setattr("agent.youtube.upload", lambda *a: {"id": "abc", "privacy": "private"})
    vid = ready()
    publish.publish(vid, "human")
    assert db.query("SELECT status FROM videos WHERE id=?", vid)[0]["status"] == "uploaded"
    with pytest.raises(RuntimeError, match="already uploaded"):
        publish.publish(vid)
    assert db.automation_rate() == 50


def test_daily_maximum(monkeypatch):
    monkeypatch.setattr("agent.youtube.upload", lambda *a: {"id": "abc", "privacy": "public"})
    monkeypatch.setattr(config, "MAX_PER_DAY", 1)
    publish.publish(ready())
    with pytest.raises(RuntimeError, match="Daily maximum"):
        publish.publish(ready())


def test_llm_falls_back_and_hides_the_key(monkeypatch):
    class Models:
        def generate_content(self, model, **k):
            if model == "a":
                raise RuntimeError("429 for key SECRET")
            return type("R", (), {"text": '{"ok": true}', "usage_metadata": None})()
    monkeypatch.setattr(llm, "_client", type("C", (), {"models": Models()})())
    monkeypatch.setattr(config, "GEMINI_API_KEY", "SECRET")
    monkeypatch.setattr(config, "GEMINI_MODELS", ["a", "b"])
    monkeypatch.setattr(llm, "_failed", {})
    assert llm.ask_json("t", "p", {"required": ["ok"]}) == {"ok": True}
    calls = db.query("SELECT model, ok, error FROM llm_calls ORDER BY id")
    assert [(c["model"], c["ok"]) for c in calls] == [("a", 0), ("b", 1)] and "SECRET" not in calls[0]["error"]
    llm.ask_json("t", "p", {"required": ["ok"]})  # the busy model is no longer tried first
    assert [c["model"] for c in db.query("SELECT model FROM llm_calls ORDER BY id")] == ["a", "b", "b"]


def test_reports_work_empty_and_filled():
    report.run()
    add_video("rag-truth", "failure", 1234)
    report.run()
    assert "1,234" in (config.REPORTS / "results.md").read_text(encoding="utf-8")


def test_every_scene_type_draws():
    timeline = [{"start": 0, "end": 2, "words": [{"word": "Hi.", "start": 0, "end": 1}]}]
    visuals = [s["visual"] for i in range(3) for s in seed(i)[0]["scenes"]]
    visuals.append({"type": "bars", "label": "Task success", "suffix": "%", "items": [{"label": "Before", "value": 80}, {"label": "After", "value": 98}]})
    assert {v["type"] for v in visuals} == set(create.TYPES)
    for v, m in zip(visuals, itertools.cycle(create.MOODS)):
        img = render.frame({"scenes": [{"visual": v, "mood": m}]}, timeline, render.caption_groups(timeline), 1.9, 2)
        assert img.shape == (1920, 1080, 4) and img[..., :3].std() > 20


def test_captions_follow_another_voice():
    """Line up a different speaker at a different speed, where the true scene starts are known."""
    from agent import voice
    if not (config.MODELS / voice.FILES[0]).exists():
        pytest.skip("voice model not downloaded")
    scenes = seed()[0]["scenes"][:4]
    guide, timeline = voice.kokoro(scenes)
    old = config.VOICE, config.VOICE_SPEED
    try:
        config.VOICE, config.VOICE_SPEED = "af_bella", 1.0
        other, truth = voice.kokoro(scenes)
    finally:
        config.VOICE, config.VOICE_SPEED = old
    at = voice.align(guide, other)
    errors = [abs(at(a["start"]) - b["start"]) for a, b in zip(timeline[1:], truth[1:])]
    print(errors)
    assert max(errors) < .25


def test_gemini_voice_falls_back(monkeypatch):
    from agent import voice
    guide = (voice.np.zeros(10), [{"start": 0}])
    monkeypatch.setattr(voice, "kokoro", lambda s: guide)
    monkeypatch.setattr(config, "GEMINI_API_KEY", "x")
    monkeypatch.setattr(config, "VOICE_ENGINE", "gemini")
    monkeypatch.setattr(voice, "gemini", lambda s: 1 / 0)
    assert voice.speak([])[0] is guide[0]


def test_gemini_voice_reads_the_audio(monkeypatch):
    import base64
    import io
    import wave
    from agent import voice
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(voice.RATE)
        w.writeframes((voice.np.sin(voice.np.arange(voice.RATE * 2) / 9) * 9000).astype("<i2").tobytes())
    data = base64.b64encode(buffer.getvalue()).decode()

    class Interactions:
        def create(self, **k):
            if k["model"] == config.GEMINI_TTS_MODELS[0]:
                raise RuntimeError("429")
            return type("R", (), {"output_audio": type("A", (), {"data": data})})()
    monkeypatch.setattr(llm, "_client", type("C", (), {"interactions": Interactions()})())
    a = voice.gemini([{"say": "one two three four five six"}])
    assert 1.9 < len(a) / voice.RATE < 2.1
    assert [r["ok"] for r in db.query("SELECT ok FROM llm_calls ORDER BY id")] == [0, 1]


@pytest.mark.parametrize("n", [424824, 505195, 240000, 240001, 240007])
def test_soundtrack_is_exactly_as_long_as_the_voice(n):
    from agent import sound
    speech = sound.noise(n).astype("float32")
    scenes = seed()[0]["scenes"]
    step = n / sound.RATE / len(scenes)
    timeline = [{"start": i * step, "end": (i + 1) * step} for i in range(len(scenes))]
    out = sound.mix(speech, scenes, timeline, [s["mood"] for s in scenes])
    assert len(out) == n and abs(out).max() <= 1


SKITS = sorted((config.ROOT / "skits").glob("*.json"))


def load_skit(i=0):
    s = json.loads(SKITS[i].read_text(encoding="utf-8"))
    return s, s["topic"]


@pytest.mark.parametrize("i", range(len(SKITS)))
def test_finished_skits_pass_every_rule(i):
    from agent import skit
    assert skit.problems(*load_skit(i)) == []


def test_everything_the_writer_may_use_exists_in_the_3d_set():
    from agent import skit
    stage = (config.ROOT / "stage" / "stage.js").read_text(encoding="utf-8")
    for a in skit.ACTIONS:
        assert a == "idle" or f"case '{a}'" in stage
    for m in skit.MOODS:
        assert m == "neutral" or f"'{m}'" in stage
    for c in skit.CAMERAS:
        assert f"{c}: [V(" in stage


@pytest.mark.parametrize("change,expected", [
    (lambda s: s["shots"][8].update(say="Test score? 80% to 99%."), "not in the facts"),
    (lambda s: s["shots"][7]["gate"].update(top="$250 + $999"), "not in the facts"),
    (lambda s: s["shots"][2].update(camera="boss"), "customer speaks but"),
    (lambda s: s["shots"][0]["agent"].update(mood="sleepy"), "needs a mood"),
    (lambda s: s["shots"][4].pop("slips"), "needs slips"),
    (lambda s: s["shots"][7].pop("gate"), "needs a gate"),
    (lambda s: s.update(sign=["ONE"]), "exactly 3 lines"),
])
def test_skit_rules_reject_bad_drafts(change, expected):
    from agent import skit
    s, topic = load_skit()
    change(s)
    assert any(expected in p for p in skit.problems(s, topic))


def test_agent_writes_a_skit_and_fixes_it(monkeypatch):
    from agent import skit
    good, topic = load_skit()
    bad = copy.deepcopy(good)
    bad["shots"][8]["say"] = "Test score? 80% to 99%."
    prompts = []

    def ask(purpose, prompt, schema, temperature=0.8):
        if purpose == "skit":
            prompts.append(prompt)
            return copy.deepcopy(bad if len(prompts) == 1 else good)
        return {"hook": 8, "clarity": 8, "usefulness": 8, "accuracy": 9, "originality": 7, "problems": []}

    monkeypatch.setattr(llm, "ask_json", ask)
    monkeypatch.setattr(config, "FORMAT", "skit")
    monkeypatch.setattr(strategy, "choose", lambda: {"topic": topic, "hook_style": "failure"})
    monkeypatch.setattr(skit, "make", lambda s, p: 30.0)
    monkeypatch.setattr(render, "verify", lambda p, n: [])
    monkeypatch.setattr(config, "AUTO_PUBLISH", False)
    out = graph.run()
    assert out["outcome"] == "waiting for approval" and out["drafts"] == 2
    assert "not in the facts" in prompts[1]
    assert db.query("SELECT source FROM videos")[0]["source"] == "agent"


def test_skit_soundtrack_matches_the_voices(monkeypatch):
    from agent import skit, voice
    monkeypatch.setattr(voice, "say", lambda text, name, speed: voice.np.sin(voice.np.arange(9001 + 700 * len(text)) / 20).astype("float32"))
    shots = json.loads((config.ROOT / "skits" / "01-loophole.json").read_text(encoding="utf-8"))["shots"]
    speech, timeline = skit.speak(shots)
    assert len(skit.soundtrack(speech, shots, timeline)) == len(speech)
    assert abs(timeline[-1]["end"] - len(speech) / voice.RATE) < .01
    assert all(a["end"] == b["start"] for a, b in zip(timeline, timeline[1:]))


PAGE = ("<html><script>var x = 'hidden 999';</script><p>ToolX is a free command line agent for developers. "
        "You start it with one command: npx toolx init in your project. Its makers report 40% fewer failed edits in "
        "their own benchmark. It does not work on Windows yet.</p>" + "<p>More text about ToolX and how it works.</p>" * 20)


def trend_world(monkeypatch, facts=None):
    """Two headlines, one readable page, and a model that also returns bad picks and unsupported facts."""
    from agent import trends
    monkeypatch.setattr(trends, "stories", lambda: [
        {"title": "ToolX: a free coding agent", "source": "https://toolx.dev/a", "read": "https://toolx.dev/a", "heat": "900 points", "rank": 900},
        {"title": "Broken page", "source": "https://toolx.dev/b", "read": "https://toolx.dev/b", "heat": "50 points", "rank": 50}])
    monkeypatch.setattr(trends, "repos", lambda: 1 / 0)
    monkeypatch.setattr(trends, "shorts", lambda: ["5,000 views: coding agents"])

    def fetch(url):
        if url.endswith("/b"):
            raise OSError("down")
        return PAGE
    monkeypatch.setattr(trends, "fetch", fetch)
    facts = facts or [
        {"fact": "ToolX is a free command line agent.", "quote": "ToolX is a free command line agent for developers"},
        {"fact": "You start it with npx toolx init.", "quote": "You start it with one command: npx toolx init in your project"},
        {"fact": "Its makers report 40% fewer failed edits.", "quote": "Its makers report 40% fewer failed edits in their own benchmark"},
        {"fact": "It is 90% faster.", "quote": "Its makers report 40% fewer failed edits in their own benchmark"},
        {"fact": "It won a prize.", "quote": "ToolX won the best developer tool prize this year"},
        {"fact": "It hides a number.", "quote": "var x = 'hidden 999' in the script of the page"}]

    def ask(purpose, prompt, schema, temperature=0.8):
        if purpose == "pick trends":
            return {"picks": [
                {"id": 1, "name": "Broken page", "angle": "a", "why": "w", "score": 10},
                {"id": 0, "name": "Other Tool", "angle": "a", "why": "w", "score": 9},
                {"id": 77, "name": "ToolX", "angle": "a", "why": "w", "score": 9},
                {"id": 0, "name": "ToolX", "angle": "Try a free coding agent", "why": "free and new", "score": 8}]}
        return {"facts": facts}
    monkeypatch.setattr(llm, "ask_json", ask)
    return trends


def test_trend_facts_need_a_real_quote_and_the_same_numbers(monkeypatch):
    trends = trend_world(monkeypatch)
    assert trends.find() == 1
    t = strategy.topic(trends.next_topic())
    assert t["name"] == "ToolX" and t["source"] == "https://toolx.dev/a" and t["kind"] == "trend"
    assert len(t["facts"]) == 3 and "90" not in strategy.fact_text(t["key"]) and "prize" not in str(t["facts"])


def test_topic_without_enough_facts_is_not_used(monkeypatch):
    trends = trend_world(monkeypatch, [{"fact": "It won.", "quote": "nobody wrote this sentence anywhere"}])
    with pytest.raises(RuntimeError, match="No trending topic"):
        trends.next_topic()


def test_first_topic_is_the_how_to_and_then_trends(monkeypatch):
    trend_world(monkeypatch)
    plan = strategy.choose()
    assert (plan["topic"], plan["hook_style"]) == ("how-i-make-shorts", "howto")
    db.insert("videos", topic="how-i-make-shorts", status="ready", title="x")
    first = strategy.choose()["topic"]
    assert first.startswith("trend-toolx")
    db.insert("videos", topic=first, status="rejected", title="y")
    with pytest.raises(RuntimeError, match="No trending topic"):
        strategy.choose()  # the same tool is not used twice


@pytest.mark.parametrize("url", ["http://a.com/x", "https://127.0.0.1/x", "https://localhost/x", "https://10.0.0.1/", "file:///etc/passwd", "https://nas.local/"])
def test_only_public_pages_are_read(url):
    from agent import trends
    with pytest.raises(ValueError):
        trends.fetch(url)


def test_trend_script_names_the_tool_and_claims_no_experience(monkeypatch):
    from agent import skit
    trends = trend_world(monkeypatch)
    key = trends.next_topic()
    s, _ = load_skit()
    s = {**copy.deepcopy(s), "title": "How ToolX fixes your code", "description": "A free tool."}
    for shot in s["shots"]:
        for k in ("slips", "gate"):
            shot.pop(k, None)
    found = " ".join(skit.problems(s, key))
    assert "ToolX must be said or shown" in found and "something striking" in found and "title must name" not in found
    s["shots"][0].update(who="narrator", say="I tested ToolX today!", alarm=True)
    found = " ".join(skit.problems(s, key))
    assert "own experience" in found and "striking" not in found and "must be said" not in found


def test_source_is_in_the_description(monkeypatch):
    trends = trend_world(monkeypatch)
    vid = ready()
    db.update("videos", vid, topic=trends.next_topic())
    sent = []
    monkeypatch.setattr("agent.youtube.upload", lambda *a: sent.append(a) or {"id": "abc", "privacy": "public"})
    publish.publish(vid)
    assert "Source: https://toolx.dev/a" in sent[0][2]
    assert "[ToolX](https://toolx.dev/a)" in report.results_md()


@pytest.mark.parametrize("i", range(len(SKITS)))
def test_drafts_without_expressions_are_filled_in(i):
    """The first real run failed because Gemini left out robots while only the narrator spoke."""
    from agent import skit
    s, topic = load_skit(i)
    for shot in s["shots"]:
        if shot["who"] == "narrator":
            for c in skit.CAST:
                shot.pop(c, None)
        elif shot.get("agent"):
            shot["agent"] = {"mood": "excited"}
    assert any("needs a mood" in p for p in skit.problems(copy.deepcopy(s), topic))
    assert skit.problems(skit.tidy(s), topic) == []


def test_tidy_leaves_finished_skits_alone():
    from agent import skit
    for i in range(len(SKITS)):
        s, _ = load_skit(i)
        seen = lambda k: [{x: y for x, y in shot.items() if x not in skit.CAST or x in skit.CAMERAS[shot["camera"]]} for shot in k["shots"]]
        assert seen(skit.tidy(copy.deepcopy(s))) == seen(s)


def test_tidy_puts_the_speaker_and_the_props_in_view():
    from agent import skit
    s = {"shots": [{"who": "narrator", "say": "Hi", "camera": "tight"}, {"who": "boss", "say": "Hi", "camera": "customer"},
                   {"who": "narrator", "say": "Hi", "camera": "boss", "gate": {"top": "a", "text": "b"}},
                   {"who": "agent", "say": "Hi", "camera": "gate"}]}
    out = skit.tidy(s, "trend")["shots"]
    assert [x["camera"] for x in out] == ["tight", "boss", "gate", "sign"] and out[0]["alarm"]


@pytest.mark.parametrize("accuracy,outcome", [(8, "waiting for approval"), (6, "rejected after 6 drafts")])
def test_best_correct_draft_is_used_when_the_critic_stays_unhappy(monkeypatch, accuracy, outcome):
    from agent import skit
    good, topic = load_skit()

    def ask(purpose, prompt, schema, temperature=0.8):
        if purpose == "skit":
            return copy.deepcopy(good)
        return {"hook": 5, "clarity": 7, "usefulness": 6, "accuracy": accuracy, "originality": 6, "problems": ["weak hook"]}
    monkeypatch.setattr(llm, "ask_json", ask)
    monkeypatch.setattr(strategy, "choose", lambda: {"topic": topic, "hook_style": "failure"})
    monkeypatch.setattr(skit, "make", lambda s, p: 30.0)
    monkeypatch.setattr(render, "verify", lambda p, n: [])
    monkeypatch.setattr(config, "AUTO_PUBLISH", False)
    assert graph.run()["outcome"] == outcome


GOOD_SEEN = {"about": "x", "hook": 8, "easy_to_follow": 8, "problems": []}


@pytest.fixture(scope="session")
def clip(tmp_path_factory):
    """A real 9 second file with moving pictures and sound."""
    from agent import review
    out = tmp_path_factory.mktemp("clip") / "clip.mp4"
    review.ffmpeg("-f", "lavfi", "-i", "testsrc2=s=1080x1920:r=10:d=9", "-f", "lavfi", "-i", "sine=f=300:d=9", "-c:v", "libx264",
                  "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac", str(out))
    return out


def finished(clip, status="ready", source="agent"):
    s, topic = load_skit()
    return db.insert("videos", title=s["title"], topic=topic, hook_style="failure", script=s, path=str(clip), duration=9.0,
                     status=status, source=source)


def test_trial_catches_every_broken_copy(real_review, monkeypatch, clip):
    """The files are really broken and really measured. Only Gemini's eyes and ears are faked."""
    from agent import review
    s, _ = load_skit()
    watched = []

    def watch(path):
        watched.append(path.stem)
        return {**GOOD_SEEN, "transcript": "zorp blip" if path.stem == "backwards" else review.spoken(s)}
    monkeypatch.setattr(review, "watch", watch)
    monkeypatch.setattr(llm, "ask_json", lambda p, prompt, *a: {"unsupported": ["It won the Nobel Prize"] if "Nobel" in prompt else []})
    assert not review.trusted()
    assert review.trial(finished(clip)) and review.trusted()
    assert watched == ["clip", "backwards", "clip"]  # silence and black are found without Gemini
    assert "5 of 5 judged correctly" in report.results_md()
    monkeypatch.setattr(llm, "ask_json", lambda *a: {"unsupported": []})
    assert not review.trial(1) and not review.trusted()  # it missed the false claim, so it loses its trust


def test_agent_cannot_publish_without_a_passed_review_and_trial(real_review, monkeypatch, clip):
    from agent import review
    monkeypatch.setattr("agent.youtube.upload", lambda *a: {"id": "abc", "privacy": "public"})
    monkeypatch.setattr(llm, "ask_json", lambda *a: 1 / 0)  # no prediction, which must not matter
    vid = finished(clip)
    with pytest.raises(RuntimeError, match="has not passed"):
        publish.publish(vid)
    db.insert("reviews", video_id=vid, at=db.now(), passed=1, problems=[], seen={})
    with pytest.raises(RuntimeError, match="trial"):
        publish.publish(vid)
    db.set_setting("reviewer trial", '{"ok": true}')
    assert "abc" in publish.publish(vid)
    assert set(db.jobs(db.query("SELECT * FROM videos")[0]).values()) == {"agent"}


@pytest.mark.parametrize("auto,trusted,reviews,outcome,made", [
    (True, True, ["pass"], "published", 1), (True, False, ["pass"], "waiting for approval", 1),
    (False, True, ["pass"], "waiting for approval", 1), (True, True, ["content", "pass"], "published", 2),
    (True, True, ["content", "content"], "waiting for approval", 2), (True, True, ["technical"], "waiting for approval", 1),
    (True, True, ["crash"], "waiting for approval", 1)])
def test_review_decides_what_happens_next(monkeypatch, auto, trusted, reviews, outcome, made):
    from agent import review, skit
    good, topic = load_skit()
    prompts, left = [], list(reviews)

    def ask(purpose, prompt, schema, temperature=0.8):
        if purpose == "skit":
            prompts.append(prompt)
            return copy.deepcopy(good)
        return {**dict.fromkeys(create.SCORES, 9), "problems": []}

    def look(vid):
        r = left.pop(0)
        if r == "crash":
            raise OSError
        return {"passed": r == "pass", "technical": ["dark"] * (r == "technical"), "content": ["sign is hidden"] * (r == "content"), "seen": {}}
    monkeypatch.setattr(llm, "ask_json", ask)
    monkeypatch.setattr(review, "video", look)
    monkeypatch.setattr(review, "trusted", lambda: trusted)
    monkeypatch.setattr(strategy, "choose", lambda: {"topic": topic, "hook_style": "failure"})
    monkeypatch.setattr(skit, "make", lambda s, p: 30.0)
    monkeypatch.setattr(render, "verify", lambda p, n: [])
    monkeypatch.setattr(create, "too_similar", lambda t: [])
    monkeypatch.setattr(config, "AUTO_PUBLISH", auto)
    monkeypatch.setattr(publish, "publish", lambda vid: "published")
    assert graph.run()["outcome"] == outcome
    assert len(db.query("SELECT id FROM videos")) == made and ("sign is hidden" in prompts[-1]) == (made == 2)


def test_autopilot_never_sends_a_starter_video(monkeypatch):
    from agent import __main__ as cli
    monkeypatch.setattr(config, "AUTO_PUBLISH", True)
    monkeypatch.setattr(config, "PUBLISH_TIMES", [datetime.now().strftime("%H:%M")])
    db.set_setting("channel_id", "c")
    db.insert("videos", title="starter", source="starter", status="ready")
    db.insert("videos", title="unreviewed", source="agent", status="ready")
    ok = db.insert("videos", title="passed", source="agent", status="ready")
    db.insert("reviews", video_id=1, at=db.now(), passed=1)
    db.insert("reviews", video_id=ok, at=db.now(), passed=1)
    sent = []
    monkeypatch.setattr(publish, "publish", lambda vid: sent.append(vid))
    monkeypatch.setattr(publish, "measure", lambda: 0)
    monkeypatch.setattr(cli.time, "sleep", lambda s: (_ for _ in ()).throw(KeyboardInterrupt))
    with pytest.raises(KeyboardInterrupt):
        cli.autopilot()
    assert sent == [ok]


def test_prediction_is_stored_first_never_changed_and_then_judged(real_review, monkeypatch):
    from agent import predict
    guess = {"low": 100, "expected": 200, "high": 400, "why": "small channel", "biggest_doubt": "the topic may take off"}
    monkeypatch.setattr(llm, "ask_json", lambda *a: dict(guess))
    vid = ready()
    assert predict.before_publishing(vid)["mid"] == 200
    guess["expected"] = 9999
    assert predict.before_publishing(vid) is None  # a second try cannot replace it
    t = datetime.now(timezone.utc) - timedelta(hours=30)
    db.update("videos", vid, published_at=t.isoformat(), youtube_id="a", status="published", hook_style="failure")
    db.insert("metrics", video_id=vid, taken_at=(t + timedelta(hours=20)).isoformat(), views=1000)
    assert predict.judge() == 0  # not 24 hours old at the last measurement
    db.insert("metrics", video_id=vid, taken_at=(t + timedelta(hours=28)).isoformat(), views=1800)
    assert predict.judge() == 1
    p = db.query("SELECT * FROM predictions")[0]
    assert (p["actual"], p["mid"]) == (1400, 200)
    past = predict.history()
    assert predict.correction(past) > 1 and predict.surprise("hook_style", "failure", past) > 0
    assert predict.surprise("hook_style", "question", past) == 0
    guess["expected"] = 200
    second = predict.before_publishing(ready())
    assert second["mid"] > 200  # the first miss corrects the next prediction
    assert "Inside the predicted range: 0 of 1" in report.results_md()


def test_per_video_automation_ignores_retries_and_keeps_human_work():
    a = db.insert("videos", title="mine", source="starter", youtube_id="1", published_at=db.now())
    db.step("approve video", "human", a)
    assert db.automation_per_video() == 20
    b = db.insert("videos", title="agent", source="agent", youtube_id="2", published_at=db.now())
    db.insert("reviews", video_id=b, at=db.now(), passed=1)
    for _ in range(50):
        db.step("write script", "agent", b)
    assert db.automation_per_video() == 60 and db.automation_per_video(True) == 100
    db.step("approve video", "human", b)
    assert db.automation_per_video(True) == 80
