import argparse
import contextlib
import sys

from . import audience, config, db, locks


def auth() -> None:
    from . import youtube
    token = config.SECRETS / "token.json"
    token.unlink(missing_ok=True)
    c = youtube.my_channel(youtube.owner())
    print(f"\nSigned in to: {c['snippet']['title']}  (https://www.youtube.com/channel/{c['id']})")
    if input("Upload videos to this channel? Type yes: ").strip().lower() != "yes":
        token.unlink(missing_ok=True)
        sys.exit("Not saved. Run auth again and pick the other channel.")
    db.set_setting("channel_id", c["id"])
    print("Saved.")


def signin() -> None:
    """The same for the app, which then shows the channel and asks. Uploads stay blocked until the person says yes."""
    import json

    from . import youtube
    token, old = config.SECRETS / "token.json", config.SECRETS / "token.old.json"
    if token.exists():
        token.replace(old)
    try:
        c = youtube.my_channel(youtube.owner())
    except BaseException:
        token.unlink(missing_ok=True)
        if old.exists():
            old.replace(token)
        raise
    old.unlink(missing_ok=True)
    db.set_setting("channel to confirm", json.dumps({"id": c["id"], "title": c["snippet"]["title"]}))
    print(f"Signed in to {c['snippet']['title']}")


def check() -> None:
    from . import llm, youtube
    ok = True

    def test(name, fn):
        nonlocal ok
        try:
            print(f"  OK    {name}: {fn()}")
        except Exception as e:
            ok = False
            print(f"  FAIL  {name}: {str(e)[:300]}")

    def voice_test():
        from . import voice
        voice.kokoro([{"say": "Ready."}])
        return "works"

    def gemini_voice():
        from . import voice
        return f"{config.GEMINI_VOICE}, {len(voice.gemini([{'say': 'Every test passed, and then it broke!'}])) / voice.RATE:.1f}s of audio"

    print(f"Python {sys.version.split()[0]}")
    test("Voice", voice_test)
    test("Gemini", lambda: llm.ask_json("check", 'Reply with {"ok": true}', {
        "type": "object", "required": ["ok"], "properties": {"ok": {"type": "boolean"}}}, 0)["ok"])
    if config.VOICE_ENGINE == "gemini":
        test("Gemini voice", gemini_voice)
    test("YouTube key", lambda: youtube.reader().videoCategories().list(part="snippet", regionCode="US").execute()["kind"])
    print(f"  {'OK   ' if db.get_setting('channel_id') else 'TODO '} YouTube sign-in: "
          + (db.get_setting("channel_id") or 'run ".venv\\Scripts\\python -m agent auth"'))
    sys.exit(0 if ok else 1)


def main() -> None:
    p = argparse.ArgumentParser(prog="python -m agent")
    s = p.add_subparsers(dest="cmd", required=True)
    for name, text in (("check", "test your keys and the voice"), ("auth", "sign in to your YouTube channel"),
                       ("research", "find channels and learn from them"), ("starters", "render the starter videos"),
                       ("skits", "render the 3D skits"),
                       ("run", "make one video from start to finish"), ("signin", "sign in to YouTube for the app"),
                       ("trends", "show the trending topics that are ready, and look for new ones"),
                       ("playbook", "rebuild the playbook from saved research, without new searches"),
                       ("measure", "record current views"), ("report", "write the submission documents"),
                       ("list", "show all videos")):
        s.add_parser(name, help=text)
    s.add_parser("publish", help="approve and upload one video").add_argument("id", type=int)
    own = s.add_parser("voiceover", help="use your own voice recording for one video")
    own.add_argument("id", type=int)
    own.add_argument("file")
    s.add_parser("script", help="print the lines of one video, to read aloud").add_argument("id", type=int)
    s.add_parser("review", help="let the agent watch one finished video").add_argument("id", type=int)
    s.add_parser("trial", help="test the reviewer with videos broken on purpose").add_argument("id", type=int, nargs="?")
    new = s.add_parser("title", help="change a title before publishing")
    new.add_argument("id", type=int)
    new.add_argument("text")
    s.add_parser("batch", help="make several videos that wait for your approval").add_argument("count", type=int)
    auto = s.add_parser("autopilot", help="publish on schedule by itself")
    auto.add_argument("--approved", action="store_true", help="only videos that you approved")
    a = p.parse_args()
    kind = locks.KIND.get(a.cmd)
    if kind:
        locks.refuse_older()
    # publish and autopilot take their own lock
    with contextlib.nullcontext() if kind is None or a.cmd in ("publish", "autopilot") else locks.hold(kind, WORDS.get(a.cmd, a.cmd)):
        # The schedule runs for days, so it looks up the audience again for each video.
        with contextlib.nullcontext() if a.cmd == "autopilot" else audience.keep():
            dispatch(a)


WORDS = {"run": "making a video", "batch": "making videos", "research": "researching channels", "trial": "testing the reviewer",
         "review": "watching a finished video", "auth": "signing in to YouTube", "signin": "signing in to YouTube"}


def dispatch(a: argparse.Namespace) -> None:
    if a.cmd == "check":
        check()
    elif a.cmd == "auth":
        auth()
    elif a.cmd == "signin":
        signin()
    elif a.cmd == "research":
        from . import learn, llm, research, youtube
        again = "Everything found so far is saved. Run the same command again to continue."
        try:
            n = research.run()
        except youtube.DailyLimit as e:
            sys.exit(f"Stopped: {e} It resets at midnight Pacific time, 1:30 PM in India in winter. {again}")
        except youtube.Unavailable as e:
            sys.exit(f"Stopped: {e} {again}")
        except llm.LLMError as e:
            sys.exit(f"Stopped: {e}\n{again}")
        except KeyboardInterrupt:
            sys.exit(f"\nStopped. {again}")
        print(f"{n} accounts qualified (target {config.TARGET_ACCOUNTS})")
        if n < config.TARGET_ACCOUNTS:
            print("  Still below the target. Run this again after 1:30 PM India time, when the free searches reset.")
        if not n:
            sys.exit("No playbook was written, because no account qualified.")
        print("  Writing the playbook", flush=True)
        learn.run()
    elif a.cmd in ("starters", "skits"):
        from . import graph
        done = {v["title"] for v in db.query("SELECT title FROM videos WHERE status IN ('ready','published','uploaded')")}
        import json
        for f in sorted((config.ROOT / {"starters": "seeds"}.get(a.cmd, a.cmd)).glob("*.json")):
            renamed = db.query("SELECT id FROM videos WHERE status IN ('ready','published','uploaded') AND decision LIKE ?", f"%{f.name}%")
            if json.loads(f.read_text(encoding="utf-8"))["title"] not in done and not renamed:
                (graph.make_seed if a.cmd == "starters" else graph.make_skit)(f)
    elif a.cmd == "run":
        from . import graph
        db.step("start videos", "human", detail="1 video")
        print(graph.run().get("outcome"))
    elif a.cmd == "batch":
        from . import batch
        batch.run(a.count)
    elif a.cmd == "autopilot":
        from . import schedule
        schedule.run("approved" if a.approved else "full")
    elif a.cmd == "publish":
        from . import publish
        publish.publish(a.id, "human")
    elif a.cmd == "voiceover":
        from pathlib import Path
        from . import graph
        graph.revoice(a.id, Path(a.file))
    elif a.cmd == "script":
        import json
        for v in db.query("SELECT script FROM videos WHERE id=?", a.id):
            script = json.loads(v["script"])
            print("\n".join(x["say"] for x in script.get("scenes") or script["shots"]))
    elif a.cmd == "trends":
        from . import trends
        if not trends.waiting():
            trends.find()
        for t in trends.waiting():
            print(f"\n{t['name']}: {t['title']}\n  {t['heat']}\n  {t['source']}")
    elif a.cmd == "review":
        from . import review
        sys.exit(0 if review.video(a.id)["passed"] else "The review did not pass.")
    elif a.cmd == "trial":
        from . import review
        rows = db.query("SELECT id FROM videos WHERE status IN ('ready','published') AND path IS NOT NULL ORDER BY id DESC LIMIT 1")
        if not a.id and not rows:
            sys.exit("Make a video first.")
        if not review.trial(a.id or rows[0]["id"]):
            sys.exit("The reviewer made a mistake, so automatic publishing stays blocked.")
        print("The reviewer judged all 5 correctly.")
    elif a.cmd == "title":
        from . import publish
        publish.retitle(a.id, a.text)
    elif a.cmd == "playbook":
        from . import learn
        playbook = learn.run(log=False)
        for k in ("patterns", "title_rules", "avoid"):
            print("\n".join(f"  {k}: {x}" for x in playbook[k]) or f"  {k}: none")
    elif a.cmd == "measure":
        from . import publish
        print(f"{publish.measure()} videos measured")
    elif a.cmd == "report":
        from . import report
        report.run()
    elif a.cmd == "list":
        for v in db.query("SELECT * FROM videos"):
            print(f"{v['id']:>3}  {v['status']:<10} {v['title']}  {'https://youtu.be/' + v['youtube_id'] if v['youtube_id'] else v['path'] or ''}")


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")  # Windows consoles
    try:
        main()
    except KeyboardInterrupt:
        sys.exit("\nStopped.")
    except RuntimeError as e:
        sys.exit(f"Error: {e}")
    except Exception as e:
        if type(e).__name__ != "HttpError":
            raise
        from .youtube import reason  # the full error would show the API key
        sys.exit(f"Error: YouTube refused the request: {reason(e)}")
