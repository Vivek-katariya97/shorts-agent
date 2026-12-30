"""Draw animated 1080x1920 scenes with Skia and encode them with the bundled FFmpeg.

No stock media and no paid APIs: the robot, backgrounds, music and sound effects are all generated here.
"""
import math
import random
import re
import subprocess
import wave
from functools import lru_cache
from pathlib import Path

import numpy as np
import skia

from . import config, robot, sound, voice
from .robot import INK, fill, glow, line, rrect

W, H, FPS = 1080, 1920, 30
LEFT, RIGHT, TOP, BOTTOM = 70, 1010, 190, 900   # main visual, clear of the Shorts buttons and title
CAPTION_Y, ROBOT_Y = 1035, 1430
WHITE, YELLOW, RED = 0xFFFFFFFF, 0xFFFFE14D, 0xFFFF4D5E
# Each scene takes the next look, so the screen changes completely at every cut: top, bottom, blob, accent.
LOOKS = [
    (0xFF5B16D0, 0xFF16063F, 0xFFE0329B, 0xFF4DF3FF),
    (0xFF0077E6, 0xFF041A4A, 0xFF00D5C8, 0xFFFFE14D),
    (0xFFE8431F, 0xFF4A0830, 0xFFFFA51F, 0xFFFFE14D),
    (0xFF00916E, 0xFF03283A, 0xFF7BE31A, 0xFFB6FF5C),
    (0xFFD81E77, 0xFF2B0750, 0xFF7A3CFF, 0xFF6DF5FF),
]
BAD_LOOK = (0xFFC2142F, 0xFF26040F, 0xFFFF6A1F, 0xFFFFE14D)
GOOD_LOOK = LOOKS[3]
DEFAULT_MOODS = {"title": "talking", "stat": "happy", "bars": "happy", "flow": "thinking", "versus": "talking",
                 "code": "cool", "chat": "shocked"}
BLACK_FONT, MONO = "InterDisplay-Black.otf", "JetBrainsMono-Bold.ttf"
BOLD = "Inter-Bold.otf"


@lru_cache(None)
def face(kind: str):
    return skia.Typeface.MakeFromFile(str(config.FONTS / kind))


@lru_cache(None)
def font(size: int, kind: str = BLACK_FONT):
    f = skia.Font(face(kind), size)
    f.setSubpixel(True)
    f.setEdging(skia.Font.Edging.kAntiAlias)
    return f


def clamp(x: float, a: float = 0, b: float = 1) -> float:
    return max(a, min(b, x))


def ease(x: float) -> float:
    return 1 - (1 - clamp(x)) ** 3


def pop(x: float) -> float:
    """0 to 1 with a bounce past the end."""
    x = clamp(x)
    return 1 + 2.7 * (x - 1) ** 3 + 1.7 * (x - 1) ** 2


def alpha(color: int, a: float) -> int:
    return (color & 0xFFFFFF) | (int(255 * clamp(a)) << 24)


def wrap(text: str, f, width: int) -> list[str]:
    lines, cur = [], ""
    for w in text.split():
        trial = f"{cur} {w}".strip()
        if f.measureText(trial) <= width or not cur:
            cur = trial
        else:
            lines.append(cur)
            cur = w
    return lines + [cur] if cur else lines


def fit(text: str, width: int, size: int, kind: str = BLACK_FONT, max_lines: int = 1, floor: int = 26):
    """Largest font size, down to a floor, at which the text fits."""
    while True:
        f = font(size, kind)
        lines = wrap(text, f, width)
        if size <= floor or (len(lines) <= max_lines and all(f.measureText(x) <= width for x in lines)):
            return size, lines
        size -= 4


def text(c, s, x, y, size, color=WHITE, kind=BLACK_FONT, anchor="l", stroke=0, shadow=False):
    """y is the vertical middle of capital letters."""
    f = font(size, kind)
    w = f.measureText(s)
    x -= {"l": 0, "m": w / 2, "r": w}[anchor]
    y += f.getMetrics().fCapHeight / 2
    if shadow:
        c.drawString(s, x, y + size * .07, f, glow(0x99000000, size * .06))
    if stroke:
        c.drawString(s, x, y, f, line(INK, stroke))
    c.drawString(s, x, y, f, fill(color))
    return w


class popped:
    """Scale drawing in around a point, with a bounce."""

    def __init__(self, c, x, y, k, turn=0.0):
        self.c, self.args = c, (x, y, max(.001, pop(k)), turn)

    def __enter__(self):
        x, y, s, turn = self.args
        self.c.save()
        self.c.translate(x, y)
        self.c.rotate(turn)
        self.c.scale(s, s)
        self.c.translate(-x, -y)

    def __exit__(self, *_):
        self.c.restore()


def card(c, x, y, w, h, r, color, edge=INK):
    rrect(c, x + 6, y + 16, w, h, r, glow(0x88000000, 16))
    rrect(c, x, y, w, h, r, fill(color))
    rrect(c, x, y, w, h, r, line(edge, 8))


def background(c, look, t, beat, rays):
    top, bottom, blob, accent = look
    c.drawPaint(skia.Paint(Shader=skia.GradientShader.MakeLinear(
        [skia.Point(0, 0), skia.Point(W * .3, H)], [top, bottom])))
    for i in range(3):
        a = t * (.5 + .13 * i) + i * 2.1
        x, y, r = W * (.5 + .45 * math.cos(a)), H * (.42 + .34 * math.sin(a * 1.2)), 430 + 60 * beat
        c.drawCircle(x, y, r, skia.Paint(AntiAlias=True, Shader=skia.GradientShader.MakeRadial(
            skia.Point(x, y), r, [alpha(blob, .55), alpha(blob, 0)])))
    if rays:
        c.save()
        c.translate(W / 2, 560)
        c.rotate(t * 16)
        for i in range(12):
            p = skia.Path()
            p.moveTo(0, 0)
            p.lineTo(1700 * math.cos(i * math.pi / 6), 1700 * math.sin(i * math.pi / 6))
            p.lineTo(1700 * math.cos((i + .5) * math.pi / 6), 1700 * math.sin((i + .5) * math.pi / 6))
            p.close()
            c.drawPath(p, fill(0x17FFFFFF))
        c.restore()
    horizon = 1240  # neon floor rushing toward the viewer
    floor = line(alpha(accent, .30 + .25 * beat), 3)
    for i in range(-9, 10):
        c.drawLine(W / 2 + i * 55, horizon, W / 2 + i * 330, H, floor)
    for i in range(9):
        z = ((i + t * 1.6) % 9) / 9
        y = horizon + (H - horizon) * z ** 2.2
        c.drawLine(0, y, W, y, floor)
    rng = random.Random(4)
    for i in range(34):
        x0, y0, v, r = rng.random(), rng.random(), rng.uniform(.03, .12), rng.uniform(2, 7)
        y = ((y0 - t * v) % 1) * H
        c.drawCircle(x0 * W + 22 * math.sin(t + i), y, r, fill(alpha(WHITE, .20 + .3 * (i % 3 == 0))))


# Every scene function gets: canvas, visual spec, seconds since the scene began, scene length, accent color.

def scene_title(c, v, t, dur, accent):
    sub = v.get("sub") or ""
    size, lines = fit(v["text"].upper(), RIGHT - LEFT, 190, max_lines=4, floor=84)
    while size * 1.02 * len(lines) > BOTTOM - TOP - (130 if sub else 0) and size > 60:
        size -= 4
        lines = wrap(v["text"].upper(), font(size), RIGHT - LEFT)
    step = size * 1.02
    y = (TOP + BOTTOM) / 2 - step * (len(lines) - 1) / 2 - (65 if sub else 0)
    for i, s in enumerate(lines):
        with popped(c, W / 2, y + i * step, (t - i * .10) / .30, -2.5):
            text(c, s, W / 2, y + i * step, size, YELLOW if i == len(lines) - 1 else WHITE, anchor="m",
                 stroke=size * .17, shadow=True)
    if sub:
        k = (t - .1 * len(lines) - .15) / .3
        if k > 0:
            size, lines2 = fit(sub, 820, 50, BOLD, max_lines=2, floor=36)
            h = 66 * len(lines2) + 34
            top = y + step * (len(lines) - .5) + 30
            with popped(c, W / 2, top + h / 2, k, 1.5):
                w = max(font(size, BOLD).measureText(s) for s in lines2) + 70
                card(c, W / 2 - w / 2, top, w, h, 28, WHITE)
                for i, s in enumerate(lines2):
                    text(c, s, W / 2, top + 50 + i * 66, size, INK, BOLD, "m")


def scene_stat(c, v, t, dur, accent):
    a, b = v["from"], v["to"]
    k = ease((t - .15) / min(1.1, dur * .5))
    value, suffix = a + (b - a) * k, v.get("suffix") or ""
    whole = float(a).is_integer() and float(b).is_integer()
    s = (f"{value:.0f}" if whole else f"{value:.1f}") + suffix
    size, _ = fit(max(f"{a:g}", f"{b:g}", key=len) + suffix, 860, 400, floor=130)
    done = t - .15 - min(1.1, dur * .5)
    turn = (t * 26) % 360
    ring = skia.Rect.MakeXYWH(W / 2 - 330, 480 - 290, 660, 660) if suffix == "%" else None
    if ring:
        size = min(size, 230)
        c.drawArc(ring, 0, 360, False, line(0x44000000, 58))
        c.drawArc(ring, -90, 3.6 * value, False, glow_line(accent, 70, 22))
        c.drawArc(ring, -90, 3.6 * value, False, line(accent, 52))
    else:
        for i in range(10):
            c.save()
            c.translate(W / 2, 500)
            c.rotate(turn + i * 36)
            c.drawLine(300, 0, 400 + 30 * k, 0, line(alpha(accent, .8), 14))
            c.restore()
    cy = 520 if ring else 500
    bump = 1 + (.22 * math.exp(-done * 7) if done > 0 else 0)
    c.save()
    c.translate(W / 2, cy)
    c.scale(bump, bump)
    text(c, s, 0, 0, size, WHITE if done < 0 else YELLOW, anchor="m", stroke=size * .13, shadow=True)
    c.restore()
    size, lines = fit(v["label"], 560 if ring else 860, 40 if ring else 58, BOLD, max_lines=2, floor=32)
    for i, s in enumerate(lines):
        text(c, s, W / 2, (690 if ring else 780) + i * size * 1.2, size, WHITE, BOLD, "m", stroke=10)
    if done > 0 and b > a:
        confetti(c, done)


def glow_line(color, width, blur):
    p = line(color, width)
    p.setMaskFilter(skia.MaskFilter.MakeBlur(skia.kNormal_BlurStyle, blur))
    return p


def confetti(c, t):
    rng = random.Random(9)
    for i in range(80):
        side = -1 if i % 2 else 1
        vx, vy = -side * rng.uniform(150, 900), -rng.uniform(900, 2100)
        x, y = W / 2 + side * 560 + vx * t, 1150 + vy * t + 1700 * t * t
        c.save()
        c.translate(x, y)
        c.rotate(rng.uniform(0, 360) + t * rng.uniform(-500, 500))
        c.drawRect(skia.Rect.MakeXYWH(-14, -8, 28, 16 * abs(math.cos(t * 7 + i))),
                   fill([YELLOW, 0xFF4DF3FF, 0xFFFF5FA8, 0xFF7BE31A, WHITE][i % 5]))
        c.restore()


def scene_bars(c, v, t, dur, accent):
    items, suffix = v["items"], v.get("suffix") or ""
    size, lines = fit(v["label"].upper(), RIGHT - LEFT, 76, max_lines=2, floor=46)
    for i, s in enumerate(lines):
        text(c, s, W / 2, TOP + 40 + i * size, size, WHITE, anchor="m", stroke=14)
    peak = 100 if suffix == "%" else max(x["value"] for x in items) or 1
    top, base = TOP + 100 + size * len(lines), BOTTOM - 70
    slot = (RIGHT - LEFT) / len(items)
    w = min(230, slot * .7)
    for i, x in enumerate(items):
        k = pop((t - .1 - i * .3) / .5)
        cx = LEFT + slot * (i + .5)
        h = max(24, (base - top - 60) * x["value"] / peak * k)
        color = accent if i == len(items) - 1 else 0xFFB9A8D8
        card(c, cx - w / 2, base - h, w, h, 24, color)
        text(c, f"{x['value'] * clamp(k):.0f}{suffix}", cx, base - h - 50, 84, WHITE, anchor="m", stroke=14)
        s, _ = fit(x["label"], int(slot) - 16, 44, BOLD)
        text(c, x["label"], cx, base + 46, s, WHITE, BOLD, "m", stroke=10)


def scene_flow(c, v, t, dur, accent):
    steps, active = v["steps"], v.get("active")
    n = len(steps)
    box = 120 if n <= 4 else 104
    gap = min(66, (BOTTOM - TOP - box * n) / max(1, n - 1))
    y0 = (TOP + BOTTOM) / 2 - (box * n + gap * (n - 1)) / 2
    for i, s in enumerate(steps):
        k = (t - i * .13) / .3
        if k <= 0:
            continue
        on = i == active and t > .25 + n * .13
        top = y0 + i * (box + gap)
        if i:
            c.drawLine(W / 2, top - gap, W / 2, top, line(INK, 20))
            c.drawLine(W / 2, top - gap, W / 2, top, line(accent, 9))
        slide = (1 - ease(k)) * (700 if i % 2 else -700)
        scale = 1.06 + .025 * math.sin(t * 9) if on else 1
        c.save()
        c.translate(W / 2 + slide, top + box / 2)
        c.scale(scale, scale)
        if on:
            rrect(c, -410, -box / 2, 820, box, 36, glow(accent, 34))
        card(c, -410, -box / 2, 820, box, 36, accent if on else WHITE)
        c.drawCircle(-345, 0, 38, fill(INK))
        text(c, str(i + 1), -345, 0, 44, WHITE, anchor="m")
        size, _ = fit(s, 650, 60)
        text(c, s, -285, 0, size, INK)
        c.restore()


def scene_versus(c, v, t, dur, accent):
    mid = (TOP + BOTTOM) / 2
    half = (BOTTOM - TOP - 60) / 2
    second = min(1.1, dur * .33)
    for side, (title, points, color) in enumerate(((v["left_title"], v["left"], RED),
                                                   (v["right_title"], v["right"], 0xFF29D980))):
        k = (t - side * second) / .35
        if k <= 0:
            continue
        y = TOP + side * (half + 60)
        c.save()
        c.translate((1 - pop(k)) * (1100 if side else -1100), 0)
        c.rotate(-1.2 if not side else 1.2, W / 2, y + half / 2)
        card(c, LEFT, y, RIGHT - LEFT, half, 40, WHITE)
        c.save()
        c.clipRRect(skia.RRect.MakeRectXY(skia.Rect.MakeXYWH(LEFT + 4, y + 4, RIGHT - LEFT - 8, half - 8), 36, 36), True)
        c.drawRect(skia.Rect.MakeXYWH(LEFT, y, RIGHT - LEFT, 112), fill(color))
        c.restore()
        text(c, title.upper(), LEFT + 45, y + 60, 74, WHITE, stroke=12)
        for i, p in enumerate(points):
            pk = (t - side * second - .25 - i * .15) / .25
            if pk <= 0:
                continue
            py = y + 165 + i * (half - 130) / max(2, len(points))
            with popped(c, LEFT + 72, py, pk):
                mark = line(color, 14)
                if side:
                    c.drawLine(LEFT + 50, py, LEFT + 66, py + 18, mark)
                    c.drawLine(LEFT + 66, py + 18, LEFT + 96, py - 20, mark)
                else:
                    c.drawLine(LEFT + 52, py - 20, LEFT + 92, py + 20, mark)
                    c.drawLine(LEFT + 52, py + 20, LEFT + 92, py - 20, mark)
            size, _ = fit(p, RIGHT - LEFT - 170, 56, BOLD)
            text(c, p, LEFT + 125, py, size, INK, BOLD)
        c.restore()
    k = (t - second) / .3
    if k > 0:
        with popped(c, W / 2, mid, k, -8):
            c.drawCircle(W / 2, mid, 62, fill(INK))
            c.drawCircle(W / 2, mid, 52, fill(YELLOW))
            text(c, "VS", W / 2, mid, 54, INK, anchor="m")


KEYWORDS = {"def", "return", "if", "else", "elif", "for", "in", "not", "and", "or", "async", "await", "class", "import",
            "from", "raise", "try", "except", "with", "while", "True", "False", "None", "break", "const", "yield",
            "assert"}


def scene_code(c, v, t, dur, accent):
    lines = v["lines"]
    size, _ = fit("x" * max(len(x) for x in lines), RIGHT - LEFT - 90, 54, MONO, floor=34)
    step = min(size * 1.75, (BOTTOM - TOP - 150) / len(lines))
    height = 120 + step * len(lines) + 30
    y = (TOP + BOTTOM) / 2 - height / 2
    total = sum(len(x) for x in lines)
    shown = int(total * clamp(t / min(1.4, dur * .45)))
    done = shown >= total
    with popped(c, W / 2, y + height / 2, t / .3, 0):
        rrect(c, LEFT, y, RIGHT - LEFT, height, 34, glow(alpha(accent, .8), 40))
        card(c, LEFT, y, RIGHT - LEFT, height, 34, 0xFF0D1120, accent)
        for i, col in enumerate((0xFFFF5F56, 0xFFFFBD2E, 0xFF27C93F)):
            c.drawCircle(LEFT + 52 + i * 46, y + 54, 15, fill(col))
        text(c, v.get("file") or "", RIGHT - 45, y + 54, 36, 0xFF93A0BC, MONO, "r")
        for i, s in enumerate(lines):
            ly = y + 120 + step * (i + .4)
            hot = done and i == v.get("highlight")
            if hot:
                grow = 5 * math.sin(t * 9)
                rrect(c, LEFT + 20 - grow, ly - step * .45 - grow, RIGHT - LEFT - 40 + 2 * grow, step * .9 + 2 * grow, 16, fill(YELLOW))
            part, shown = s[:max(0, shown)], shown - len(s)
            x, f = LEFT + 40, font(size, MONO)
            for token in re.findall(r"#.*|\"[^\"]*\"?|'[^']*'?|\w+|\s+|.", part):
                color = 0xFFF2F5FF
                if token.startswith("#"):
                    color = 0xFF93A0BC
                elif token[0] in "\"'":
                    color = 0xFF7DF0A6
                elif token in KEYWORDS:
                    color = 0xFFFF7AC6
                text(c, token, x, ly, size, INK if hot else color, MONO)
                x += f.measureText(token)


def scene_chat(c, v, t, dur, accent):
    messages = v["messages"]
    prepared = []
    for m in messages:
        size, lines = fit(m["text"], 640, 56, BOLD, max_lines=3, floor=40)
        prepared.append((m["from"], size, lines, 62 + len(lines) * size * 1.25))
    gap = 60
    y = (TOP + BOTTOM) / 2 - (sum(p[3] for p in prepared) + gap * (len(prepared) - 1)) / 2
    every = min(.9, dur * .7 / len(prepared))
    for i, (who, size, lines, h) in enumerate(prepared):
        k = (t - i * every) / .3
        if k > 0:
            agent = who == "agent"
            w = max(font(size, BOLD).measureText(s) for s in lines) + 90
            x = LEFT if agent else RIGHT - w
            with popped(c, x if agent else x + w, y + h, k):
                card(c, x, y, w, h, 46, 0xFF1C2238 if agent else WHITE, accent if agent else INK)
                tail = skia.Path()
                tx, d = (x + 40, -1) if agent else (x + w - 40, 1)
                tail.moveTo(tx - 22, y + h - 3)
                tail.lineTo(tx + d * 40, y + h + 38)
                tail.lineTo(tx + 26, y + h - 3)
                c.drawPath(tail, fill(0xFF1C2238 if agent else WHITE))
                for j, s in enumerate(lines):
                    text(c, s, x + 45, y + 31 + size * (.62 + j * 1.25), size, WHITE if agent else INK, BOLD)
        y += h + gap


SCENES = {"title": scene_title, "stat": scene_stat, "bars": scene_bars, "flow": scene_flow, "versus": scene_versus,
          "code": scene_code, "chat": scene_chat}


def caption_groups(timeline: list[dict]) -> list[list[dict]]:
    """Up to three words at a time, broken at punctuation."""
    groups = []
    for scene in timeline:
        cur = []
        for w in scene["words"]:
            if cur and len(" ".join(x["word"] for x in cur + [w])) > 17:
                groups.append(cur)
                cur = []
            cur.append(w)
            if len(cur) == 3 or w["word"][-1] in ".,!?:":
                groups.append(cur)
                cur = []
        if cur:
            groups.append(cur)
    return groups


def draw_caption(c, group, t):
    words = [w["word"].upper().strip(".,:") for w in group]
    size, _ = fit(" ".join(words), 960 - 38 * len(words), 112, floor=56)
    f = font(size)
    space = f.measureText(" ") + 26
    x = W / 2 - (sum(f.measureText(w) for w in words) + space * (len(words) - 1)) / 2
    with popped(c, W / 2, CAPTION_Y, .55 + (t - group[0]["start"]) / .22, 0):
        for n, (w, s) in enumerate(zip(group, words)):
            width = f.measureText(s)
            until = group[n + 1]["start"] if n + 1 < len(group) else 1e9
            now = w["start"] <= t < until
            if now:
                hit = 1 + .16 * math.exp(-(t - w["start"]) * 12)
                c.save()
                c.translate(x + width / 2, CAPTION_Y)
                c.rotate(-2)
                c.scale(hit, hit)
                rrect(c, -width / 2 - 16, -size * .56, width + 32, size * 1.12, 22, fill(YELLOW))
                rrect(c, -width / 2 - 16, -size * .56, width + 32, size * 1.12, 22, line(INK, 8))
                text(c, s, 0, 0, size, INK, anchor="m")
                c.restore()
            else:
                text(c, s, x, CAPTION_Y, size, WHITE, stroke=size * .19)
            x += width + space


def scene_look(scene: dict, i: int, offset: int):
    mood = scene.get("mood") or DEFAULT_MOODS[scene["visual"]["type"]]
    if mood == "broken":
        return BAD_LOOK, mood
    if scene["visual"]["type"] == "stat":
        return GOOD_LOOK, mood
    return LOOKS[(i + offset) % len(LOOKS)], mood


def draw_world(c, script, timeline, t, i, loud, offset):
    s, scene = timeline[i], script["scenes"][i]
    look, mood = scene_look(scene, i, offset)
    # The hook starts fully drawn: the first frame is what a viewer decides on, and it hides the loop.
    local = t - s["start"] + (.8 if i == 0 else 0)
    dur = s["end"] - s["start"]
    beat = math.exp(-((t * sound.BPM / 60) % 1) * 5)
    entry = t - s["start"]
    zoom = 1 + .035 * clamp(local / max(dur, 1)) + .14 * math.exp(-entry * 9) * (i > 0) + .008 * beat
    shake = 16 * math.exp(-entry * 6) if mood in ("broken", "shocked") else 0
    c.save()
    c.translate(W / 2 + shake * math.sin(t * 83), H * .45 + shake * math.cos(t * 97))
    c.scale(zoom, zoom)
    c.translate(-W / 2, -H * .45)
    background(c, look, t, beat, rays=scene["visual"]["type"] in ("title", "stat"))
    robot.draw(c, 480, ROBOT_Y, 1.08 + .02 * beat, mood, local, loud, look[3])
    SCENES[scene["visual"]["type"]](c, scene["visual"], local, dur, look[3])
    c.restore()


def glitch(img: np.ndarray, t: float) -> np.ndarray:
    """Split the colors and tear a few rows, for moments when something breaks."""
    rng = random.Random(int(t * FPS))
    out = img.copy()
    shift = rng.randint(10, 34)
    out[..., 0] = np.roll(img[..., 0], shift, 1)
    out[..., 2] = np.roll(img[..., 2], -shift, 1)
    for _ in range(7):
        y, h = rng.randrange(H - 120), rng.randint(12, 110)
        out[y:y + h] = np.roll(out[y:y + h], rng.randint(-130, 130), 1)
    return out


def frame(script, timeline, groups, t, total, offset=0, loud=0.0, surface=None) -> np.ndarray:
    """One RGBA frame."""
    surface = surface or skia.Surface(W, H)
    c = surface.getCanvas()
    i = next((n for n, s in enumerate(timeline) if t < s["end"]), len(timeline) - 1)
    entry = t - timeline[i]["start"]
    draw_world(c, script, timeline, t, i, loud, offset)
    if i and entry < .13:  # whip in from alternating sides over a flash
        flash = 1 - entry / .13
        c.drawPaint(fill(alpha(WHITE, .75 * flash)))
    group = next((g for n, g in enumerate(groups)
                  if g[0]["start"] <= t < (groups[n + 1][0]["start"] if n + 1 < len(groups) else total)), None)
    if group:
        draw_caption(c, group, t)
    c.drawRect(skia.Rect.MakeXYWH(0, 0, W, 16), fill(0x55000000))
    c.drawRect(skia.Rect.MakeXYWH(0, 0, W * t / total, 16), fill(YELLOW))
    img = surface.toarray(colorType=skia.kRGBA_8888_ColorType)
    mood = scene_look(script["scenes"][i], i, offset)[1]
    if mood == "broken" and (entry < .22 or .9 < entry % 1.6 < 1.0) and not (i == 0 and entry < .05):
        img = glitch(img, t)
    return img


def loudness(speech: np.ndarray) -> np.ndarray:
    """Mouth opening for each video frame."""
    hop = voice.RATE // FPS
    n = len(speech) // hop + 2
    padded = np.pad(speech, (0, n * hop - len(speech)))
    rms = np.sqrt((padded.reshape(n, hop) ** 2).mean(1))
    return np.clip(rms / (np.percentile(rms, 95) + 1e-6), 0, 1)


def render(script: dict, out: Path, offset: int = 0, recording: Path | None = None) -> float:
    """Make the MP4 and return its length in seconds."""
    import imageio_ffmpeg
    out.parent.mkdir(parents=True, exist_ok=True)
    speech, timeline = voice.speak(script["scenes"], recording)
    total = len(speech) / voice.RATE
    wav = out.with_suffix(".wav")
    moods = [scene_look(s, i, offset)[1] for i, s in enumerate(script["scenes"])]
    with wave.open(str(wav), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(voice.RATE)
        w.writeframes((sound.mix(speech, script["scenes"], timeline, moods) * 32767).astype("<i2").tobytes())
    groups, loud = caption_groups(timeline), loudness(speech)
    surface = skia.Surface(W, H)
    log = out.with_suffix(".log")
    with open(log, "w", encoding="utf-8") as err:
        p = subprocess.Popen([
            imageio_ffmpeg.get_ffmpeg_exe(), "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgba",
            "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-", "-i", str(wav), "-c:v", "libx264", "-preset", "veryfast",
            "-crf", "20", "-pix_fmt", "yuv420p", "-af", "loudnorm=I=-14:TP=-1.5:LRA=11", "-ar", "48000", "-c:a", "aac",
            "-b:a", "192k", "-movflags", "+faststart", "-shortest", str(out)], stdin=subprocess.PIPE, stderr=err)
        try:
            for n in range(round(total * FPS)):
                p.stdin.write(frame(script, timeline, groups, n / FPS, total, offset, float(loud[n]), surface).tobytes())
            p.stdin.close()
        except BrokenPipeError:
            pass
        code = p.wait()
    if code:
        raise RuntimeError(f"FFmpeg failed: {log.read_text(encoding='utf-8')[-500:]}")
    wav.unlink()
    log.unlink()
    return total


def seconds(path: Path) -> float:
    import imageio_ffmpeg
    r = subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), "-i", str(path)], capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    h, m, s = re.search(r"Duration: (\d+):(\d+):([\d.]+)", r.stderr).groups()
    return int(h) * 3600 + int(m) * 60 + float(s)


def verify(path: Path, expected: float) -> list[str]:
    """Check the finished file by decoding it, not by trusting the encoder."""
    import imageio_ffmpeg
    r = subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), "-i", str(path), "-af", "volumedetect", "-f", "null", "-"],
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    problems = []
    if f"{W}x{H}" not in r.stderr:
        problems.append("wrong frame size")
    if "Audio:" not in r.stderr:
        problems.append("no audio")
    m = re.search(r"mean_volume: (-?[\d.]+) dB", r.stderr)
    if not m or float(m[1]) < -35:
        problems.append("audio is silent or too quiet")
    m = re.search(r"Duration: (\d+):(\d+):([\d.]+)", r.stderr)
    length = int(m[1]) * 3600 + int(m[2]) * 60 + float(m[3]) if m else 0
    if abs(length - expected) > .6:
        problems.append(f"length is {length:.1f}s, expected {expected:.1f}s")
    if not 8 <= length <= 60:
        problems.append(f"length {length:.1f}s is outside 8 to 60 seconds")
    return problems
