"""streamlit run dashboard.py"""
import base64
import json
from datetime import datetime
from html import escape
from pathlib import Path

import altair as alt
import pandas as pd
import streamlit as st

from agent import audience, db, learn, report, strategy
from dashboard_ui import control, data

UI = Path(__file__).parent / "dashboard_ui"
INK, AGENT = "#14212b", "#0e87a3"
PAGES = ["Studio", "Replay", "Automation", "Decisions", "Results", "Research", "Log", "Audience", "Setup"]

st.set_page_config(page_title="Agent Debug Log", page_icon="🤖", layout="wide")


def asset(name: str) -> str:
    return (UI / name).read_text(encoding="utf-8")


replay = st.components.v2.component("agent_replay", html=asset("replay.html"), css=asset("replay.css"), js=asset("replay.js"))
font = base64.b64encode((UI / "display.woff2").read_bytes()).decode()
st.html(f"<style>{asset('style.css').replace('__FONT__', font)}</style>")
st.html('<div class="orbs" aria-hidden="true"><i></i><i></i><i></i><i></i></div>')

FACES = {
    "happy": '<path d="M36 58q7-10 14 0M70 58q7-10 14 0" class="l"/><path d="M50 72q10 9 20 0" class="l"/>',
    "work": '<g class="eyes"><rect x="36" y="48" width="13" height="17" rx="6" fill="#5fe9fb"/><rect x="71" y="48" width="13" height="17" rx="6" fill="#5fe9fb"/></g><path d="M52 75h16" class="l"/>',
    "wait": '<g class="eyes"><path d="M35 54h16a8 9 0 0 1-16 0zM69 54h16a8 9 0 0 1-16 0z" fill="#5fe9fb"/></g><path d="M50 73q10 7 20-1" class="l"/>',
}


def head(mood: str) -> str:
    """The robot from the channel, as an image, because st.html removes parts of an inline SVG."""
    svg = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 120 120"><style>.l{stroke:#5fe9fb;stroke-width:4.5;fill:none;stroke-linecap:round}'
           '.eyes{animation:b 4.5s infinite;transform-box:fill-box;transform-origin:center}@keyframes b{0%,94%,100%{transform:scaleY(1)}97%{transform:scaleY(.1)}}'
           '@media (prefers-reduced-motion:reduce){.eyes{animation:none}}</style>'
           '<defs><radialGradient id="shell" cx=".35" cy=".2" r="1"><stop offset="0" stop-color="#fff"/><stop offset=".6" stop-color="#eef2f5"/>'
           '<stop offset="1" stop-color="#a9b8c2"/></radialGradient></defs>'
           '<path d="M60 28V14" stroke="#1f6f80" stroke-width="4"/><circle cx="60" cy="11" r="11" fill="#fff" opacity=".5"/><circle cx="60" cy="11" r="6.5" fill="#fff"/>'
           '<rect x="3" y="48" width="15" height="30" rx="6" fill="#2cc3da"/><rect x="102" y="48" width="15" height="30" rx="6" fill="#2cc3da"/>'
           '<rect x="12" y="26" width="96" height="74" rx="23" fill="url(#shell)"/><rect x="21" y="34" width="78" height="57" rx="13" fill="#0c1116"/>'
           f'<path d="M27 38h64L72 52H25z" fill="#fff" opacity=".08"/>{FACES[mood]}</svg>')
    return f'<img alt="" src="data:image/svg+xml;base64,{base64.b64encode(svg.encode()).decode()}">'


@st.fragment(run_every="5s")
def header() -> None:
    """Looks for new log entries every 5 seconds, and refreshes the page only when there are some."""
    now = data.signature()
    changed = st.session_state.get("seen", now) != now
    st.session_state["seen"] = now
    whole_page = st.session_state.pop("whole_page", False)
    if changed and not whole_page:  # during a whole-page run the page is new anyway, and a rerun would lose the click
        st.rerun()
    s = data.state()
    st.html(f'<div class="top">{head(s["mood"])}<div><h1>Agent Debug Log</h1><p class="glass">{escape(s["text"])}</p></div></div>')


def text(title: str, *lines: str) -> None:
    st.html((f'<h2 class="t">{escape(title)}</h2>' if title else "") + "".join(f'<p class="s">{escape(x)}</p>' for x in lines))


def local(times: pd.Series) -> pd.Series:
    """The log is in UTC. Tables show the time on this computer."""
    return pd.to_datetime(times, utc=True).dt.tz_convert(datetime.now().astimezone().tzinfo).dt.tz_localize(None)


def goals(t: dict) -> None:
    auto = t["automation"]
    tiles = [("Total views", t["views"], 25_000, ""), ("Best video", t["best"], 10_000, " views"), ("Published videos", t["published"], 3, ""),
             ("Channels researched", t["accounts"], 20, ""), ("Steps done by the agent", None if auto is None else round(auto), 90, "%")]
    out = []
    for label, value, goal, unit in tiles:
        shown = "None yet" if value is None else f"{value:,}{'%' if unit == '%' else ''}"
        # Compared before rounding, so 89.6% never counts as reached.
        reached = (auto or 0) >= goal if unit == "%" else value >= goal
        width = min(100, 100 * (value or 0) / goal)
        out.append(f'<div class="goal glass"><span>{label}</span><b>{shown}</b><div class="meter"><i style="width:{width:.1f}%"></i></div>'
                   f'<small>{"Goal reached: " if reached else "Goal: "}{goal:,}{unit}</small></div>')
    st.html(f'<div class="goals">{"".join(out)}</div>')


def chart(c: alt.Chart, height: int) -> None:
    st.altair_chart(c.properties(height=height, background="transparent").configure_view(stroke=None).configure_axis(
        labelColor=INK, titleColor=INK, labelFontSize=14, titleFontSize=14, titleFontWeight="normal", gridColor="#14212b22",
        domainColor="#14212b55", tickColor="#14212b55", labelLimit=320), theme=None)


def replay_page() -> None:
    every = data.runs()
    choices = {"Everything so far": None, **{data.name(r): r for r in reversed(every)}}
    pick = st.selectbox("Replay", list(choices), key="run", width=560)
    run = choices[pick]
    events = data.events(run["steps"] if run else db.query("SELECT * FROM steps ORDER BY id"))
    if not events:
        with st.container(key="glass_empty"):
            text("Nothing to replay yet", "Each step the agent takes will show up here.")
        return
    newest = run is None or run is every[-1]
    replay(data={"run": pick, "stages": data.STAGES, "events": events[-80:], "next": data.state()["next"] if newest else None}, key="replay")
    if len(events) > 80:
        st.caption("This shows the newest 80 steps. The Log page has older ones.")


def automation_page() -> None:
    d = data.split()
    total = d["agent"] + d["human"]
    if not total:
        with st.container(key="glass_empty"):
            text("No steps yet", "The agent logs who did each step, and this page counts them.")
        return
    left, right = st.columns([3, 2], gap="medium")
    with left, st.container(key="glass_split"):
        rate = db.automation_rate()
        by_video, own = db.automation_per_video(), db.automation_per_video(True)
        if by_video is not None:
            text("Counted per published video", f"{by_video:.0f}% of the 5 jobs behind each video were done by the agent"
                 + (f", and {own:.0f}% for the videos it started itself." if own is not None else ".")
                 + " Each job counts once, so retries cannot raise this.")
        extra = (f" {d['left_out']} other steps, such as counting views, are left out because they would make the number look better than it is."
                 if d["left_out"] else "")
        rows = ""
        for r in d["rows"]:
            counts = [f"{r[k]} by {who}" for k, who in (("agent", "the agent"), ("human", "a person")) if r[k]]
            rows += (f'<span>{escape(r["step"].capitalize())}</span><span class="units" aria-hidden="true">'
                     + "<i></i>" * min(r["agent"], 40) + '<i class="h"></i>' * min(r["human"], 40)
                     + f'</span><span>{", ".join(counts)}</span>')
        st.html(f'<h2 class="t">Who did the work</h2><div class="big">{rate:.0f}%</div>'
                f'<p class="s">The agent did {d["agent"]} of the {total} steps that count. A person did {d["human"]}.{extra}</p>'
                f'<div class="key"><span><i></i>Agent</span><span><i class="h"></i>Person</span></div><div class="steps">{rows}</div>')
    with right, st.container(key="glass_whatif"):
        text("What would reach 90%?", "Try it with more videos that the agent writes, makes and publishes by itself.")
        approve = st.toggle("I approve each video myself", key="approve")
        need = data.videos_needed(d["agent"], d["human"], approve)
        n = st.slider("More agent-made videos", 0, max(20, (need or 0) + 5), min(3, need or 3), key="more")
        st.html(f'<div class="big">{data.project(d["agent"], d["human"], n, approve):.0f}%</div>')
        if need == 0:
            text("", "The goal is already reached.")
        elif need is None:
            cap = 100 * data.STEPS_PER_VIDEO / (data.STEPS_PER_VIDEO + 1)
            text("", f"Approving every video keeps this near {cap:.0f}% at most, so it can't reach 90%.")
        else:
            text("", f"{need} more videos would reach 90%.")
        st.caption(f"This assumes {data.STEPS_PER_VIDEO} agent steps for each video, with the first draft accepted. It is an estimate, not logged data.")


def bars(rows: list[tuple[str, float, bool]], top: float, line: bool = False, digits: int = 2) -> str:
    return '<div class="bars">' + "".join(
        f'<span>{escape(str(label))}</span><div class="b{" pick" if on else ""}"><i style="width:{max(0, min(100, 100 * v / top)):.1f}%"></i>'
        f'{"<u></u>" if line else ""}</div><span>{v:.{digits}f}</span>' for label, v, on in rows) + "</div>"


def choice(v: dict, plan: dict) -> None:
    if not plan.get("scores"):
        text("Why this video?", "A person wrote this script, so the agent made no choice here.", f"Topic: {v['topic'].replace('-', ' ')}. Opening style: {v['hook_style']}.")
        return
    try:
        topic = strategy.topic(v["topic"])
    except RuntimeError:  # the topic was removed since then
        topic = {}
    lines = [f"Topic: {topic.get('name') or v['topic']}.", f"Published videos it could compare: {plan.get('based_on_videos', 0)}. "
             "Options it has tried less get a bonus, so it keeps learning."]
    if topic.get("heat"):
        lines.insert(1, f"Why now: {topic['why']} ({topic['heat']})")
    text("Why this video?", *lines)
    if (topic.get("source") or "").startswith("https://"):
        st.link_button("Open the source of the facts", topic["source"])
    for key, label in (("topic", "Topic scores"), ("hook_style", "Opening style scores")):
        options = plan["scores"].get(key, [])
        if len(options) < 2:
            continue
        top = max(max(o["score"] for o in options), 0.01)
        st.html(f'<p class="s" style="margin-top:14px"><b>{label}</b></p>' + bars([(o["option"], o["score"], o["option"] == plan[key]) for o in options], top))
        if options[0]["option"] != plan[key]:
            text("", f"This topic comes with its own opening style, {plan[key]}, so the best score was not used.")


def quality(run: dict | None, critique: dict) -> None:
    checks = [s for s in run["steps"] if s["step"] == "check quality"] if run else []
    names = ("hook", "clarity", "usefulness", "accuracy", "originality")
    if not checks and not critique:
        text("How did it check the script?", "This was a starter script, so the AI critic did not score it. Code still checked its rules before making the video.")
        return
    spare = any(s["detail"].startswith("best of") for s in checks)
    sent = [s for s in checks if s["detail"] != "passed" and not s["detail"].startswith("best of")]
    text("How did it check the script?", f"The agent checked {len(checks)} draft{'s' * (len(checks) != 1)} and sent {len(sent)} back to be fixed."
         + (" No draft passed every check, so it used the best one." if spare else ""))
    fixes = [x for s in sent for x in s["detail"].split("; ")]
    if fixes:
        st.html('<ul class="fix">' + "".join(f"<li>{escape(x)}</li>" for x in fixes) + "</ul>")
    if all(isinstance(critique.get(k), (int, float)) for k in names):
        st.html(bars([(k.capitalize(), critique[k], True) for k in names], 10, line=True, digits=0))
        text("", "Each score is out of 10. To pass, every score must reach the line at 6 and the average must be at least 7.")


def decisions_page() -> None:
    videos = db.query("SELECT * FROM videos ORDER BY id DESC")
    if not videos:
        with st.container(key="glass_empty"):
            text("No videos yet", "When the agent makes a video, its reasons will show up here.")
        return
    v = st.selectbox("Video", videos, format_func=lambda v: f"{v['id']}. {v['title']} ({v['status']})", key="video", width=560)
    run = next((r for r in data.runs() if r["video"] and r["video"]["id"] == v["id"]), None)
    script = data.parse(v["script"])
    left, right = st.columns([3, 2], gap="medium")
    with left:
        with st.container(key="glass_choice"):
            choice(v, data.parse(v["decision"]))
        with st.container(key="glass_quality"):
            quality(run, data.parse(v["critique"]))
        lines = [(x.get("who", "narrator"), x.get("say", "")) for x in script.get("shots") or script.get("scenes") or []]
        with st.container(key="glass_script"):
            st.html('<h2 class="t">The script</h2><div class="script">' + "".join(
                f'<div class="say"><b>{escape(str(who).capitalize())}</b><span>{escape(str(say))}</span></div>' for who, say in lines) + "</div>")
    with right, st.container(key="glass_video"):
        text("The video")
        if v["path"] and v["status"] != "rendering" and Path(v["path"]).is_file():
            st.video(v["path"], width=340)
        else:
            text("", "The video file is not ready, or it is not on this computer.")
        if v["youtube_id"]:
            st.link_button("Open on YouTube", f"https://youtube.com/shorts/{v['youtube_id']}")


def results_page() -> None:
    history = pd.DataFrame(db.query(
        "SELECT m.taken_at, m.video_id, m.views FROM metrics m JOIN videos v ON v.id=m.video_id WHERE v.status='published'"))
    with st.container(key="glass_views"):
        if history.empty:
            text("Total views over time", "No views are recorded yet. Publish a video, then run: .venv\\Scripts\\python -m agent measure")
            return
        text("Total views over time")
        history["taken_at"] = pd.to_datetime(history["taken_at"], utc=True)
        total = (history.pivot_table(index="taken_at", columns="video_id", values="views", aggfunc="last")
                 .sort_index().ffill().fillna(0).sum(axis=1).rename("views").reset_index())
        base = alt.Chart(total).encode(
            x=alt.X("taken_at:T", title=None, axis=alt.Axis(grid=False, labelOverlap=True, tickCount=6)),
            y=alt.Y("views:Q", title="Views", axis=alt.Axis(tickMinStep=1, tickCount=5, format=",d"), scale=alt.Scale(zero=True)),
            tooltip=[alt.Tooltip("taken_at:T", title="Time", format="%d %b, %I:%M %p"), alt.Tooltip("views:Q", title="Views", format=",")])
        chart(base.mark_area(color=AGENT, opacity=.16) + base.mark_line(color=AGENT, strokeWidth=2.5)
              + base.mark_circle(color=AGENT, size=70, opacity=1), 280)
    d = pd.DataFrame(strategy.results()).sort_values("views_per_hour", ascending=False)
    with st.container(key="glass_videos"):
        text("Results by video")
        if len(d) > 1:
            chart(alt.Chart(d).mark_bar(color=AGENT, cornerRadiusEnd=4, height=18).encode(
                x=alt.X("views_per_hour:Q", title="Views per hour", axis=alt.Axis(tickCount=6)), y=alt.Y("title:N", sort=None, title=None),
                tooltip=["title:N", alt.Tooltip("views_per_hour:Q", title="Views per hour", format=".1f")]), 50 + 42 * len(d))
        st.dataframe(d[["title", "topic", "hook_style", "source", "views", "views_per_hour", "likes", "comments"]], hide_index=True, column_config={
            "title": "Title", "topic": "Topic", "hook_style": "Opening style", "source": "Script by", "views": "Views", "likes": "Likes",
            "comments": "Comments", "views_per_hour": st.column_config.NumberColumn("Views per hour", format="%.1f")})


def research_page() -> None:
    who = audience.chosen()
    st.caption(f"Research for: {who['name']}. You can change this on the Audience page.")
    rows = db.query("SELECT stats, playbook FROM insights WHERE audience=? ORDER BY id DESC LIMIT 1", who["id"])
    if rows:
        stats = [s for s in json.loads(rows[0]["stats"]) if s["median_views_with"] and s["median_views_without"]]
        table = pd.DataFrame([{"feature": s["feature"][0].upper() + s["feature"][1:], "With it": s["median_views_with"], "Without it": s["median_views_without"],
                               "videos": s["videos"], "verdict": learn.verdict(s).capitalize()} for s in stats])
        with st.container(key="glass_learned"):
            text("What it learned from other new channels", "The middle number of views for early videos that have each feature, and for those that don't.")
            if not table.empty:
                long = table.melt(["feature", "videos", "verdict"], ["With it", "Without it"], "group", "views")
                order = list(table.assign(r=table["With it"] / table["Without it"]).sort_values("r", ascending=False)["feature"])
                y = alt.Y("feature:N", sort=order, title=None, axis=alt.Axis(ticks=False, domain=False, labelPadding=12))
                x = alt.X("views:Q", scale=alt.Scale(type="log", nice=False, padding=24), title="Median views (each grid step is a multiple, not an amount)",
                          axis=alt.Axis(values=[1000, 2000, 5000, 10000, 20000, 50000, 100000], format=",d"))
                rule = alt.Chart(table).mark_rule(color="#14212b66", strokeWidth=2).encode(
                    y=y, x=alt.X("With it:Q", scale=alt.Scale(type="log")), x2="Without it:Q")
                dots = alt.Chart(long).mark_point(size=150, filled=True, opacity=1).encode(
                    y=y, x=x, color=alt.Color("group:N", title=None, scale=alt.Scale(domain=["With it", "Without it"], range=[AGENT, INK]),
                                              legend=alt.Legend(orient="top", labelFontSize=15, labelColor=INK, symbolOpacity=1)),
                    shape=alt.Shape("group:N", scale=alt.Scale(domain=["With it", "Without it"], range=["circle", "diamond"]), title=None),
                    tooltip=[alt.Tooltip("feature:N", title="Feature"), alt.Tooltip("group:N", title="Videos"), alt.Tooltip("views:Q", title="Median views", format=","),
                             alt.Tooltip("videos:Q", title="Videos with it"), alt.Tooltip("verdict:N", title="Verdict")])
                chart(rule + dots, 70 + 40 * len(table))
            used = json.loads(rows[0]["playbook"])
            rules = [("Do", x) for x in used.get("patterns", []) if not x.startswith("Seen in")] + [("Avoid", x) for x in used.get("avoid", [])]
            if rules:
                st.html('<p class="s"><b>Rules strong enough to use</b></p>' + "".join(
                    f'<div class="say"><b>{a}</b><span>{escape(b)}</span></div>' for a, b in rules))
            with st.expander("Show the numbers"):
                st.dataframe(table, hide_index=True, column_config={"feature": "Feature", "videos": "Videos with it", "verdict": "Verdict"})
    topics = db.query("SELECT name, heat, why, source, found_at FROM topics WHERE audience=? ORDER BY found_at DESC", who["id"])
    if topics:
        with st.container(key="glass_topics"):
            text("Trending topics it found")
            st.dataframe(pd.DataFrame(topics).assign(found_at=lambda d: local(d["found_at"])), hide_index=True, column_config={"name": "Topic", "heat": "Signal", "why": "Why it was picked",
                         "source": st.column_config.LinkColumn("Source"), "found_at": st.column_config.DatetimeColumn("Found", format="D MMM, h:mm a")})
    accounts = db.query("SELECT title, url, first_upload_at, subscribers, first3_median, like_rate, reason FROM accounts "
                        "WHERE qualified=1 AND audience=? ORDER BY first3_median DESC", who["id"])
    with st.container(key="glass_accounts"):
        text(f"The {len(accounts)} channels it learned from" if accounts else "No channels researched yet")
        if accounts:
            frame = pd.DataFrame(accounts)
            frame["like_rate"] *= 100
            frame["first_upload_at"] = local(frame["first_upload_at"])
            st.dataframe(frame, hide_index=True, column_config={
                "title": "Channel", "url": st.column_config.LinkColumn("Link", display_text="Open"), "subscribers": st.column_config.NumberColumn("Subscribers", format="localized"),
                "first_upload_at": st.column_config.DatetimeColumn("First upload", format="D MMM YYYY"),
                "first3_median": st.column_config.NumberColumn("Median of first 3 videos", format="localized"),
                "like_rate": st.column_config.NumberColumn("Like rate", format="%.1f%%"), "reason": "Why it is relevant"})


def log_page() -> None:
    with st.container(key="glass_log"):
        text("Every step, newest first")
        rows = pd.DataFrame(db.query("SELECT at, video_id, step, actor, seconds, detail FROM steps ORDER BY id DESC LIMIT 200"))
        if rows.empty:
            text("", "Nothing is logged yet.")
            return
        rows["at"] = local(rows["at"])
        st.dataframe(rows, hide_index=True, height=560, column_config={
            "at": st.column_config.DatetimeColumn("Time", format="D MMM, h:mm a"), "video_id": "Video", "step": "Step", "actor": "Done by",
            "seconds": st.column_config.NumberColumn("Seconds", format="%.0f"), "detail": "Detail"})


st.session_state["whole_page"] = True
header()
goals(report.totals())
if "nav" not in st.session_state:
    st.session_state["nav"] = "Studio" if control.ready() else "Setup"
page = st.segmented_control("Page", PAGES, required=True, key="nav", label_visibility="collapsed")
control.messages()
{"Studio": control.studio, "Setup": control.setup, "Audience": control.audience_page, "Replay": replay_page, "Automation": automation_page, "Decisions": decisions_page, "Results": results_page,
 "Research": research_page, "Log": log_page}[page]()
