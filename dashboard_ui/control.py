"""The pages that run the agent: Studio (make, review, publish), Audience and Setup."""
import json
import os
import time
from html import escape
from pathlib import Path

import streamlit as st

from agent import audience, config, db, jobs, locks, publish, review, schedule
from dashboard_ui import data


def head(title: str, *lines: str) -> None:
    st.html(f'<h2 class="t">{escape(title)}</h2>' + "".join(f'<p class="s">{escape(x)}</p>' for x in lines))


def line(text: str) -> None:
    st.html(f'<p class="s">{escape(text)}</p>')


def act(done: str, fn, *args) -> None:
    """Do what a click asked for, then show the result."""
    for key in ("problem", "ask"):
        st.session_state.pop(key, None)
    try:
        with st.spinner("One moment"):
            fn(*args)
        if done:
            st.toast(done)
            st.session_state["said"] = done
    except (RuntimeError, ValueError, OSError) as e:
        st.session_state.pop("said", None)
        st.session_state["problem"] = str(e)
    st.rerun()


def messages() -> None:
    if "problem" in st.session_state:
        st.error(st.session_state["problem"])


def confirm(key: str, text: str, yes: str, done: str, fn, *args) -> bool:
    """Ask on the page itself. It stays open when the page refreshes. True while it is open."""
    if st.session_state.get("ask") != key:
        return False
    with st.container(border=True, key=f"ask_{key}"):
        line(text)
        a, b = st.columns(2)
        if a.button(yes, type="primary", key=f"yes_{key}", width="stretch"):
            act(done, fn, *args)
        if b.button("Cancel", key=f"no_{key}", width="stretch"):
            st.session_state.pop("ask")
            st.rerun()
    return True


def ask(key: str) -> None:
    st.session_state["ask"] = key
    st.session_state.pop("problem", None)
    st.rerun()


@st.cache_data(ttl=20, show_spinner=False)
def older(data_folder: str) -> tuple[list[str], bool]:
    return locks.older()


@st.fragment(run_every="10s")
def watch_older(shown: list[str]) -> None:
    if older(str(config.DATA))[0] != shown:
        st.rerun()


def ready() -> bool:
    return bool(config.GEMINI_API_KEY and config.YOUTUBE_API_KEY and db.get_setting("channel_id"))


# ---------- Studio ----------

def studio() -> None:
    if not ready():
        with st.container(key="glass_first"):
            head("Finish the setup first", "The agent needs two free keys and your YouTube sign-in. The Setup page takes you through it.")
        return
    found, sure = older(str(config.DATA))
    if found:
        with st.container(key="glass_older"):
            head("An older agent window is still open", f"It is running: {', '.join(found)}. Close that window. This page notices it within "
                 "half a minute. Until then some buttons stay off, so that nothing runs or gets published twice.")
            watch_older(found)
    elif not sure:
        st.caption("This computer did not let the app check for other agent windows. Close any that you opened yourself.")
    blocked = bool(found)
    with st.container(key="glass_make"):
        make(blocked)
    with st.container(key="glass_review"):
        reviews(blocked)
    with st.container(key="glass_publish"):
        left, right = st.columns(2, gap="large")
        with left:
            switch(blocked)
        with right:
            outbox(blocked)


@st.fragment(run_every="4s")
def progress() -> None:
    s = locks.status("make")
    if s.get("total"):
        st.progress(min(1.0, s.get("done", 0) / s["total"]), text=f"{s.get('done', 0)} of {s['total']} ready")
    last = jobs.tail("make", 5) if s.get("pid") else []
    if last:
        st.code("\n".join(last), language=None, wrap_lines=True)


def make(blocked: bool) -> None:
    s = locks.status("make")
    if s["on"]:
        what = s.get("what") or "working"
        head("1. Make videos", f"{what[0].upper()}{what[1:]}, started {data.ago(s['at']) if s.get('at') else 'just now'}. "
             "You can close this window. The work goes on while the computer is awake.")
        progress()
        if s.get("total"):
            if s["stopping"]:
                line("It will stop after the current video.")
            elif st.button("Stop after this video", key="stop_make"):
                act("", locks.ask_stop, "make")
        return
    each = data.minutes_per_video()
    auto = locks.status("autopilot")
    head("1. Make videos", "The agent picks a different topic for each one, writes it, draws it and checks it. "
         + ("The schedule is on without approval, so it may publish them by itself." if auto["on"] and auto.get("mode") != "approved"
            else "Nothing is published until you approve it."))
    who = audience.chosen()
    line(f"These videos are for: {who['name']}. You can change this on the Audience page.")
    if not audience.ready(who):
        line("This audience has no research yet. Start the research on the Audience page first.")
        blocked = True
    count = st.number_input("How many", 1, 10, 5, key="count", width=160)
    if each:
        line(f"This takes about {each * count} minutes, going by your last videos.")
    if st.button(f"Make {count} video{'s' * (count > 1)}", type="primary", key="make", disabled=blocked):
        act("Started", jobs.start, "batch", str(count))
    if s["lost"]:
        line("The last job was stopped before it finished.")
    elif s.get("ok") is False:
        line(f"The last job ended with a problem: {s.get('message') or 'unknown'}")
    elif s.get("total"):
        line(f"Last time {s['done']} of {s['total']} were ready.")
    if s.get("problems"):
        with st.expander("What did not work"):
            for p in s["problems"]:
                line(p)


def verdict(v: dict, blocked: bool) -> None:
    r = review.latest(v["id"])
    if not r:
        line("The agent has not watched this one yet.")
        if st.button("Let the agent watch it", key=f"watch_{v['id']}", disabled=blocked or locks.status("make")["on"]):
            act("Started", jobs.start, "review", str(v["id"]))
    elif r["passed"]:
        line("The agent watched it and found no problems.")
    else:
        line("The agent found: " + "; ".join(json.loads(r["problems"] or "[]"))[:400])


def rename(v: dict, title: str) -> None:
    with locks.hold("upload", "changing a title"):
        publish.retitle(v["id"], title)


def approve_all(ids: list[int]) -> None:
    for i in ids:
        schedule.approve(i)


def reviews(blocked: bool) -> None:
    videos = schedule.undecided()
    if not videos:
        head("2. Review", "No video is waiting for you.")
    else:
        head("2. Review", f"{len(videos)} video{'s are' if len(videos) > 1 else ' is'} waiting for you. Approved videos go into the queue and are "
             "published one at a time. You can still take them out before that.")
    if len(videos) > 1:
        ids = [v["id"] for v in videos]
        if not confirm("all", f"Approve all {len(ids)} videos? This says that you watched each one.", f"Approve all {len(ids)}", "Approved", approve_all, ids):
            if st.button(f"Approve all {len(ids)}", key="approve_all"):
                ask("all")
    for start in range(0, len(videos), 3):
        for col, v in zip(st.columns(3, gap="medium"), videos[start:start + 3]):
            with col:
                if v["path"] and Path(v["path"]).is_file():
                    st.video(v["path"])
                else:
                    line("The video file is missing.")
                title = st.text_input("Title", v["title"], max_chars=100, key=f"title_{v['id']}_{v['title']}")
                if title.strip() != v["title"]:
                    if st.button("Save title", key=f"save_{v['id']}"):
                        act("Title saved", rename, v, title)
                verdict(v, blocked)
                a, b = st.columns(2)
                if a.button("Approve", type="primary", key=f"approve_{v['id']}", width="stretch"):
                    act("Approved", schedule.approve, v["id"])
                if b.button("Reject", key=f"reject_{v['id']}", width="stretch"):
                    act("Rejected", schedule.decline, v["id"])
    gone = db.query("SELECT id, title FROM videos WHERE status='declined' ORDER BY id DESC")
    if gone:
        with st.expander(f"Rejected videos ({len(gone)})"):
            for v in gone:
                a, b = st.columns([4, 1])
                with a:
                    line(f"{v['id']}. {v['title']}")
                if b.button("Bring back", key=f"back_{v['id']}"):
                    act("It is back in the review", schedule.restore, v["id"])


def turn_on(mode: str) -> None:
    if mode == "full":
        config.save("AUTO_PUBLISH", "true")
        jobs.start("autopilot")
    else:
        jobs.start("autopilot", "--approved")


def reach() -> str:
    return {"public": "Everyone can see it", "unlisted": "Only people with the link can see it", "private": "Only you can see it"}.get(config.PRIVACY, config.PRIVACY)


def switch(blocked: bool) -> None:
    auto = locks.status("autopilot")
    times = ", ".join(data.when(t).split(", ")[1] for _, t in schedule.slots(data.datetime.now()))
    head("3. Publish one at a time", f"One video goes out at {times}, at most {config.MAX_PER_DAY} a day. "
         f"Published today: {publish.published_today()}.")
    if auto["on"]:
        if auto["stopping"]:
            line("The schedule is turning off. It finishes what it is doing first.")
        else:
            line("The schedule is on. " + ("Only videos that you approved are published." if auto.get("mode") == "approved"
                 else "It also publishes videos that you did not approve, when they passed the agent's own review."))
            if st.button("Turn off the schedule", key="off"):
                act("", locks.ask_stop, "autopilot")
    else:
        if auto["lost"]:
            line("The schedule was stopped, for example by a restart of the computer.")
        elif auto.get("ok") is False and auto.get("message"):
            line(f"The schedule stopped: {auto['message']}")
        mode = st.radio("What may it publish?", schedule.MODES, key="mode", format_func={
            "approved": "Only videos that I approved", "full": "Any video that passed the agent's review, without asking me"}.get)
        trusted = mode == "approved" or review.trusted()
        if not trusted:
            line("First the agent has to prove that it can spot bad videos. This test takes a few minutes and needs one finished video.")
            if st.button("Test the agent's review", key="trial", disabled=blocked or locks.status("make")["on"]):
                act("Started", jobs.start, "trial")
        text = ("Turn on publishing without your approval? New videos then go to YouTube at the times above, and it makes new ones when none is left. "
                f"{reach()}.")
        if not confirm("full", text, "Turn it on", "The schedule is on", turn_on, "full"):
            if st.button("Turn on the schedule", type="primary", key="on", disabled=blocked or not trusted):
                if mode == "full":
                    ask("full")
                act("The schedule is on", turn_on, mode)


def outbox(blocked: bool) -> None:
    auto, upload, line_up = locks.status("autopilot"), locks.status("upload"), schedule.queue()
    if upload["on"]:
        line(f"Now {upload.get('what') or 'uploading'}.")
    elif upload.get("ok") is False:
        line(f"The last upload did not work: {upload.get('message') or 'unknown reason'}")
    if not line_up:
        line("The queue is empty.")
        return
    head(f"In the queue: {len(line_up)}")
    if not auto["on"]:
        line("These times count once you turn on the schedule.")
    plan = schedule.upcoming(len(line_up))
    for n, v in enumerate(line_up):
        due = data.when(plan[n]) if n < len(plan) else "later"
        with st.container(key=f"row_{v['id']}"):
            words, now, out = st.columns([5, 2, 2], vertical_alignment="center")
            words.html(f'<p class="s"><b>{escape(due)}</b><br>{v["id"]}. {escape(v["title"])}</p>')
            if v["error"]:
                words.caption(f"The last try failed: {v['error']}")
            if now.button("Publish now", key=f"now_{v['id']}", disabled=blocked or upload["on"], width="stretch"):
                ask(f"now_{v['id']}")
            if out.button("Take out", key=f"out_{v['id']}", disabled=upload["on"], width="stretch"):
                act("Back in the review", schedule.withdraw, v["id"])
            confirm(f"now_{v['id']}", f"Publish \"{v['title']}\" on YouTube now? {reach()}.", "Yes, publish now", "Publishing started",
                    jobs.start, "publish", str(v["id"]))


# ---------- Audience ----------

ASSIGNMENT = "The VideoSDK assignment asks for AI agent builders and developers, so keep that audience until you have submitted it."


def make_draft(name: str) -> None:
    st.session_state["draft"] = audience.draft(name)


def use_draft(profile: dict) -> None:
    audience.add(profile)
    st.session_state.pop("draft")


def audience_page() -> None:
    now, drafted = audience.chosen(), st.session_state.get("draft")
    with st.container(key="glass_audience"):
        head(f"Videos are for: {now['name']}",
             "The agent uses this to search for channels, choose topics, write scripts and check them.")
        if now["id"] != 1:
            line(ASSIGNMENT)
        if locks.status("make")["on"]:
            line("The work that is going on now keeps the audience it started with. A change counts from the next one.")
    left, right = st.columns(2, gap="medium")
    with left, st.container(key="glass_new_audience"):
        if drafted:
            show_draft(drafted)
        else:
            head("Change the audience", "Describe the new audience in a few words. The agent suggests what to search for, and nothing changes until you agree.")
            with st.form("new_audience", border=False):
                name = st.text_input("New audience", placeholder="For example: indie game developers", max_chars=80, key="audience_name")
                if st.form_submit_button("Show me the plan", type="primary", disabled=not config.GEMINI_API_KEY):
                    act("", make_draft, name)
            others = [a for a in audience.every() if a["id"] != now["id"]]
            if others:
                line("Or go back to an audience that you used before. Its research is still there.")
            for a in others:
                if st.button(f"Use {a['name']}", key=f"audience_{a['id']}"):
                    act("The audience is changed", audience.choose, a["id"])
    with right, st.container(key="glass_audience_research"):
        research("Research for this audience")


def show_draft(p: dict) -> None:
    head(f"Plan for: {p['name']}", f"Videos for {p['viewers']}.")
    line("Topics: " + "; ".join(f"{k} ({v})" for k, v in p["areas"].items()) + ".")
    line(f"Left out: {p['leave_out']}.")
    line(f"How it rates channels, from 0 to 10: {p['relevance']}")
    with st.expander("What it will search for"):
        line("YouTube channels: " + ", ".join(p["searches"] + p["extra_searches"]))
        line("Hacker News: " + ", ".join(p["news_searches"]))
        line("GitHub: " + ", ".join(p["project_searches"]))
    if not p["enough_news"]:
        line("The agent finds topics on Hacker News and GitHub. They may have little for these people, so it may often find no topic.")
    line("A new audience needs its own research before the agent can make videos for it. Your current research is kept.")
    line(ASSIGNMENT)
    a, b = st.columns(2)
    if a.button("Use this audience", type="primary", key="use_draft", width="stretch"):
        act("The audience is changed", use_draft, p)
    if b.button("Cancel", key="drop_draft", width="stretch"):
        st.session_state.pop("draft")
        st.rerun()


# ---------- Setup ----------

def save_key(name: str, field: str) -> None:
    config.save(name, st.session_state[field].strip())


def save_client(raw: bytes) -> None:
    try:
        found = json.loads(raw)
    except ValueError:
        found = {}
    if not isinstance(found, dict) or not {"client_id", "client_secret"} <= set(found.get("installed") or {}):
        raise ValueError("This is not the right file. In Google Cloud choose the type Desktop app, then download its JSON file.")
    config.SECRETS.mkdir(parents=True, exist_ok=True)
    (config.SECRETS / "client_secret.json").write_bytes(raw)


def choose_channel(yes: bool) -> None:
    waiting = json.loads(db.get_setting("channel to confirm") or "{}")
    if yes:
        db.set_setting("channel_id", waiting["id"])
        db.set_setting("channel name", waiting["title"])
    else:
        (config.SECRETS / "token.json").unlink(missing_ok=True)
    db.set_setting("channel to confirm", "{}")


def key_step(number: int, title: str, name: str, saved: bool, link: str, *how: str) -> None:
    with st.container(key=f"glass_{name}"):
        head(f"{number}. {title}" + (" (done)" if saved else ""), *how)
        st.link_button("Open the page", link)
        with st.form(f"form_{name}", border=False):
            st.text_input("Paste a new key to replace the saved one" if saved else "Paste the key", type="password", key=f"field_{name}", autocomplete="off")
            if st.form_submit_button("Save", type="secondary" if saved else "primary"):
                act("Key saved", save_key, name, f"field_{name}")


def setup() -> None:
    client, channel = (config.SECRETS / "client_secret.json").exists(), db.get_setting("channel_id")
    with st.container(key="glass_intro"):
        head("Setup", "Do these steps once, from top to bottom. Everything is free. If a page asks for a card or billing, skip that page.",
             "Your keys stay on this computer, in this folder.")
    left, right = st.columns(2, gap="medium")
    with left:
        key_step(1, "Gemini key", "GEMINI_API_KEY", bool(config.GEMINI_API_KEY), "https://aistudio.google.com/apikey",
                 "The agent writes and checks scripts with it. Create an API key and copy it. Do not set up billing.")
        key_step(2, "YouTube key", "YOUTUBE_API_KEY", bool(config.YOUTUBE_API_KEY), "https://console.cloud.google.com/apis/library/youtube.googleapis.com",
                 "The agent researches channels and counts views with it. Create a project, enable YouTube Data API v3, then open Credentials, "
                 "Create credentials, API key.")
    with right:
        with st.container(key="glass_client"):
            head("3. Permission to upload" + (" (done)" if client else ""), "In the same project, set up the consent screen as External and add your own Gmail "
                 "as a test user. Then create an OAuth client ID of the type Desktop app and download the JSON file.")
            st.link_button("Open the page", "https://console.cloud.google.com/auth/clients")
            f = st.file_uploader("The JSON file", type="json", key="client_file")
            if f and st.button("Save the file", type="primary", key="save_client"):
                act("File saved", save_client, f.getvalue())
        with st.container(key="glass_signin"):
            sign_in(client, channel)
        with st.container(key="glass_research"):
            research()
    with st.container(key="glass_quit"):
        turn_off()


def sign_in(client: bool, channel: str | None) -> None:
    waiting, upload = json.loads(db.get_setting("channel to confirm") or "{}"), locks.status("upload")
    name = db.get_setting("channel name") or channel
    head("4. Sign in to YouTube" + (" (done)" if channel else ""),
         f"Videos go to {name}." if channel else "Google opens in your browser. It warns that the app is not verified, because it is your own app. Choose Continue.")
    if waiting:
        line(f"You signed in to {waiting['title']}. Should the agent upload to this channel?")
        a, b = st.columns(2)
        if a.button(f"Yes, use {waiting['title']}", type="primary", key="channel_yes", width="stretch"):
            act("Channel saved", choose_channel, True)
        if b.button("No, sign in again", key="channel_no", width="stretch"):
            act("", choose_channel, False)
    elif upload["on"]:
        line("Finish the sign-in in your browser. This page goes on by itself.")
    else:
        if upload.get("what") == "signing in to YouTube" and upload.get("ok") is False:
            line(upload.get("message") or "The sign-in was not finished.")
        if st.button("Sign in again" if channel else "Sign in", type="secondary" if channel else "primary", key="signin", disabled=not client):
            act("Your browser opens", jobs.start, "signin")


def research(title: str = "5. Learn from other channels") -> None:
    n = audience.researched(audience.chosen()["id"])
    s = locks.status("make")
    enough = n >= config.TARGET_ACCOUNTS
    head(title + (" (done)" if enough else ""), f"The agent looks for new channels that do well and learns from them. Found so far: {n} of "
         f"{config.TARGET_ACCOUNTS}. This can take 20 minutes, and you can continue it later.")
    if s["on"]:
        line(f"Now {s.get('what') or 'working'}.")
        progress()
    elif not enough:
        if s.get("what") == "researching channels" and s.get("ok") is False:
            line(s.get("message") or "")
        if st.button("Start", type="primary", key="research", disabled=not (config.GEMINI_API_KEY and config.YOUTUBE_API_KEY)):
            act("Started", jobs.start, "research")


def turn_off() -> None:
    head("Turn off the app", "Videos that are being made and the schedule go on without it.")
    if st.button("Turn off this app", key="quit"):
        st.info("The app is off. You can close this window. Double-click Shorts Agent to open it again.")
        time.sleep(1.5)
        os._exit(0)
