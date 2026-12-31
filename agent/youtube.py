"""YouTube Data API. Public reads use the API key; uploading uses your own sign-in."""
import json
import threading
import time
from datetime import datetime, timedelta, timezone

from . import config, db

SCOPES = ["https://www.googleapis.com/auth/youtube.upload", "https://www.googleapis.com/auth/youtube.readonly"]


TIMEOUT = 20           # seconds to wait for one answer
MAX_SEARCHES = 90      # of the 100 free searches a day
MAX_UNITS = 8000       # of the 10,000 free units a day, so uploads and view counts still work


_lock = threading.Lock()   # research reads several channels at the same time


class Unavailable(RuntimeError):
    """YouTube cannot answer now. What was found so far is saved."""


class DailyLimit(Unavailable):
    pass


def reason(e: Exception) -> str:
    """A short cause. Never str(e), because YouTube errors contain the API key."""
    if getattr(e, "resp", None) is None:
        return type(e).__name__
    try:
        return json.loads(e.content)["error"]["errors"][0]["reason"]
    except (ValueError, KeyError, IndexError, TypeError):
        return f"HTTP {e.resp.status}"


def used_today() -> dict:
    # YouTube's day starts at midnight Pacific time. UTC-8 is exact in winter.
    day = (datetime.now(timezone.utc) - timedelta(hours=8)).strftime("%Y-%m-%d")
    saved = json.loads(db.get_setting("youtube_quota") or "{}")
    return saved if saved.get("day") == day else {"day": day, "searches": 0, "units": 0}


def ask(request, search: bool = False) -> dict:
    """One public read: counted, limited in time, tried 3 times, and never silent about a failure."""
    with _lock:
        used = used_today()
        if used["searches"] >= MAX_SEARCHES if search else used["units"] >= MAX_UNITS:
            raise DailyLimit("The free YouTube limit for today is used up.")
        used["searches" if search else "units"] += 1
        db.set_setting("youtube_quota", json.dumps(used))
    for attempt in range(3):
        try:
            return request.execute()
        except Exception as e:
            why, status = reason(e), int(getattr(getattr(e, "resp", None), "status", 0) or 0)
            if why in ("quotaExceeded", "dailyLimitExceeded"):
                raise DailyLimit("The free YouTube limit for today is used up.") from None
            if status and status < 500 and status != 429 and why not in ("rateLimitExceeded", "userRateLimitExceeded"):
                raise  # a real answer, such as a private list. Trying again cannot help.
            if not status and not isinstance(e, OSError) and type(e).__module__.split(".")[0] != "httplib2":
                raise
            print(f"  YouTube did not answer ({why}), attempt {attempt + 1} of 3", flush=True)
            time.sleep(2 * attempt + 1)
    raise Unavailable("YouTube did not answer 3 times in a row. Check the internet connection.")


def reader():
    from googleapiclient.discovery import build
    from googleapiclient.http import build_http
    if not config.YOUTUBE_API_KEY:
        raise RuntimeError("YOUTUBE_API_KEY is missing. Add it to .env.")
    http = build_http()
    http.timeout = TIMEOUT
    return build("youtube", "v3", developerKey=config.YOUTUBE_API_KEY, http=http, cache_discovery=False)


def owner():
    """Signed-in client. Opens the browser the first time."""
    from google.auth.exceptions import RefreshError
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    from google_auth_oauthlib.flow import InstalledAppFlow
    from googleapiclient.discovery import build
    token, secret = config.SECRETS / "token.json", config.SECRETS / "client_secret.json"
    creds = Credentials.from_authorized_user_file(str(token), SCOPES) if token.exists() else None
    if creds and not creds.valid and creds.refresh_token:
        try:
            creds.refresh(Request())
        except RefreshError:
            creds = None  # sign-ins for apps in "Testing" expire after 7 days
    if not creds or not creds.valid:
        if not secret.exists():
            raise RuntimeError("Put the OAuth file you downloaded at secrets/client_secret.json")
        print("  waiting for the Google sign-in in your browser, for up to 5 minutes", flush=True)
        try:
            creds = InstalledAppFlow.from_client_secrets_file(str(secret), SCOPES).run_local_server(port=0, timeout_seconds=300)
        except Exception as e:  # the library raises different errors when nobody answers
            raise RuntimeError(f"The Google sign-in was not finished ({type(e).__name__}). Try again.") from None
    config.SECRETS.mkdir(exist_ok=True)
    token.write_text(creds.to_json(), encoding="utf-8")
    return build("youtube", "v3", credentials=creds, cache_discovery=False)


def my_channel(yt) -> dict:
    items = yt.channels().list(part="snippet,statistics", mine=True).execute().get("items", [])
    if not items:
        raise RuntimeError("This Google account has no YouTube channel yet. Create one first.")
    return items[0]


def upload(path: str, title: str, description: str, tags: list[str]) -> dict:
    """Upload, then read the video back so the recorded privacy is what YouTube really set."""
    from googleapiclient.http import MediaFileUpload
    yt = owner()
    channel = my_channel(yt)
    expected = db.get_setting("channel_id")
    if not expected:
        raise RuntimeError('Run ".venv\\Scripts\\python -m agent auth" first and confirm the channel.')
    if channel["id"] != expected:
        raise RuntimeError(f"Signed in to '{channel['snippet']['title']}', not the channel you confirmed. "
                           'Run ".venv\\Scripts\\python -m agent auth" again.')
    body = {
        "snippet": {"title": title[:100], "description": description[:4900], "tags": tags[:15],
                    "categoryId": "28", "defaultLanguage": "en", "defaultAudioLanguage": "en"},
        "status": {"privacyStatus": config.PRIVACY, "selfDeclaredMadeForKids": False},
    }
    request = yt.videos().insert(part="snippet,status", body=body,
                                 media_body=MediaFileUpload(path, mimetype="video/mp4", resumable=True))
    response = None
    while response is None:
        _, response = request.next_chunk(num_retries=5)
    try:
        seen = yt.videos().list(part="status", id=response["id"]).execute().get("items", [])
    except Exception:  # the video is up. Failing here would upload it a second time later.
        seen = []
    status = (seen[0] if seen else response)["status"]
    return {"id": response["id"], "privacy": status["privacyStatus"]}


def chunks(items: list, size: int = 50):
    for i in range(0, len(items), size):
        yield items[i:i + size]
