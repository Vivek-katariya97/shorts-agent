"""Music and sound effects made from maths, so there is no licence and no copyright claim to worry about."""
from functools import lru_cache

import numpy as np

RATE = 24000
BPM = 124


def axis(seconds):
    return np.arange(int(seconds * RATE)) / RATE


def noise(n, seed=1):
    return np.random.default_rng(seed).uniform(-1, 1, n)


def smooth(x, k):
    return np.convolve(x, np.ones(k) / k, "same")


def tone(freq, seconds, decay):
    t = axis(seconds)
    return np.sin(2 * np.pi * freq * t) * np.exp(-t * decay)


def saw(freq, seconds, decay, cut):
    t = axis(seconds)
    return smooth(2 * ((t * freq) % 1) - 1, cut) * np.exp(-t * decay)


@lru_cache(None)
def effect(name):
    if name == "whoosh":
        t = axis(.34)
        n = noise(len(t))
        shape = np.sin(np.pi * np.clip(t / .34, 0, 1)) ** 2
        k = np.clip(t / .34, 0, 1)
        return (smooth(n, 24) * (1 - k) + (n - smooth(n, 5)) * k * .5) * shape * .9
    if name == "boom":
        t = axis(.7)
        return np.sin(2 * np.pi * (42 * t + 14 * (1 - np.exp(-t * 14)))) * np.exp(-t * 5) * .9
    if name == "glitch":
        t = axis(.28)
        steps = np.repeat(np.random.default_rng(3).uniform(120, 1900, 14), len(t) // 14 + 1)[:len(t)]
        return np.sign(np.sin(2 * np.pi * np.cumsum(steps) / RATE)) * np.exp(-t * 6) * .28
    if name == "ding":
        return sum(tone(f, .9, 5) * a for f, a in ((1047, .3), (1319, .24), (1568, .22), (2093, .14)))
    if name == "pop":
        t = axis(.09)
        return np.sin(2 * np.pi * (420 * t + 3200 * t * t)) * np.exp(-t * 38) * .45
    if name == "key":
        n = noise(int(.022 * RATE), 5)
        return (n - smooth(n, 7)) * np.exp(-axis(.022) * 190) * .30
    raise KeyError(name)


def add(track, sample, at, gain=1.0):
    i = int(at * RATE)
    if 0 <= i < len(track):
        part = sample[:len(track) - i]
        track[i:i + len(part)] += part * gain


def music(n_samples):
    """A simple four-bar minor loop: kick, clap, hats, bass and a plucked arpeggio."""
    seconds = n_samples / RATE
    out = np.zeros(n_samples)
    beat = 60 / BPM
    t = axis(.24)
    kick = np.sin(2 * np.pi * (48 * t + 9 * (1 - np.exp(-t * 28)))) * np.exp(-t * 13)
    clap_n = noise(int(.16 * RATE), 7)
    clap = (clap_n - smooth(clap_n, 9)) * np.exp(-axis(.16) * 26) * .5
    hat_n = noise(int(.05 * RATE), 8)
    hat = (hat_n - smooth(hat_n, 3)) * np.exp(-axis(.05) * 80) * .30
    roots = [110.0, 87.31, 130.81, 98.0]              # A, F, C, G
    chords = [(0, 3, 7, 12), (0, 4, 7, 12), (0, 4, 7, 12), (0, 4, 7, 12)]
    for n in range(int(seconds / beat) + 1):
        at, bar = n * beat, (n // 4) % 4
        add(out, kick, at, .9)
        if n % 2:
            add(out, clap, at)
        for h in (.5, .75):
            add(out, hat, at + h * beat, 1 if h == .5 else .5)
        for h in (0, .5):
            add(out, saw(roots[bar] / 2, beat * .45, 7, 28), at + h * beat, .55)
        for q in range(4):
            f = roots[bar] * 4 * 2 ** (chords[bar][(q + n) % 4] / 12)
            add(out, saw(f, .22, 15, 9), at + q * beat / 4, .20)
    return out


def sneaky(n_samples):
    """Tiptoeing plucked bass and finger snaps, for comedy."""
    out = np.zeros(n_samples)
    beat = 60 / 112
    snap_n = noise(int(.07 * RATE), 11)
    snap = (snap_n - smooth(snap_n, 5)) * np.exp(-axis(.07) * 60) * .5
    line = [0, None, 3, None, 5, 6, 5, 3, 0, None, 3, None, -2, None, -1, None]
    for k in range(int(n_samples / RATE / (beat / 2)) + 1):
        step = line[k % len(line)]
        if step is not None:
            f = 82.4 * 2 ** (step / 12)
            add(out, tone(f, .30, 11) + .45 * tone(2 * f, .30, 16) + .18 * tone(3 * f, .30, 24), k * beat / 2, 1.0)
            if k % 4 == 0:
                add(out, saw(f * 4, .12, 30, 7), k * beat / 2, .16)
        if k % 4 == 2:
            add(out, snap, k * beat / 2, .8)
    return out


def mix(speech, scenes, timeline, moods):
    """Speech on top, music pulled down whenever the voice is speaking, effects on cuts and reveals."""
    n = len(speech)
    speech = speech / (np.abs(speech).max() + 1e-6)
    speech = np.tanh(speech * 1.7) * .72              # light compression, so quiet words stay clear
    envelope = np.abs(speech)
    envelope = smooth(envelope, int(.18 * RATE))
    duck = 1 - .62 * np.clip(envelope / (.35 * envelope.max() + 1e-6), 0, 1)
    fx = np.zeros(n)
    add(fx, effect("boom"), 0, .8)
    for i, (scene, s, mood) in enumerate(zip(scenes, timeline, moods)):
        v, start, dur = scene["visual"], s["start"], s["end"] - s["start"]
        if i:
            add(fx, effect("whoosh"), start - .17, .55)
            add(fx, effect("boom"), start, .35)
        if mood == "broken":
            add(fx, effect("glitch"), start + (.05 if i else .1), .5)
        kind = v["type"]
        if kind == "code":
            typing = min(1.4, dur * .45)
            for k in range(int(typing / .055)):
                add(fx, effect("key"), start + k * .055, .5 + .3 * (k % 3 == 0))
        elif kind == "stat" and v["to"] > v["from"]:
            add(fx, effect("ding"), start + .15 + min(1.1, dur * .5), .55)
        elif kind == "flow":
            for k in range(len(v["steps"])):
                add(fx, effect("pop"), start + k * .13, .55)
        elif kind == "chat":
            for k in range(len(v["messages"])):
                add(fx, effect("pop"), start + k * min(.9, dur * .7 / len(v["messages"])), .7)
        elif kind == "versus":
            add(fx, effect("whoosh"), start + min(1.1, dur * .33) - .1, .4)
    bed = music(n)
    out = speech + bed / (np.abs(bed).max() + 1e-6) * .26 * duck + fx * .5
    return np.clip(out / max(1.0, np.abs(out).max()), -1, 1)
