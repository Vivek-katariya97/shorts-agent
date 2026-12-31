"""Settings come from .env; everything else has a working default."""
import os
import re
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
ENV = ROOT / ".env"
load_dotenv(ENV)

DATA = Path(os.getenv("AGENT_DATA", ROOT / "data"))
VIDEOS = DATA / "videos"
REPORTS = DATA / "reports"
DB_PATH = DATA / "agent.db"
MODELS = ROOT / "models"
SECRETS = ROOT / "secrets"
FONTS = ROOT / "assets" / "fonts"

GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()
YOUTUBE_API_KEY = os.getenv("YOUTUBE_API_KEY", "").strip()
GEMINI_MODELS = [m.strip() for m in os.getenv(
    "GEMINI_MODELS",
    "gemini-3.8-flash,gemini-3.6-flash,gemini-3.5-flash-lite,gemini-3.1-flash-lite",
).replace("gemini-flash-latest", "gemini-3.1-flash-lite").split(",") if m.strip()]  # the alias stopped working
AUTO_PUBLISH = os.getenv("AUTO_PUBLISH", "false").strip().lower() == "true"
# skit = 3D robot stories. slides = the faster 2D style.
FORMAT = os.getenv("FORMAT", "skit").strip().lower()
# trends = what people talk about now. projects = only the topics in knowledge/facts.json.
TOPICS = os.getenv("TOPICS", "trends").strip().lower()
PRIVACY = os.getenv("PRIVACY", "public").strip().lower()
PUBLISH_TIMES = [t.strip() for t in os.getenv("PUBLISH_TIMES", "11:00,18:30,21:30").split(",") if t.strip()]
MAX_DRAFTS = 6  # scripts tried for one video
MAX_PER_DAY = int(os.getenv("MAX_PER_DAY", "3"))
# kokoro runs on this PC. gemini uses the free tier, with Kokoro as the backup.
VOICE_ENGINE = os.getenv("VOICE_ENGINE", "kokoro").strip().lower()
GEMINI_TTS_MODELS = ["gemini-3.8-flash-tts", "gemini-3.8-flash-lite-tts"]
GEMINI_VOICE = os.getenv("GEMINI_VOICE", "Puck")
VOICE = os.getenv("VOICE", "am_puck")
VOICE_SPEED = float(os.getenv("VOICE_SPEED", "1.12"))

# Used one at a time, and only while too few channels qualify.
EXTRA_QUERIES = [
    "crewai agents", "ai agent memory", "function calling llm", "agentic workflow python", "local llm agent ollama",
    "multi agent system", "pydantic ai", "vector database explained", "llm evaluation", "ai agent architecture",
    "autogen agents", "build mcp server",
]
# Channels left out by hand, with the reason that the report shows.
EXCLUDED_CHANNELS = {
    "UCxgo0OMZU9SiaYpJsuZKWkQ": "appears to be the official channel of a well-known AI product, so its audience was not new",
}
TARGET_ACCOUNTS = 20
SPARE_ACCOUNTS = 3  # found on top of the target, in case one turns out to be unsuitable
HOOK_STYLES = {
    "howto": "Open with the finished result or a clear promise, then show the exact steps.",
    "failure": "Open with something that broke or went wrong, stated flatly.",
    "question": "Open with one specific question the viewer has asked themselves.",
    "contrarian": "Open by disagreeing with common advice about this subject.",
    "result": "Open with the measured result, then explain how it happened.",
}
SEARCH_QUERIES = [
    "ai agents tutorial shorts", "build ai agent", "langgraph", "langchain agent",
    "mcp server ai", "voice ai agent", "terminal ai coding agent", "cursor ai coding tips",
    "rag explained", "llm engineering", "n8n ai agent", "openai agents sdk",
    "ai coding agent", "prompt engineering developers", "vibe coding", "ai engineer shorts",
]


def save(key: str, value: str) -> None:
    """Change one line of .env and keep the rest."""
    if key not in ("GEMINI_API_KEY", "YOUTUBE_API_KEY", "AUTO_PUBLISH") or not re.fullmatch(r"[\w.:/+=-]+", value, re.ASCII):
        raise ValueError("That does not look right. Copy only the key, without spaces.")
    if not ENV.exists():
        example = ROOT / ".env.example"
        ENV.write_text(example.read_text(encoding="utf-8") if example.exists() else "", encoding="utf-8")
    lines, new = ENV.read_text(encoding="utf-8-sig").splitlines(), f"{key}={value}"
    at = [i for i, line in enumerate(lines) if re.match(rf"\s*(export\s+)?{key}\s*=", line)]
    for i in at:
        lines[i] = new
    ENV.write_text("\n".join(lines + ([] if at else [new])) + "\n", encoding="utf-8")
    os.environ[key] = value
    globals()[key] = value == "true" if key == "AUTO_PUBLISH" else value
