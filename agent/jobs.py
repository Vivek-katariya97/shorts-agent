"""Start agent commands for the app. They run in the background and go on when the app is closed."""
import os
import subprocess
import sys
import time

from dotenv import dotenv_values

from . import config, locks

LOGS = "logs"
_children: list[subprocess.Popen] = []


def log_path(name: str):
    return config.DATA / LOGS / f"{name}.log"


def background() -> dict:
    """No window, and independent of the app."""
    return {"creationflags": 0x08000000 | 0x00000200} if os.name == "nt" else {"start_new_session": True}


def start(*args: str, wait: float = 40) -> None:
    """Run "python -m agent ..." and return once it works. Raises if it could not start."""
    name = locks.KIND[args[0]]
    if locks.status(name)["on"]:
        raise locks.Busy("The agent is already busy with this. Wait until it is done.")
    log = log_path(name)
    log.parent.mkdir(parents=True, exist_ok=True)
    before = locks.status(name).get("at"), locks.status(name).get("pid")
    env = {**os.environ, **{k: v for k, v in dotenv_values(config.ENV).items() if v is not None},
           "PYTHONUTF8": "1", "PYTHONUNBUFFERED": "1"}
    with open(log, "wb") as out:
        child = subprocess.Popen([python(), "-m", "agent", *args], cwd=config.ROOT, env=env, stdin=subprocess.DEVNULL,
                                 stdout=out, stderr=subprocess.STDOUT, **background())
    _children[:] = [c for c in _children if c.poll() is None] + [child]
    until = time.monotonic() + wait
    while time.monotonic() < until:
        now = locks.status(name)
        if (now.get("at"), now.get("pid")) != before and now.get("at"):
            return
        if child.poll() is not None:
            if child.returncode:
                raise RuntimeError((tail(name, 1) or ["It stopped at once."])[0].removeprefix("Error: "))
            return
        time.sleep(0.2)


def python() -> str:
    """python.exe, also when the app itself was opened with pythonw.exe."""
    exe = sys.executable
    return exe[:-len("pythonw.exe")] + "python.exe" if exe.lower().endswith("pythonw.exe") else exe


def tail(name: str, lines: int = 12) -> list[str]:
    try:
        text = log_path(name).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    return [x for x in text.splitlines() if x.strip()][-lines:]
