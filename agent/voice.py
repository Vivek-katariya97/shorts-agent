"""Voiceover: Kokoro (free, on this PC), Gemini speech (free tier) or your own recording.

Only Kokoro tells us where each sentence starts, because it speaks them one at a time. The other two are lined up
against a Kokoro reading of the same script, so captions and animations stay in time with any voice.
"""
import base64
import io
import re
import subprocess
import time
import urllib.request
import wave
from pathlib import Path

import numpy as np

from . import config, db

RELEASE = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/"
FILES = ("kokoro-v1.0.onnx", "voices-v1.0.bin")
RATE = 24000
HOP = 480  # 20 ms
STYLE = ("energetic and natural at a relaxed, easy to follow pace, like an excited developer telling a friend about a wild bug, "
         "with real ups and downs and no announcer tone")
SAY = [(r"(\d)%", r"\1 percent"), (r"\bLangGraph\b", "Lang Graph"), (r"\bRAG\b", "rag"), (r"\bSQL\b", "sequel"),
       (r"\bLLMs\b", "L L Ms"), (r"\bLLM\b", "L L M"), (r"\bMCP\b", "M C P"), (r"\bms\b", "milliseconds"),
       (r"\bAPI\b", "A P I"), (r"\bFAISS\b", "face")]
_model = None


def download() -> None:
    config.MODELS.mkdir(exist_ok=True)
    for name in FILES:
        target = config.MODELS / name
        if not target.exists():
            print(f"  downloading {name}")
            part = target.with_suffix(".part")
            urllib.request.urlretrieve(RELEASE + name, part)
            part.replace(target)


def trim(a: np.ndarray, pad: float = 0.02) -> np.ndarray:
    loud = np.flatnonzero(np.abs(a) > 0.01)
    if not len(loud):
        return a
    p = int(pad * RATE)
    return a[max(0, loud[0] - p): loud[-1] + p]


def model():
    global _model
    if _model is None:
        from kokoro_onnx import Kokoro
        download()
        _model = Kokoro(str(config.MODELS / FILES[0]), str(config.MODELS / FILES[1]))
    return _model


def say(sentence: str, name: str, speed: float) -> np.ndarray:
    for pattern, replacement in SAY:
        sentence = re.sub(pattern, replacement, sentence)
    a, _ = model().create(sentence, voice=name, speed=speed, lang="en-us")
    return trim(np.asarray(a, dtype=np.float32).reshape(-1))


def kokoro(scenes: list[dict]) -> tuple[np.ndarray, list[dict]]:
    """Audio, plus each scene's start, end and word timings."""
    audio, timeline, t = [], [], 0.0
    for scene in scenes:
        start, words = t, []
        for sentence in re.split(r"(?<=[.!?])\s+", scene["say"].strip()):
            a = say(sentence, config.VOICE, config.VOICE_SPEED)
            length = len(a) / RATE
            tokens = sentence.split()
            weights = [len(re.sub(r"\W", "", w)) + 2 + 3 * w.count("%") + 2 * w.endswith((",", ".", ":")) for w in tokens]
            at = t
            for w, k in zip(tokens, weights):
                d = length * k / sum(weights)
                words.append({"word": w, "start": at, "end": at + d})
                at += d
            gap = np.zeros(int(0.14 * RATE), dtype=np.float32)
            audio += [a, gap]
            t += (len(a) + len(gap)) / RATE
        timeline.append({"start": start, "end": t, "words": words})
    return np.concatenate(audio), timeline


def gemini(scenes: list[dict]) -> np.ndarray:
    """One request for the whole script, so the delivery flows from line to line."""
    from . import llm
    text = " ".join(s["say"].strip() for s in scenes)
    errors = []
    for model in config.GEMINI_TTS_MODELS:
        started = time.time()
        try:
            r = llm.client().interactions.create(
                model=model, response_format={"type": "audio"},
                input=[{"type": "user_input", "content": [{
                    "type": "text", "text": text, "annotations": [{"type": "speech_metadata", "style": STYLE}]}]}],
                generation_config={"speech_config": [{"voice": config.GEMINI_VOICE}]})
            with wave.open(io.BytesIO(base64.b64decode(r.output_audio.data))) as w:
                if w.getframerate() != RATE or w.getnchannels() != 1 or w.getsampwidth() != 2:
                    raise ValueError("unexpected audio format")
                # Streamed WAV headers can overstate the length, so read whatever is there.
                a = np.frombuffer(w.readframes(w.getnframes()), dtype="<i2").astype(np.float32) / 32768
            words = len(text.split())
            if not words / 6 < len(a) / RATE < words / 1.2:
                raise ValueError(f"{len(a) / RATE:.0f}s of audio for {words} words")
            db.insert("llm_calls", at=db.now(), purpose="voice", model=model, tokens_in=0, tokens_out=0,
                      seconds=round(time.time() - started, 1), ok=1, error="")
            return trim(a)
        except Exception as e:
            msg = str(e).replace(config.GEMINI_API_KEY or "\0", "***")[:300]
            errors.append(f"{model}: {msg}")
            db.insert("llm_calls", at=db.now(), purpose="voice", model=model, tokens_in=0, tokens_out=0,
                      seconds=round(time.time() - started, 1), ok=0, error=msg)
    raise RuntimeError("; ".join(errors))


def load(path: Path) -> np.ndarray:
    """Any audio file, such as a phone recording, with background hum reduced."""
    import imageio_ffmpeg
    r = subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), "-loglevel", "error", "-i", str(path), "-af",
                        "highpass=f=80,afftdn=nf=-25", "-ac", "1", "-ar", str(RATE), "-f", "f32le", "-"], capture_output=True)
    if r.returncode or not r.stdout:
        raise RuntimeError(f"Could not read {path}: {r.stderr.decode(errors='replace')[-300:]}")
    a = np.frombuffer(r.stdout, dtype="<f4")
    return trim(a / (np.abs(a).max() + 1e-6) * .9, .05)


def features(a: np.ndarray) -> np.ndarray:
    """Speaker-independent sound shape every 20 ms (mel cepstrum plus loudness)."""
    size = 1024
    a = np.pad(a, (size // 2, size // 2))
    frames = np.lib.stride_tricks.sliding_window_view(a, size)[::HOP] * np.hanning(size)
    power = np.abs(np.fft.rfft(frames)) ** 2
    mel = np.linspace(0, 2595 * np.log10(1 + 8000 / 700), 28)
    hz = 700 * (10 ** (mel / 2595) - 1)
    f = np.fft.rfftfreq(size, 1 / RATE)
    bank = np.array([np.clip(np.minimum((f - l) / (m - l), (h - f) / (h - m)), 0, None)
                     for l, m, h in zip(hz, hz[1:], hz[2:])])
    logs = np.log(power @ bank.T + 1e-5)
    n = np.arange(26)
    dct = np.cos(np.pi / 26 * (n + .5)[None] * np.arange(1, 14)[:, None])
    ceps = logs @ dct.T
    level = logs.mean(1, keepdims=True)
    x = np.hstack([ceps, level * 3])
    return (x - x.mean(0)) / (x.std(0) + 1e-6) * np.r_[np.ones(13), 2.0]


def align(ref: np.ndarray, other: np.ndarray):
    """Dynamic time warping. Returns a function from seconds in ref to seconds in other."""
    a, b = features(ref), features(other)
    cost = np.sqrt(((a[:, None] - b[None]) ** 2).sum(2))
    n, m = cost.shape
    total = np.full((n + 1, m + 1), np.inf)
    total[0, 0] = 0
    for i in range(1, n + 1):
        diag = np.minimum(total[i - 1, :-1], total[i - 1, 1:] + .3).tolist()
        row, left = cost[i - 1].tolist(), np.inf
        for j in range(m):
            left = row[j] + min(diag[j], left + .3)
            total[i, j + 1] = left
    i, j, path = n, m, {}
    while i > 0 and j > 0:
        path.setdefault(i - 1, []).append(j - 1)
        step = int(np.argmin((total[i - 1, j - 1], total[i - 1, j], total[i, j - 1])))
        i, j = i - (step != 2), j - (step != 1)
    xs = sorted(path)
    ys = np.maximum.accumulate([float(np.mean(path[x])) for x in xs])
    k = HOP / RATE
    return lambda s: float(np.interp(s / k, xs, ys)) * k


def speak(scenes: list[dict], recording: Path | None = None) -> tuple[np.ndarray, list[dict]]:
    guide, timeline = kokoro(scenes)
    if recording:
        audio = load(recording)
    elif config.VOICE_ENGINE == "gemini" and config.GEMINI_API_KEY:
        try:
            audio = gemini(scenes)
        except Exception as e:
            print(f"  Gemini voice is not available, using Kokoro: {str(e)[:200]}")
            return guide, timeline
    else:
        return guide, timeline
    at = align(guide, audio)
    total = len(audio) / RATE
    starts = [0.0] + [at(s["start"]) for s in timeline[1:]] + [total]
    out = []
    for i, s in enumerate(timeline):
        words = [{"word": w["word"], "start": at(w["start"]), "end": at(w["end"])} for w in s["words"]]
        out.append({"start": starts[i], "end": starts[i + 1], "words": words})
    if any(s["end"] - s["start"] < .3 for s in out):
        raise RuntimeError("The voice does not match the script. Read every line, in order.")
    return audio, out
