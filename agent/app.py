"""Open the app in its own window: "Shorts Agent.bat", or pythonw -m agent.app.

The server listens on this computer only. It stays on when the window is closed, so opening it again is quick.
"""
import ctypes
import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import time
import urllib.request
import webbrowser
from pathlib import Path

from . import config, jobs, locks

PORTS = range(8777, 8797)


def answers(port: int) -> bool:
    try:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(f"http://127.0.0.1:{port}/_stcore/health", timeout=2) as r:
            return r.status == 200
    except OSError:
        return False


def code() -> int:
    """Changes when a new version is copied over this one."""
    files = [config.ROOT / "dashboard.py", *config.ROOT.glob("agent/*.py"), *config.ROOT.glob("dashboard_ui/*.*")]
    return max(f.stat().st_mtime_ns for f in files)


def free_port() -> int:
    for port in PORTS:
        with socket.socket() as s:
            if s.connect_ex(("127.0.0.1", port)):
                return port
    raise RuntimeError("No free port was found. Restart the computer and try again.")


def serve() -> int:
    """The port of the running app. Starts the app first if needed."""
    saved = config.DATA / "server.json"
    try:
        old = json.loads(saved.read_text(encoding="utf-8"))
        if answers(old["port"]):
            if old["code"] == code():
                return old["port"]
            os.kill(old["pid"], signal.SIGTERM)  # it still runs the version from before an update
    except (OSError, ValueError, KeyError):
        pass
    port = free_port()
    log = jobs.log_path("app")
    log.parent.mkdir(parents=True, exist_ok=True)
    with open(log, "wb") as out:
        child = subprocess.Popen([jobs.python(), "-m", "streamlit", "run", "dashboard.py", "--server.port", str(port), "--server.address",
                                  "127.0.0.1", "--server.headless", "true"], cwd=config.ROOT, stdin=subprocess.DEVNULL, stdout=out,
                                 stderr=subprocess.STDOUT, **jobs.background())
    for _ in range(240):
        if answers(port):
            saved.write_text(json.dumps({"port": port, "pid": child.pid, "code": code()}), encoding="utf-8")
            return port
        if child.poll() is not None:
            break
        time.sleep(0.5)
    raise RuntimeError(f"The app did not start. The reason is in {log}")


def show(url: str) -> None:
    """A window of its own in Edge or Chrome, or a tab in the usual browser."""
    found = [shutil.which("msedge"), shutil.which("chrome")]
    if os.name == "nt":
        for base in filter(None, (os.getenv("ProgramFiles(x86)"), os.getenv("ProgramFiles"), os.getenv("LOCALAPPDATA"))):
            found += [str(Path(base, "Microsoft/Edge/Application/msedge.exe")), str(Path(base, "Google/Chrome/Application/chrome.exe"))]
    for browser in found:
        if browser and Path(browser).is_file():
            subprocess.Popen([browser, f"--app={url}", "--window-size=1360,940"], **jobs.background())
            return
    webbrowser.open(url)


def main() -> None:
    try:
        with locks.hold("app", "opening the app", wait=130):  # a second double-click waits for the first
            port = serve()
        show(f"http://127.0.0.1:{port}")
    except Exception as e:
        if os.name != "nt":
            sys.exit(f"Error: {e}")
        ctypes.windll.user32.MessageBoxW(None, str(e), "Shorts Agent", 0x10)
        sys.exit(1)


if __name__ == "__main__":
    main()
