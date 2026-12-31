"""Write the submission documents from the database."""
import csv
import json

from . import audience, config, db, learn, predict, strategy


def cell(x) -> str:
    return str(x if x is not None else "").replace("|", "/").replace("\n", " ")


def table(head: list[str], rows: list[list]) -> str:
    return "\n".join(["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
                     + ["| " + " | ".join(cell(c) for c in r) + " |" for r in rows])


def totals() -> dict:
    rows = strategy.results()
    calls = db.query("SELECT COUNT(*) n, COALESCE(SUM(tokens_in),0) i, COALESCE(SUM(tokens_out),0) o, "
                     "COALESCE(SUM(1-ok),0) failed FROM llm_calls")[0]
    return {"published": len(rows), "views": sum(r["views"] for r in rows),
            "best": max((r["views"] for r in rows), default=0), "automation": db.automation_rate(),
            "accounts": audience.researched(audience.current()["id"]), "llm": calls}


def research_md() -> str:
    who = audience.current()
    accounts = db.query("SELECT * FROM accounts WHERE qualified=1 AND audience=? ORDER BY first3_median DESC", who["id"])
    out = ["# Research: recently launched channels", "", f"**Target audience:** {who['name']}", "",
           f"{len(accounts)} accounts qualified. All numbers come from the YouTube Data API on the date shown.", "",
           "**Pass rule:** first three public videos have a median of at least 1,000 views and at least 200 each, the "
           "first upload is at most 365 days old, and the channel is relevant to " + who["viewers"] + ".", "",
           "**Limits:** deleted or private early videos are invisible to the API, so \"first three\" means the three "
           "oldest public videos. The API does not say whether views were paid, so channels with doubtful numbers are "
           "listed further down and not counted.", ""]
    out.append(table(["Channel", "First upload", "Subscribers", "First 3 videos (views)", "Median", "Like rate", "Why relevant", "Note"], [[
        f"[{cell(a['title'])}]({a['url']})", a["first_upload_at"][:10], f"{a['subscribers']:,}",
        ", ".join(f"[{v['views']:,}]({v['url']})" for v in json.loads(a["first3"])), f"{a['first3_median']:,}",
        f"{a['like_rate']:.1%}", a["reason"], a["note"]] for a in accounts]))
    if accounts:
        out += ["", f"Researched: {max(a['researched_at'] for a in accounts)[:10]}"]
    doubtful = db.query("SELECT * FROM accounts WHERE qualified=0 AND note LIKE 'doubtful: %' AND audience=? ORDER BY first3_median DESC", who["id"])
    if doubtful:
        out += ["", "## Checked but not counted", "",
                "These channels pass the view numbers, but their reach may not show how a new channel grows. They are "
                "left out of the count and the playbook.", "",
                table(["Channel", "First upload", "Subscribers", "Median", "Like rate", "Reason"], [[
                    f"[{cell(a['title'])}]({a['url']})", a["first_upload_at"][:10], f"{a['subscribers']:,}",
                    f"{a['first3_median']:,}", f"{a['like_rate']:.1%}", a["note"].removeprefix("doubtful: ")] for a in doubtful])]
    rows = db.query("SELECT * FROM insights WHERE audience=? ORDER BY id DESC LIMIT 1", who["id"])
    if rows:
        p = json.loads(rows[0]["playbook"])
        out += ["", "## What the first three videos had in common", "",
                table(["Feature", "Videos", "Channels", "Median views with", "Median views without", "Verdict"],
                      [[s["feature"], s["videos"], s.get("channels"), s["median_views_with"], s["median_views_without"],
                        learn.verdict(s)]
                       for s in json.loads(rows[0]["stats"])]),
                "", "**Weak evidence:** fewer than 5 channels used it, or the result changes direction when one channel is left out. "
                f"**Too small to use:** one median is less than {learn.CLEAR_RATIO} times the other. Code writes the rules from this "
                "table, so a rule cannot point the wrong way. These are correlations in a small sample, not proof of cause.", "", "## Playbook the agent uses", ""]
        for k in ("patterns", "title_rules", "avoid"):
            if not p[k]:
                continue
            out += [f"**{k.replace('_', ' ').capitalize()}**", *[f"- {x}" for x in p[k]], ""]
    return "\n".join(out)


def trends_table() -> str:
    rows = db.query("SELECT t.*, (SELECT title FROM videos WHERE topic=t.key AND status='published') AS video FROM topics t ORDER BY found_at DESC")
    return table(["Topic", "Found", "Signal when found", "Why it was picked", "Video"], [
        [f"[{cell(t['name'])}]({t['source']})", t["found_at"][:10], t["heat"], t["why"], t["video"] or "not published"] for t in rows]) if rows else "None yet."


def percent(x: float | None) -> str:
    return "-" if x is None else f"{x:.0f}%"


def automation_md() -> list[str]:
    rows = db.query("SELECT * FROM videos WHERE youtube_id IS NOT NULL ORDER BY published_at")
    if not rows:
        return []
    names = list(db.jobs(rows[0]))
    return ["", "## Automation per published video", "",
            "Each video has 5 jobs, and each job counts once. Retries cannot raise this figure.", "",
            f"**All published videos: {percent(db.automation_per_video())}. Videos the agent started itself: "
            f"{percent(db.automation_per_video(True))}.**", "",
            table(["Video", *[n.capitalize() for n in names]], [[v["title"], *db.jobs(v).values()] for v in rows])]


def reviewer_md() -> list[str]:
    out, trial = ["", "## The agent's own reviewer", ""], json.loads(db.get_setting("reviewer trial") or "{}")
    if trial:
        right = sum(r["right"] for r in trial["rows"])
        out += [f"Trial on {trial['at'][:10]}: {right} of {len(trial['rows'])} judged correctly. The broken copies were made on purpose.", "",
                table(["Shown to the reviewer", "Should", "Correct", "What it said"],
                      [[r["case"], r["expected"], "yes" if r["right"] else "NO", "; ".join(r["found"]) or "passed"] for r in trial["rows"]]), ""]
    rows = db.query("SELECT r.*, v.title FROM reviews r JOIN videos v ON v.id=r.video_id ORDER BY r.id")
    out.append(table(["Video", "Result", "Problems"], [[r["title"], "passed" if r["passed"] else "stopped",
               "; ".join(json.loads(r["problems"]))] for r in rows]) if rows else "No video reviewed yet.")
    return out


def predictions_md() -> list[str]:
    rows = db.query("SELECT p.*, v.title FROM predictions p JOIN videos v ON v.id=p.video_id WHERE v.youtube_id IS NOT NULL ORDER BY p.at")
    out = ["", "## Predictions made before publishing", "",
           f"The agent predicts the views after {predict.HOURS} hours, and stores the prediction before the upload. "
           "The simple guess is the median of its earlier videos.", ""]
    if not rows:
        return out + ["None yet."]
    judged = [r for r in rows if r["actual"] is not None]
    if judged:
        inside = sum(r["low"] <= r["actual"] <= r["high"] for r in judged)
        out += [f"Inside the predicted range: {inside} of {len(judged)}.", ""]
        fair = [r for r in judged if r["baseline"] is not None]
        if fair:
            better = sum(abs(predict.miss(r["actual"], r["mid"])) < abs(predict.miss(r["actual"], r["baseline"])) for r in fair)
            out += [f"Closer than the simple guess: {better} of {len(fair)}.", ""]
    return out + [table(["Video", "Predicted", "Range", "Simple guess", "Real", "Why", "Biggest doubt"], [[
        r["title"], f"{r['mid']:,}", f"{r['low']:,} to {r['high']:,}", "-" if r["baseline"] is None else f"{r['baseline']:,}",
        "too early" if r["actual"] is None else f"{r['actual']:,}", r["why"], r["doubt"]] for r in rows])]


def results_md() -> str:
    t, rows = totals(), sorted(strategy.results(), key=lambda r: r["published_at"])
    auto = f"{t['automation']:.0f}%" if t["automation"] is not None else "no steps yet"
    out = ["# Results and experiments", "", table(["Target", "Goal", "Actual"], [
        ["Accounts researched", 20, t["accounts"]], ["Videos published", 3, t["published"]],
        ["Best single video", "10,000", f"{t['best']:,}"], ["Total views", "25,000", f"{t['views']:,}"],
        ["Automation, all logged steps", "90%", auto],
        ["Automation, per published video", "90%", percent(db.automation_per_video())],
        ["Automation, videos the agent started", "90%", percent(db.automation_per_video(True))]]), "",
        "Automation of all logged steps is agent steps divided by all logged steps, without view checks, reviews and predictions. Starter scripts, approvals, and each click "
        "that starts videos or the schedule count as human steps. Account setup is done outside the agent and is not counted.", "", "## Videos", "",
        table(["Video", "Topic", "Hook", "Script by", "Views", "Views/hour", "Likes", "Comments"], [[
            f"[{cell(r['title'])}](https://youtube.com/shorts/{r['youtube_id']})", r["topic"], r["hook_style"], r["source"],
            f"{r['views']:,}", f"{r['views_per_hour']:.1f}", r["likes"], r["comments"]] for r in rows]),
        *automation_md(), *reviewer_md(), *predictions_md(), "", "## Trending topics the agent found", "", trends_table(), "", "## Results by choice", ""]
    for key in ("topic", "hook_style"):
        groups: dict[str, list] = {}
        for r in rows:
            groups.setdefault(r[key], []).append(r["views_per_hour"])
        out += [table([key.replace("_", " ").capitalize(), "Videos", "Mean views/hour"],
                      [[k, len(v), f"{sum(v) / len(v):.1f}"] for k, v in sorted(groups.items())]), ""]
    rejected = db.query("SELECT title, topic FROM videos WHERE status='rejected'")
    fixes = db.query("SELECT detail, COUNT(*) n FROM steps WHERE step='check quality' AND detail!='passed' "
                     "GROUP BY detail ORDER BY n DESC LIMIT 10")
    out += ["## Failures the agent caught", "", f"Videos dropped before rendering: {len(rejected)}.", ""]
    out += [f"- {cell(f['detail'])}" for f in fixes] or ["None recorded."]
    out += ["", "## Learnings", "", "Add your own conclusions here before you submit."]
    return "\n".join(out)


def cost_md() -> str:
    t = totals()["llm"]
    models = db.query("SELECT model, COUNT(*) n, SUM(tokens_in) i, SUM(tokens_out) o FROM llm_calls WHERE ok=1 GROUP BY model")
    return "\n".join(["# Total cost", "", table(["Item", "What was used", "Cost"], [
        ["AI model", f"Gemini free tier: {t['n'] - t['failed']} calls, {t['i']:,} tokens in, {t['o']:,} out", "₹0"],
        ["Voice", "Kokoro (open source) on my PC, or Gemini speech free tier", "₹0"], ["Video, music and effects", "Skia, NumPy and FFmpeg on my PC", "₹0"],
        ["Research, upload, analytics", "YouTube Data API within the free daily quota", "₹0"],
        ["Hosting", "My PC and GitHub", "₹0"], ["Ads or bought views", "None", "₹0"], ["**Total**", "", "**₹0**"]]), "",
        "This holds as long as the Gemini key's project has no billing account. Electricity and internet are not counted.", "",
        table(["Model", "Calls", "Tokens in", "Tokens out"], [[m["model"], m["n"], m["i"], m["o"]] for m in models])])


def run() -> None:
    config.REPORTS.mkdir(parents=True, exist_ok=True)
    locked = []
    for name, text in (("research.md", research_md()), ("results.md", results_md()), ("cost.md", cost_md())):
        try:
            (config.REPORTS / name).write_text(text + "\n", encoding="utf-8")
            print(f"  {config.REPORTS / name}")
        except PermissionError:
            locked.append(name)
    rows = db.query("SELECT v.title, v.youtube_id, m.taken_at, m.views, m.likes, m.comments FROM metrics m "
                    "JOIN videos v ON v.id=m.video_id ORDER BY m.id")
    try:
        with open(config.REPORTS / "metrics.csv", "w", newline="", encoding="utf-8-sig") as f:
            w = csv.writer(f)
            w.writerow(["title", "youtube_id", "taken_at", "views", "likes", "comments"])
            w.writerows(r.values() for r in rows)
        print(f"  {config.REPORTS / 'metrics.csv'}")
    except PermissionError:
        locked.append("metrics.csv")
    if locked:
        raise RuntimeError(f"Not updated, because another program such as Excel has it open: {', '.join(locked)}. "
                           "Close the file and run report again.")
