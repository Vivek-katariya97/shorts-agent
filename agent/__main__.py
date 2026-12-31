import argparse
import sys
import time
from datetime import datetime

from . import config, db


def autopilot() -> None:
    """Make and publish at each time in PUBLISH_TIMES, and measure every hour. Keep the window open."""
    from . import graph, publish, review
    if not config.AUTO_PUBLISH:
        sys.exit("Set AUTO_PUBLISH=true in .env first. Autopilot publishes without asking you.")
    if not db.get_setting("channel_id"):
        sys.exit('Run ".venv\\Scripts\\python -m agent auth" first.')
    if not review.trusted():
        sys.exit('The reviewer must pass its trial first. Run ".venv\\Scripts\\python -m agent trial".')
    print(f"Autopilot is on. Publishing at {', '.join(config.PUBLISH_TIMES)}. Press Ctrl+C to stop.")
    last_measure = 0.0
    while True:
        now = datetime.now()
        for slot in config.PUBLISH_TIMES:
            due = datetime.strptime(slot, "%H:%M").replace(year=now.year, month=now.month, day=now.day)
            key = f"slot {due:%Y-%m-%d %H:%M}"
            if 0 <= (now - due).total_seconds() < 3600 and not db.get_setting(key):
                db.set_setting(key, "done")  # marked first, so a crash cannot publish twice
                if publish.published_today() < config.MAX_PER_DAY:
                    try:
                        # Only videos that the agent made and passed. Starter videos always wait for a person.
                        ready = db.query("SELECT id FROM videos v WHERE status='ready' AND source='agent' AND 1=(SELECT passed "
                                         "FROM reviews WHERE video_id=v.id ORDER BY id DESC LIMIT 1) ORDER BY id LIMIT 1")
                        print(publish.publish(ready[0]["id"]) if ready else graph.run().get("outcome"))
                    except Exception as e:
                        print(f"  this slot failed: {e}")
                        db.step("autopilot slot failed", detail=str(e)[:300])
        if time.time() - last_measure > 3600:
            last_measure = time.time()
            try:
                print(f"{now:%H:%M} measured {publish.measure()} videos")
            except Exception as e:
                print(f"  could not measure: {e}")
        time.sleep(30)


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
                       ("run", "make one video from start to finish"), ("autopilot", "publish on schedule by itself"),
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
    a = p.parse_args()
    if a.cmd == "check":
        check()
    elif a.cmd == "auth":
        auth()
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
        print(graph.run().get("outcome"))
    elif a.cmd == "autopilot":
        autopilot()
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
