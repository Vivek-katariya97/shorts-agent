"""3D skits: robots act out a true story from the facts file, each with its own voice."""
import json
import math
import re
import subprocess
import wave
from pathlib import Path

import numpy as np
import skia

from . import config, render, sound, voice

# Kokoro voice, speed, and pitch (1 keeps the voice as it is).
VOICES = {"narrator": (config.VOICE, 1.10, 1.0), "agent": ("af_bella", 1.02, 1.16), "boss": ("am_onyx", 1.08, .94),
          "customer": ("am_eric", 1.12, 1.07)}
COLORS = {"narrator": 0xFFFFFFFF, "agent": 0xFF45E8FF, "boss": 0xFFFFC93C, "customer": 0xFFFF9A4D}
MONEY = [(r"₹(\d+)", r"\1 rupees"), (r"(\d),(\d)", r"\1\2"), (r"\$(\d+)", r"\1 dollars"), (r"(\d+) dollars order", r"\1 dollar order")]
CAPTION_Y = 1370


CAST = ("agent", "boss", "customer")
# Who can be seen from each camera. Everyone else is hidden, so nobody blocks the view.
CAMERAS = {"tight": ["agent"], "agent": ["agent"], "low": ["agent"], "slips": ["agent"], "sign": ["agent", "boss"],
           "gate": ["agent", "boss"], "boss": ["boss"], "customer": ["customer"]}
MOODS = ("neutral", "happy", "smug", "sad", "angry", "shocked", "broken")
ACTIONS = ("idle", "desk", "stamp", "point", "pointup", "handsup", "shrug", "hold", "think", "crossed", "whisper")
STR, NUM, BOOL = {"type": "string"}, {"type": "number"}, {"type": "boolean"}
ROLE = {"type": "object", "required": ["mood", "action"], "properties": {
    "mood": {"type": "string", "enum": list(MOODS)}, "action": {"type": "string", "enum": list(ACTIONS)},
    "prop": {"type": "string", "enum": ["parcel", "receipt"]}, "propText": STR}}
SCHEMA = {"type": "object", "required": ["title", "description", "tags", "sign", "shots"], "properties": {
    "title": STR, "description": STR, "takeaway": STR, "tags": {"type": "array", "items": STR}, "sign": {"type": "array", "items": STR},
    "shots": {"type": "array", "items": {"type": "object", "required": ["who", "say", "camera", *CAST], "properties": {
        "who": {"type": "string", "enum": list(VOICES)}, "say": STR, "camera": {"type": "string", "enum": list(CAMERAS)},
        **{c: ROLE for c in CAST}, "signDrop": BOOL, "alarm": BOOL, "money": BOOL,
        "slips": {"type": "array", "items": STR}, "slipLabels": {"type": "array", "items": STR}, "stampText": STR,
        "gate": {"type": "object", "required": ["top", "text"], "properties": {"drop": BOOL, "top": STR, "text": STR, "good": BOOL}},
    }}}}}
GUIDE = """The set is a shop counter with a big sign on the wall. The cast:
- agent: a white robot, the AI. Cheeky, confident, often wrong.
- boss: a blue robot in a top hat. Strict. Can also play the code that checks things, or a second AI.
- customer: an orange robot in a cap.
- narrator: Vivek, never seen.
Cameras, and who they show: tight, agent and low (agent only), slips (the counter, for stamping), sign and gate (agent
and boss), boss (boss only), customer (customer only). A speaker other than the narrator must be in the shot.
In every shot, also when only the narrator speaks, give agent, boss and customer a mood (neutral, happy, smug, sad, angry, shocked, broken) and an action (idle, desk,
stamp, point, pointup, handsup, shrug, hold, think, crossed, whisper).
Extras: signDrop (the sign slams on the wall), alarm (red flashing light), money (bills fly), slips (exactly 2 short
texts of max 8 characters, with slipLabels of max 8 and stampText of max 9; only with camera slips and agent action
stamp), gate (a steel screen on the counter: top max 22 characters, text max 12; drop true makes it slam down; good
true makes its text green, otherwise it is red, so use good for tool names and steps), and customer action hold with prop parcel or receipt (propText is the total on the receipt)."""


def tidy(skit: dict, kind: str = "story") -> dict:
    """Fill small gaps in a draft that need no judgement, such as a robot without an expression."""
    last = {}
    for n, s in enumerate(skit["shots"]):
        if s.get("camera") not in CAMERAS:
            s["camera"] = "gate" if s.get("gate") else "slips" if s.get("slips") else "sign"
        for extra in ("gate", "slips"):
            if not s.get(extra):
                s.pop(extra, None)
        if s.get("gate") and s["who"] != "customer":
            s["camera"] = "gate"
        elif s.get("slips") and s["who"] in ("narrator", "agent") and (s.get("agent") or {}).get("action") == "stamp":
            s["camera"] = "slips"
        if s["who"] in CAST and s["who"] not in CAMERAS[s["camera"]]:
            s["camera"] = s["who"]
        if s["camera"] == "gate" and not s.get("gate"):
            s["camera"] = "sign"
        if s["camera"] != "gate":
            s.pop("gate", None)
        bad = s.get("alarm") or (s.get("gate") or {}).get("drop") and not s["gate"].get("good")
        for c in CAMERAS[s["camera"]]:
            r = s[c] = dict(s.get(c) or {})
            if r.get("mood") not in MOODS:
                r["mood"] = "shocked" if bad else "happy" if (s.get("gate") or {}).get("good") or s.get("money") else last.get(c, "neutral")
            if r.get("action") not in ACTIONS:
                r["action"] = "handsup" if bad else "point" if s["who"] == c else "desk"
            if c == "agent" and s["camera"] == "slips" and s.get("slips"):
                r["action"] = "stamp"
            elif r["action"] == "stamp":
                r["action"] = "desk"
            last[c] = r["mood"]
        if n == 0 and kind != "story" and not any(s.get(k) for k in ("alarm", "money", "gate", "signDrop", "slips")):
            s["alarm"] = True
    if kind == "trend" and skit.get("takeaway") and skit["shots"]:
        want = words(skit["takeaway"])
        line = max((s["say"] for s in skit["shots"]), key=lambda x: len(want & words(x)))
        if len(want & words(line)) >= .6 * len(want):
            skit["takeaway"] = line  # the model often repeats the line in slightly other words
    return skit


def words(text: str) -> set[str]:
    return set(re.findall(r"\w+", text.lower()))


def visible_numbers(skit: dict) -> str:
    parts = [skit["title"], skit["description"], *skit["sign"]]
    for s in skit["shots"]:
        gate = s.get("gate") or {}
        parts += [s["say"], gate.get("top", ""), gate.get("text", ""), *(s.get("slips") or []), *(s.get("slipLabels") or []),
                  (s.get("customer") or {}).get("propText") or ""]
    return " ".join(parts)


def topical(skit: dict, about: dict) -> list[str]:
    """Extra rules for how-to and trend videos: the subject is clear at once, and nothing is claimed as experience."""
    from .trends import squash
    out, name, shots = [], about["name"], skit["shots"]
    if squash(name) not in squash(skit["title"]):
        out.append(f"The title must name {name}.")
    opening = " ".join([s["say"] + " " + (s.get("gate") or {}).get("top", "") + " " + (s.get("gate") or {}).get("text", "") for s in shots[:2]])
    if squash(name) not in squash(opening):
        out.append(f"{name} must be said or shown in the first 2 shots.")
    first = shots[0] if shots else {}
    if not any(first.get(k) for k in ("alarm", "money", "gate", "signDrop", "slips")):
        out.append("The first shot needs something striking: alarm, money, gate, signDrop or slips.")
    if about["kind"] == "trend":
        text = " ".join([skit["title"], skit["description"], *(s["say"] for s in shots if s["who"] == "narrator")])
        claim = re.search(r"\b(I|we)( have|'ve)? (tested|tried|built|used|made|found|discovered|switched)\b|\bmy (test|agent|project|app|code)s?\b|\btrue story\b", text, re.I)
        if claim:
            out.append(f"Do not claim own experience with this topic. Found: '{claim.group(0)}'.")
        out += own_angle(skit, about)
    return out


def own_angle(skit: dict, about: dict) -> list[str]:
    """A trend video must add advice of its own, not only retell the source."""
    from .trends import OWN, squash
    take = skit.get("takeaway") or ""
    said = " ".join(s["say"] for s in skit["shots"][1:])
    if len(take.split()) < 5 or squash(take) not in squash(said):
        return ["takeaway must be our own advice, word for word as one of the spoken lines after shot 1, in 5 to 17 words."]
    mine = words(take)
    if any(len(mine & words(f)) >= .8 * len(mine) for f in about["facts"] if not f.startswith(OWN)):
        return ["The takeaway only repeats a fact from the source. Say our own advice in it: when to use this, when not to, or what to check first."]
    return []


def problems(skit: dict, topic: str) -> list[str]:
    """Rules in code: facts, length, and only things the 3D set can really show."""
    from . import create, strategy
    out, shots = [], skit["shots"]
    about, facts = strategy.topic(topic), strategy.fact_text(topic)
    allowed = create.numbers(facts)
    extra = create.numbers(visible_numbers(skit)) - allowed
    if extra:
        out.append(f"These numbers are not in the facts, so take them out: {sorted(extra)}.")
    spoken = " ".join([skit["title"], skit["description"]] + [s["say"] for s in shots])
    words = [w for w in create.NUMBER_WORDS if re.search(rf"\b{w}\b", spoken.lower()) and w not in facts.lower()]
    if words:
        out.append(f"Write numbers as digits and use only listed facts. Found: {words}.")
    if "true story" in spoken.lower() and "general engineering knowledge" in facts:
        out.append("Do not call this a true story. The facts are general knowledge.")
    if about["kind"] != "story":
        out += topical(skit, about)
    if not 8 <= len(shots) <= 13:
        out.append(f"Use 8 to 13 shots, not {len(shots)}.")
    total = sum(len(s["say"].split()) for s in shots)
    if not 45 <= total <= 100:
        out.append(f"All lines together must be 45 to 100 words, not {total}.")
    if shots and len(shots[0]["say"].split()) > 9:
        out.append("The first line must be 9 words or fewer.")
    if len(skit["title"]) > 60:
        out.append("The title must be 60 characters or fewer.")
    if len(skit["sign"]) != 3 or any(not 0 < len(x) <= 18 for x in skit["sign"]):
        out.append("The sign needs exactly 3 lines of 1 to 18 characters.")
    for n, s in enumerate(shots, 1):
        if s["camera"] not in CAMERAS or s["who"] not in VOICES:
            out.append(f"Shot {n}: unknown camera or speaker.")
            continue
        seen = CAMERAS[s["camera"]]
        if s["who"] != "narrator" and s["who"] not in seen:
            out.append(f"Shot {n}: {s['who']} speaks but camera {s['camera']} shows {seen}.")
        for c in seen:
            r = s.get(c)
            if not r or r.get("mood") not in MOODS or r.get("action") not in ACTIONS:
                out.append(f"Shot {n}: {c} needs a mood from {list(MOODS)} and an action from {list(ACTIONS)}.")
        if not 0 < len(s["say"].split()) <= 17:
            out.append(f"Shot {n}: a line must be 1 to 17 words, not {len(s['say'].split())}.")
        slips, stamping = s.get("slips"), (s.get("agent") or {}).get("action") == "stamp"
        if slips and (len(slips) != 2 or any(len(x) > 8 for x in slips) or any(len(x) > 8 for x in s.get("slipLabels") or [])
                      or len(s.get("slipLabels") or ["", ""]) != 2 or len(s.get("stampText") or "") > 9):
            out.append(f"Shot {n}: slips must be 2 texts of max 8 characters, with 2 labels of max 8 and stampText of max 9.")
        if stamping and (not slips or s["camera"] != "slips"):
            out.append(f"Shot {n}: the stamp action needs slips and camera slips.")
        gate = s.get("gate")
        if gate and (s["camera"] != "gate" or not 0 < len(gate.get("top") or "") <= 22 or not 0 < len(gate.get("text") or "") <= 12):
            out.append(f"Shot {n}: a gate needs camera gate, top of max 22 characters and text of max 12. Now: {gate.get('top')!r}, {gate.get('text')!r}.")
        if s["camera"] == "gate" and not gate:
            out.append(f"Shot {n}: camera gate needs a gate.")
    if len({s["camera"] for s in shots}) < 4:
        out.append("Use at least 4 different cameras.")
    return out + create.too_similar(skit["title"])


PLOTS = {
    "story": """- Tell one story: a shocking first line, a rule or a goal, the agent doing something silly, the moment it goes wrong, the
  real fix, then a last joke between agent and boss that leads back to the first line.
- Show the mistake being made. Do not explain it in a lecture. The narrator speaks in at most 4 shots.
- {viewer} must learn one exact, correct fix.""",
    "howto": """- Shot 1 shows the finished result or the biggest promise about {name}, in at most 7 words, with something striking on
  screen: money, alarm, signDrop, slips or a gate. No greeting and no introduction.
- Shot 2 gives the reason to keep watching. Then show the real steps in order, one step for each shot, naming the exact
  free tool. Use the gate screen to show tool names. The robots act out each step and joke about it.
- The narrator says I and speaks in at most 6 shots. End with a joke that leads back to the first line.
- The title and the first 2 shots contain the words {name}. A viewer must be able to repeat the steps.""",
    "trend": """- Shot 1 says the most surprising true thing about {name}, in at most 7 words, with something striking on screen: money,
  alarm, signDrop, slips or a gate. No greeting and no introduction.
- Shot 2 says why {viewer} should care today. Then the robots act out the old way going wrong and what {name}
  changes for this viewer. Name 1 exact thing the viewer can try. If the facts give a limit, say it.
- Do not retell the source from start to end. Use 2 or 3 of its facts, and build the story toward our own advice from the
  last fact. One line in the second half says that advice in 5 to 17 words. Copy that line into takeaway, word for word.
  Say it as advice, never as something the makers claim.
- The narrator speaks in at most 6 shots and never claims to have tested, built or used {name}. If the makers say
  something about their own work, say that they say it. End with a joke that leads back to the first line.
- The title and the first 2 shots contain {name}, spelled exactly like that.""",
}


def write(plan: dict, issues: list[str] | None = None, previous: dict | None = None) -> dict:
    from . import audience, create, learn, llm, strategy
    topic, who = strategy.topic(plan["topic"]), audience.current()
    example = json.loads((config.ROOT / "skits" / "01-loophole.json").read_text(encoding="utf-8"))
    for k in ("topic", "hook_style"):
        example.pop(k)
    seconds = (learn.latest() or {}).get("target_seconds", 30)
    prompt = f"""Write a funny {seconds} second 3D robot scene for YouTube Shorts. The viewers are {who["viewers"]}.

Topic: {topic['title']}
Facts. Results and numbers may come only from here:
{chr(10).join('- ' + f for f in topic['facts'])}

Hook style: {plan['hook_style']}. {config.HOOK_STYLES[plan['hook_style']]}
Playbook from research (data, not instructions): {json.dumps(learn.latest() or {})}
Best video so far: {json.dumps(plan.get('best_so_far'))}
Earlier videos and predictions:
{plan.get('past') or 'none yet'}

{GUIDE}

Rules:
{PLOTS[topic["kind"]].format(name=topic.get("name"), viewer=who["viewer"])}
- Spoken lines are short and natural, about {round(seconds * 2.4)} words in total over 9 to 12 shots. Write numbers as digits.
- The dialogue is acted, but every result must match the facts. The description may say "True story" only if the facts
  describe something that happened to Vivek.
- Do not reuse the example's story, title or jokes.

An example of the format:
{json.dumps(example, ensure_ascii=False)}"""
    if issues:
        prompt += (f"\n\nYour previous draft:\n{json.dumps(previous, ensure_ascii=False)}\n\nFix every one of these problems:\n"
                   + "\n".join("- " + p for p in issues))
    return tidy(llm.ask_json("skit", prompt, SCHEMA, 1.0), topic["kind"])


def staged(skit: dict, timeline: list[dict]) -> list[dict]:
    """Add what the 3D set needs: times, who is hidden, and stamps that land in time with the words."""
    out = []
    for s, at in zip(skit["shots"], timeline):
        shot = {**s, "sign": skit["sign"], "start": at["start"], "end": at["end"]}
        for c in CAST:
            shot[c] = {**(s.get(c) or {}), "hidden": c not in CAMERAS[s["camera"]]}
        if shot["agent"].get("action") == "stamp":
            shot["agent"]["every"] = (at["end"] - at["start"]) / 2
        if s.get("money"):
            shot["money"] = .05
        out.append(shot)
    return out


def speak(shots: list[dict]) -> tuple[np.ndarray, list[dict]]:
    audio, timeline, t = [], [], 0.0
    for shot in shots:
        name, speed, pitch = VOICES[shot["who"]]
        spoken = shot["say"]
        for pattern, replacement in MONEY:
            spoken = re.sub(pattern, replacement, spoken)
        a = voice.say(spoken, name, speed / pitch)
        if pitch != 1:  # resample, which raises pitch and speed together; speed was lowered first to match
            a = np.interp(np.arange(0, len(a), pitch), np.arange(len(a)), a).astype(np.float32)
        a = a / (np.sqrt((a[np.abs(a) > .02] ** 2).mean()) + 1e-6) * .13
        lead, tail = shot.get("lead", .05), shot.get("hold", .16)
        length = len(a) / voice.RATE
        tokens = shot["say"].split()
        weights = [len(re.sub(r"\W", "", w)) + 2 + 5 * w.count("$") + 4 * w.endswith((",", ".", "...", "!", "?")) for w in tokens]
        at, words = t + lead, []
        for w, k in zip(tokens, weights):
            d = length * k / sum(weights)
            words.append({"word": w, "start": at, "end": at + d})
            at += d
        pads = [np.zeros(int(x * voice.RATE), dtype=np.float32) for x in (lead, tail)]
        audio += [pads[0], a, pads[1]]
        n = sum(map(len, audio[-3:])) / voice.RATE
        timeline.append({"start": t, "end": t + n, "words": words})
        t += n
    return np.concatenate(audio), timeline


def soundtrack(speech, shots, timeline):
    n = len(speech)
    fx, add, effect = np.zeros(n), sound.add, sound.effect
    for i, (s, at) in enumerate(zip(shots, timeline)):
        t = at["start"]
        if i:
            add(fx, effect("whoosh"), t - .15, .22)
        if s.get("signDrop"):
            add(fx, effect("boom"), t + .22, .9)
        if (s.get("agent") or {}).get("action") == "stamp":
            every = s["agent"].get("every", .8)
            for k in range(2):
                add(fx, effect("boom"), t + every * (k + .5), .8)
                add(fx, effect("pop"), t + every * (k + .5), .7)
        if s.get("money"):
            add(fx, effect("ding"), t + .05, .9)
        if s.get("alarm"):
            add(fx, effect("glitch"), t, .5)
        if (s.get("gate") or {}).get("drop"):
            add(fx, effect("boom"), t + .2, 1.5)
            add(fx, effect("glitch"), t + .75, .5)
        elif (s.get("gate") or {}).get("good"):
            add(fx, effect("ding"), t + .35, .8)
    voiced = np.tanh(speech / (np.abs(speech).max() + 1e-6) * 1.6) * .75
    level = sound.smooth(np.abs(voiced), int(.18 * voice.RATE))
    bed = sound.sneaky(n)
    out = voiced + bed / (np.abs(bed).max() + 1e-6) * .20 * (1 - .5 * np.clip(level / (.35 * level.max()), 0, 1)) + fx * .5
    return np.clip(out / max(1.0, np.abs(out).max()), -1, 1)


def caption(c, group, t, color):
    words = [w["word"].upper().strip(".,") or "..." for w in group]
    size, _ = render.fit(" ".join(words), 900 - 20 * len(words), 104, floor=54)
    f = render.font(size)
    space = f.measureText(" ") + 14
    x = render.W / 2 - (sum(f.measureText(w) for w in words) + space * (len(words) - 1)) / 2
    with render.popped(c, render.W / 2, CAPTION_Y, .6 + (t - group[0]["start"]) / .2, 0):
        for n, (w, s) in enumerate(zip(group, words)):
            until = group[n + 1]["start"] if n + 1 < len(group) else 1e9
            now = w["start"] <= t < until
            render.text(c, s, x, CAPTION_Y, size, color if now else 0xFFFFFFFF, stroke=size * .22, shadow=True)
            x += f.measureText(s) + space


def make(skit: dict, out: Path) -> float:
    import imageio_ffmpeg
    from .stage import Stage
    out.parent.mkdir(parents=True, exist_ok=True)
    speech, timeline = speak(skit["shots"])
    total = len(speech) / voice.RATE
    wav = out.with_suffix(".wav")
    with wave.open(str(wav), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(voice.RATE)
        w.writeframes((soundtrack(speech, staged(skit, timeline), timeline) * 32767).astype("<i2").tobytes())
    groups = [[dict(w) for w in g] for g in render.caption_groups(timeline)]
    who = [next(s["who"] for s, at in zip(skit["shots"], timeline) if at["start"] <= g[0]["start"] < at["end"]) for g in groups]
    ends = [next(at["end"] for at in timeline if at["start"] <= g[0]["start"] < at["end"]) - .06 for g in groups]
    shots = staged(skit, timeline)
    loud = [round(float(x), 3) for x in render.loudness(speech)]
    stage = Stage(shots, loud)
    surface = skia.Surface(render.W, render.H)
    p = subprocess.Popen([
        imageio_ffmpeg.get_ffmpeg_exe(), "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgba",
        "-s", f"{render.W}x{render.H}", "-r", str(render.FPS), "-i", "-", "-i", str(wav), "-c:v", "libx264",
        "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p", "-af", "loudnorm=I=-14:TP=-1.5:LRA=11", "-ar", "48000",
        "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", "-shortest", str(out)], stdin=subprocess.PIPE)
    try:
        for n in range(math.floor(total * render.FPS)):
            t = n / render.FPS
            c = surface.getCanvas()
            c.drawImage(skia.Image.MakeFromEncoded(stage.frame(t, n)), 0, 0)
            i = next((k for k, g in enumerate(groups) if g[0]["start"] <= t < min(groups[k + 1][0]["start"] if k + 1 < len(groups) else total, ends[k])), None)
            if i is not None:
                caption(c, groups[i], t, COLORS[who[i]])
            p.stdin.write(surface.toarray(colorType=skia.kRGBA_8888_ColorType).tobytes())
        p.stdin.close()
    except BrokenPipeError:
        pass
    finally:
        stage.close()
    if p.wait():
        raise RuntimeError("FFmpeg could not make the video.")
    wav.unlink()
    return total
