"""Bolt, the channel's robot. Drawn in code, so it is original and can react to the script."""
import math

import skia

MOODS = ("happy", "thinking", "shocked", "broken", "angry", "cool", "talking")
INK = 0xFF10131C


def fill(color, **k):
    return skia.Paint(AntiAlias=True, Color=color, **k)


def line(color, width):
    return skia.Paint(AntiAlias=True, Color=color, Style=skia.Paint.kStroke_Style, StrokeWidth=width,
                      StrokeCap=skia.Paint.kRound_Cap, StrokeJoin=skia.Paint.kRound_Join)


def glow(color, size):
    return fill(color, MaskFilter=skia.MaskFilter.MakeBlur(skia.kNormal_BlurStyle, size))


def rrect(c, x, y, w, h, r, paint):
    c.drawRoundRect(skia.Rect.MakeXYWH(x, y, w, h), r, r, paint)


def outlined(c, x, y, w, h, r, color):
    rrect(c, x, y, w, h, r, fill(color))
    rrect(c, x, y, w, h, r, line(INK, 9))


def arc(c, x, y, w, h, start, sweep, paint):
    c.drawArc(skia.Rect.MakeXYWH(x, y, w, h), start, sweep, False, paint)


def draw(c, cx, cy, scale, mood, t, loud, accent):
    """Draw centered on (cx, cy). loud is 0 to 1 and moves the mouth. t is seconds since the mood began."""
    broken = mood == "broken"
    bob = math.sin(t * 5) * 9
    tilt = {"thinking": 7, "broken": 12, "cool": -5}.get(mood, 0) + math.sin(t * 2.6) * 3
    if mood == "shocked":
        bob -= 60 * math.exp(-t * 5) * abs(math.cos(t * 12))
    if mood == "angry" or (broken and t % 1.1 < .25):
        cx += math.sin(t * 70) * 7
    eye = 0xFFFF4D5E if mood in ("broken", "angry") else accent
    c.save()
    c.translate(cx, cy + bob)
    c.scale(scale, scale)
    c.drawOval(skia.Rect.MakeXYWH(-150, 245 - bob / scale, 300, 40), glow(0x77000000, 14))

    # Arms: the pose carries the mood from a distance.
    swing = math.sin(t * 7) * 12
    left, right = {
        "happy": ((-215, -70 + swing), (215, -70 - swing)), "shocked": ((-200, -40), (200, -40)),
        "thinking": ((-190, 190), (95, 78)), "angry": ((-165, 195), (165, 195)),
        "broken": ((-200, 225 + swing), (190, 235)), "cool": ((-190, 185), (205, 10 + swing)),
    }.get(mood, ((-200, 150 + swing * 2), (200, 90 - swing * 2)))
    for hand, side in ((left, -1), (right, 1)):
        path = skia.Path()
        path.moveTo(side * 105, 130)
        path.quadTo(side * 190, 150, *hand)
        c.drawPath(path, line(INK, 40))
        c.drawPath(path, line(0xFFB9C4DA, 24))
        c.drawCircle(*hand, 30, fill(0xFFFFFFFF))
        c.drawCircle(*hand, 30, line(INK, 9))

    outlined(c, -110, 95, 220, 160, 50, 0xFFDCE4F2)
    c.drawCircle(0, 175, 30, glow(eye, 14))
    c.drawCircle(0, 175, 22, fill(eye))

    c.rotate(tilt)
    c.drawLine(0, -150, 0, -205, line(INK, 14))
    bulb = 0xFFFF4D5E if broken else accent
    on = .5 + .5 * math.sin(t * (22 if broken else 6))
    c.drawCircle(0, -215, 24 + 22 * on, glow(bulb, 18))
    c.drawCircle(0, -215, 22, fill(bulb))
    c.drawCircle(0, -215, 22, line(INK, 8))
    for side in (-1, 1):
        outlined(c, side * 190 - 24, -60, 48, 95, 20, bulb)
    outlined(c, -180, -150, 360, 255, 80, 0xFFF4F7FC)
    rrect(c, -160, -138, 320, 60, 40, fill(0x66FFFFFF))
    rrect(c, -145, -112, 290, 180, 56, fill(0xFF141926))

    blink = t % 2.7 < .12 and mood not in ("broken", "shocked", "cool")
    for side in (-1, 1):
        x, y = side * 66, -38
        if mood == "thinking":
            x, y = x + 14, y - 14
        if blink:
            c.drawLine(x - 26, y, x + 26, y, line(eye, 12))
        elif broken:
            for soft in (glow(eye, 10), None):
                p = soft or line(eye, 14)
                if soft:
                    p.setStyle(skia.Paint.kStroke_Style)
                    p.setStrokeWidth(18)
                c.drawLine(x - 24, y - 24, x + 24, y + 24, p)
                c.drawLine(x - 24, y + 24, x + 24, y - 24, p)
        elif mood == "happy":
            arc(c, x - 32, y - 20, 64, 60, 180, 180, line(eye, 16))
        elif mood == "cool":
            pass
        else:
            r = 40 if mood == "shocked" else 30
            c.drawCircle(x, y, r + 5, glow(eye, 14))
            c.drawCircle(x, y, r, fill(eye))
            c.drawCircle(x + 9, y - 10, 9, fill(0xFFFFFFFF))
            if mood == "angry":
                c.drawLine(x - side * 38, y - 12, x + side * 38, y - 46, line(0xFF141926, 30))
                c.drawLine(x - side * 38, y - 18, x + side * 36, y - 50, line(eye, 11))
    if mood == "cool":
        drop = 90 * max(0, 1 - t * 4)
        rrect(c, -128, -78 - drop, 114, 66, 20, fill(INK))
        rrect(c, 14, -78 - drop, 114, 66, 20, fill(INK))
        rrect(c, -128, -78 - drop, 256, 16, 8, fill(INK))
        c.drawLine(-108, -30 - drop, -78, -62 - drop, line(0xCCFFFFFF, 9))
        c.drawLine(34, -30 - drop, 64, -62 - drop, line(0xCCFFFFFF, 9))
        rrect(c, -128, -78 - drop, 114, 66, 20, line(eye, 5))
        rrect(c, 14, -78 - drop, 114, 66, 20, line(eye, 5))
    mouth = 8 + 30 * loud
    if mood in ("broken", "angry") and loud < .15:
        arc(c, -34, 22, 68, 40, 200, 140, line(eye, 10))
    elif loud < .15:
        arc(c, -36, 0, 72, 42, 20, 140, line(eye, 10))
    else:
        rrect(c, -36, 34 - mouth / 2, 72, mouth, min(16, mouth / 2), fill(eye))

    if broken:
        for i in range(7):  # sparks
            life = (t * 1.7 + i * .37) % 1
            a = i * 2.4
            c.drawCircle(150 + math.cos(a) * 130 * life, -120 + math.sin(a) * 110 * life + 90 * life * life,
                         10 * (1 - life), fill(0xFFFFE14D))
        for i in range(3):  # smoke
            life = (t * .6 + i / 3) % 1
            c.drawCircle(-60 + i * 50 + 25 * math.sin(t * 2 + i), -170 - 170 * life, 24 + 45 * life,
                         glow(skia.Color(200, 205, 220, int(110 * (1 - life))), 16))
    c.restore()
