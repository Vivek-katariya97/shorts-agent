"""streamlit run dashboard.py"""
import json

import pandas as pd
import streamlit as st

from agent import db, report, strategy

st.set_page_config(page_title="Shorts agent", layout="wide")
st.title("Shorts agent")
t = report.totals()
cols = st.columns(5)
cols[0].metric("Total views (goal 25,000)", f"{t['views']:,}")
cols[1].metric("Best video (goal 10,000)", f"{t['best']:,}")
cols[2].metric("Published (goal 3)", t["published"])
cols[3].metric("Accounts researched (goal 20)", t["accounts"])
cols[4].metric("Automated steps (goal 90%)", "-" if t["automation"] is None else f"{t['automation']:.0f}%")

history = pd.DataFrame(db.query(
    "SELECT m.taken_at, m.video_id, m.views FROM metrics m JOIN videos v ON v.id=m.video_id WHERE v.status='published'"))
st.subheader("Total views over time")
if history.empty:
    st.info("No views recorded yet. Publish a video, then run: .venv\\Scripts\\python -m agent measure")
else:
    history["taken_at"] = pd.to_datetime(history["taken_at"])
    total = (history.pivot_table(index="taken_at", columns="video_id", values="views", aggfunc="last")
             .sort_index().ffill().fillna(0).sum(axis=1).rename("Views"))
    st.line_chart(total, color="#2a78d6", y_label="Views", x_label="")

rows = strategy.results()
if rows:
    st.subheader("Views per hour by video")
    d = pd.DataFrame(rows).sort_values("views_per_hour", ascending=False)
    st.bar_chart(d, x="title", y="views_per_hour", horizontal=True, sort=False, color="#2a78d6", x_label="", y_label="")
    st.dataframe(d[["title", "topic", "hook_style", "source", "views", "views_per_hour", "likes", "comments"]], hide_index=True)

st.subheader("Why the agent chose each video")
for v in db.query("SELECT * FROM videos ORDER BY id DESC LIMIT 20"):
    with st.expander(f"{v['id']}. {v['title']} ({v['status']})"):
        st.write(f"Topic: {v['topic']}. Hook: {v['hook_style']}. Script by: {v['source']}.")
        st.json({"decision": json.loads(v["decision"]), "critic": json.loads(v["critique"])}, expanded=False)

accounts = db.query("SELECT title, url, first_upload_at, subscribers, first3_median, like_rate, reason, note FROM accounts "
                    "WHERE qualified=1 ORDER BY first3_median DESC")
if accounts:
    st.subheader("Researched accounts")
    st.dataframe(pd.DataFrame(accounts), hide_index=True, column_config={"url": st.column_config.LinkColumn()})
st.subheader("Agent log")
st.dataframe(pd.DataFrame(db.query("SELECT at, video_id, step, actor, seconds, detail FROM steps ORDER BY id DESC LIMIT 200")), hide_index=True)
