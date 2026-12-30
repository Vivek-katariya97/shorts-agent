"""The LangGraph agent: measure, choose, write, check (revise up to 3 times), render, publish."""
import json
import shutil
import time
from pathlib import Path
from typing import TypedDict

from langgraph.graph import END, START, StateGraph

from . import config, create, db, publish, render, skit, strategy

MAX_DRAFTS = 4


class State(TypedDict, total=False):
    plan: dict
    script: dict
    critique: dict
    problems: list[str]
    drafts: int
    source: str
    video_id: int
    duration: float
    outcome: str


def timed(name):
    def wrap(fn):
        def node(state: State) -> dict:
            started = time.time()
            print(f"- {name}")
            out = fn(state)
            detail = out.pop("detail", "")
            db.step(name, "agent", out.get("video_id") or state.get("video_id"), time.time() - started, detail)
            return out
        return node
    return wrap


def measure_node(state: State) -> dict:
    print("- measure views")
    try:
        print(f"  {publish.measure()} videos measured")
    except Exception as e:  # stale numbers must not stop the next video
        print(f"  could not measure: {e}")
    return {}


@timed("choose topic and hook")
def choose_node(state: State) -> dict:
    plan = strategy.choose()
    print(f"  {plan['topic']} / {plan['hook_style']}")
    return {"plan": plan, "drafts": 0, "problems": [], "source": "agent", "detail": f"{plan['topic']}/{plan['hook_style']}"}


@timed("write script")
def write_node(state: State) -> dict:
    writer = skit if config.FORMAT == "skit" else create
    return {"script": writer.write(state["plan"], state.get("problems"), state.get("script")),
            "drafts": state["drafts"] + 1}


@timed("check quality")
def check_node(state: State) -> dict:
    rules = skit.problems if "shots" in state["script"] else create.rule_problems
    problems = rules(state["script"], state["plan"]["topic"])
    critique = {}
    if not problems:
        critique = create.critique(state["script"], state["plan"])
        if not critique["passed"]:
            problems = critique["problems"] or ["Make the hook and the takeaway stronger."]
    for p in problems:
        print(f"  fix: {p}")
    return {"problems": problems, "critique": critique, "detail": "; ".join(problems) or "passed"}


def after_check(state: State) -> str:
    if not state["problems"]:
        return "render"
    return "write" if state["drafts"] < MAX_DRAFTS else "reject"


def save(state: State, status: str) -> int:
    return db.insert("videos", created_at=db.now(), source=state["source"], topic=state["plan"]["topic"],
                     hook_style=state["plan"]["hook_style"], title=state["script"]["title"], script=state["script"],
                     critique=state.get("critique") or {}, decision=state["plan"], status=status)


@timed("reject drafts")
def reject_node(state: State) -> dict:
    vid = save(state, "rejected")
    return {"video_id": vid, "outcome": f"rejected after {state['drafts']} drafts", "detail": "; ".join(state["problems"])}


@timed("make video")
def render_node(state: State) -> dict:
    vid = save(state, "rendering")
    path = config.VIDEOS / f"{vid:03d}.mp4"
    try:
        if "shots" in state["script"]:
            print("  rendering in 3D, this can take several minutes")
            length = skit.make(state["script"], path)
        else:
            length = render.render(state["script"], path, vid)
        problems = render.verify(path, length)
    except Exception:
        db.update("videos", vid, status="failed")
        raise
    db.update("videos", vid, path=str(path), duration=round(length, 1), status="failed" if problems else "ready")
    if problems:
        raise RuntimeError(f"Video {vid} failed its checks: {problems}")
    print(f"  {path} ({length:.0f}s)")
    return {"video_id": vid, "duration": length, "outcome": "ready", "detail": f"{length:.0f}s"}


def publish_node(state: State) -> dict:
    vid = state["video_id"]
    if not config.AUTO_PUBLISH:
        print(f'  waiting for you. Watch it, then run: .venv\\Scripts\\python -m agent publish {vid}')
        return {"outcome": "waiting for approval"}
    return {"outcome": publish.publish(vid)}


def build():
    g = StateGraph(State)
    for name, fn in (("measure", measure_node), ("choose", choose_node), ("write", write_node), ("check", check_node),
                     ("reject", reject_node), ("render", render_node), ("publish", publish_node)):
        g.add_node(name, fn)
    g.add_edge(START, "measure")
    g.add_edge("measure", "choose")
    g.add_edge("choose", "write")
    g.add_edge("write", "check")
    g.add_conditional_edges("check", after_check, ["write", "render", "reject"])
    g.add_edge("reject", END)
    g.add_edge("render", "publish")
    g.add_edge("publish", END)
    return g.compile()


def run() -> dict:
    return build().invoke({}, {"recursion_limit": 40})


def revoice(video_id: int, recording: Path) -> None:
    """Make a video again with a person's own voice."""
    rows = db.query("SELECT * FROM videos WHERE id=?", video_id)
    if not rows or rows[0]["status"] != "ready":
        raise RuntimeError(f"Video {video_id} is not waiting to be published.")
    if "shots" in json.loads(rows[0]["script"]):
        raise RuntimeError("3D skits have several characters, so they cannot use one recording.")
    path = Path(rows[0]["path"])
    new = path.with_name(path.stem + "-new.mp4")
    length = render.render(json.loads(rows[0]["script"]), new, video_id, recording)
    problems = render.verify(new, length)
    if problems:
        raise RuntimeError(f"The new version failed its checks, so the old one was kept: {problems}")
    new.replace(path)
    db.update("videos", video_id, duration=round(length, 1))
    db.step("record voice", "human", video_id)
    print(f"  {path} ({length:.0f}s)")


def make_seed(path: Path) -> int:
    """Render a script that a person supplied. It is logged as human work, so the automation rate stays honest."""
    raw = json.loads(path.read_text(encoding="utf-8"))
    plan = {"topic": raw.pop("topic"), "hook_style": raw.pop("hook_style"), "reason": f"starter script {path.name}"}
    problems = create.rule_problems(raw, plan["topic"])
    if problems:
        raise RuntimeError(f"{path.name}: {problems}")
    out = render_node({"plan": plan, "script": raw, "source": "starter"})
    db.step("write script", "human", out["video_id"], detail=path.name)
    return out["video_id"]


def make_skit(path: Path) -> int:
    """Render a 3D skit from a file. The writing is logged as human work."""
    raw = json.loads(path.read_text(encoding="utf-8"))
    topic, hook = raw.pop("topic"), raw.pop("hook_style")
    problems = skit.problems(raw, topic)
    if problems:
        raise RuntimeError(f"{path.name}: {problems}")
    started = time.time()
    vid = db.insert("videos", created_at=db.now(), source="starter", topic=topic, hook_style=hook, title=raw["title"],
                    script=raw, critique={}, decision={"reason": f"3D skit {path.name}"}, status="rendering")
    out = config.VIDEOS / f"{vid:03d}.mp4"
    finished = path.with_suffix(".mp4")
    try:
        if finished.exists():  # already rendered from this same file on another machine
            out.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(finished, out)
            length = render.seconds(out)
        else:
            length = skit.make(raw, out)
        problems = render.verify(out, length)
    except Exception:
        db.update("videos", vid, status="failed")
        raise
    db.update("videos", vid, path=str(out), duration=round(length, 1), status="failed" if problems else "ready")
    if problems:
        raise RuntimeError(f"Video {vid} failed its checks: {problems}")
    db.step("write script", "human", vid, detail=path.name)
    db.step("make video", "agent", vid, time.time() - started, f"{length:.0f}s")
    print(f"  {out} ({length:.0f}s)")
    return vid
