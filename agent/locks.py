"""One job of each kind at a time, across every window and the app.

A lock belongs to a running process, so the system frees it even after a crash. "make" covers writing and drawing,
"upload" covers publishing and the YouTube sign-in, and "autopilot" is held for as long as the schedule runs.
"""
import json
import os
import re
import subprocess
import time
from contextlib import contextmanager
from pathlib import Path

from . import config, db

NAMES = ("make", "upload", "autopilot")


class Busy(RuntimeError):
    pass


def _grab(name: str):
    """An open file that holds the lock, or None if another process has it."""
    config.DATA.mkdir(parents=True, exist_ok=True)
    f = open(config.DATA / f"{name}.lock", "a+b")
    try:
        if os.name == "nt":
            import msvcrt
            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return f
    except OSError:
        f.close()
        return None


def _free(f) -> None:
    if os.name == "nt":
        import msvcrt
        f.seek(0)
        msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
    f.close()


def _read(name: str) -> dict:
    try:
        return json.loads((config.DATA / f"{name}.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def note(name: str, **more) -> None:
    """Tell the app how far this job is. Only the process that holds the lock calls this."""
    target, part = config.DATA / f"{name}.json", config.DATA / f"{name}.json.{os.getpid()}"
    part.write_text(json.dumps({**_read(name), **more}), encoding="utf-8")
    for _ in range(20):
        try:
            os.replace(part, target)
            return
        except PermissionError:  # Windows refuses while the app is reading the file
            time.sleep(0.05)
    part.unlink(missing_ok=True)


def short(e: BaseException) -> str:
    """A message that is safe to show. The full text of a YouTube error contains the API key."""
    if isinstance(e, KeyboardInterrupt):
        return "Stopped in its window."
    if isinstance(e, (RuntimeError, SystemExit)):
        return str(e)[:600]
    from .youtube import reason
    return f"{type(e).__name__}: {reason(e)}" if getattr(e, "resp", None) is not None else type(e).__name__


@contextmanager
def hold(name: str, what: str, wait: float = 3):
    """Hold a lock while a job runs, and leave its result for the app."""
    until = time.monotonic() + wait
    while (f := _grab(name)) is None:  # the app holds it for a moment when it looks
        if time.monotonic() > until:
            raise Busy(f"The agent is already busy: {_read(name).get('what') or name}. Wait until it is done.")
        time.sleep(0.1)
    try:
        stop_file(name).unlink(missing_ok=True)
        (config.DATA / f"{name}.json").unlink(missing_ok=True)
        note(name, what=what, pid=os.getpid(), at=db.now())
        try:
            yield
        except BaseException as e:
            fine = isinstance(e, SystemExit) and not e.code
            note(name, ended=db.now(), ok=fine, message="" if fine else short(e))
            raise
        note(name, ended=db.now(), ok=True)
    finally:
        _free(f)


def status(name: str) -> dict:
    """on: a process holds the lock now. lost: the last job was ended from outside before it finished."""
    f = _grab(name)
    if f:
        _free(f)
    info = _read(name)
    return {**info, "on": f is None, "lost": f is not None and bool(info) and "ended" not in info,
            "stopping": f is None and stop_file(name).exists()}


def stop_file(name: str):
    return config.DATA / f"{name}.stop"


def ask_stop(name: str) -> None:
    """The job stops itself at the next safe point, so an upload or a drawing is never cut in half."""
    stop_file(name).write_text("stop", encoding="utf-8")


def stopping(name: str) -> bool:
    return stop_file(name).exists()


KIND = {"autopilot": "autopilot", "publish": "upload", "auth": "upload", "signin": "upload", "run": "make", "batch": "make",
        "research": "make", "trial": "make", "review": "make", "skits": "make", "starters": "make", "voiceover": "make"}
COMMAND = re.compile(r"-m\s+\"?agent\"?\s+\"?(\w+)")


def processes() -> list[tuple[int, str]] | None:
    """(id, command line) of every Python process, or None if the system does not tell."""
    if os.name == "nt":
        ask = ("[Console]::OutputEncoding=[Text.Encoding]::UTF8; Get-CimInstance Win32_Process -Filter \"Name LIKE 'python%'\" "
               "| ForEach-Object { \"$($_.ProcessId) $($_.CommandLine)\" }")
        command = ["powershell", "-NoProfile", "-NonInteractive", "-Command", ask]
    else:
        command = ["ps", "-axo", "pid=,comm=,args="]
    try:
        r = subprocess.run(command, capture_output=True, timeout=25, creationflags=0x08000000 if os.name == "nt" else 0)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if r.returncode:
        return None
    rows = []
    for text in r.stdout.decode("utf-8", errors="replace").splitlines():
        pid, _, args = text.strip().partition(" ")
        if os.name != "nt":
            program, _, args = args.strip().partition(" ")
            if not Path(program).name.lower().startswith("python"):
                continue
        if pid.isdigit():
            rows.append((int(pid), args.strip()))
    return rows if os.getpid() in [pid for pid, _ in rows] else None  # a list without this process cannot be trusted


def older() -> tuple[list[str], bool]:
    """Agent commands that run without a lock, because they were started before locks existed.

    The second value is False when some process could not be read, such as one in an administrator window.
    """
    rows = processes()
    if rows is None:
        return [], False
    mine, found, sure = {os.getpid(), os.getppid()}, set(), True
    for pid, args in rows:
        if pid in mine:
            continue
        if not args:
            sure = False
        match = COMMAND.search(args)
        if match and "python" in args.lower() and match[1] in KIND:
            found.add(match[1])
    return sorted(c for c in found if not status(KIND[c])["on"]), sure


def refuse_older() -> None:
    found, _ = older()
    if found:
        raise Busy(f"An older agent window is still running ({', '.join(found)}). Close that window first, then try again.")
