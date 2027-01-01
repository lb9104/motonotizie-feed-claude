#!/usr/bin/env python3
"""Compone la musica del podcast, stile telegiornale: brano originale, nessuna licenza di terzi.

Uso:  python3 rassegna/podcast/musica/componi.py   (serve numpy e ffmpeg; gira solo se si cambia la musica)
Scrive sigla.flac (4 s, apertura), base.flac (16 s, si ripete senza stacchi), finale.flac (chiusura).
120 battiti al minuto, la minore: un battito dura mezzo secondo e tutto cade su quella griglia.
"""
import os, subprocess
import numpy as np

HZ, B = 44100, 0.5
QUI = os.path.dirname(os.path.abspath(__file__))
rng = np.random.default_rng(7)
hz = lambda n: 440 * 2 ** ((n - 69) / 12)


def metti(x, t, s, g=1.0, giro=False):
    i = int(t * HZ)
    if giro:  # la coda rientra dall'inizio: la ripetizione non si sente
        x[(i + np.arange(len(s))) % len(x)] += g * s if len(s) <= len(x) else 0
    else:
        s = s[:max(0, len(x) - i)]
        x[i:i + len(s)] += g * s


def passa(s, taglio):
    f = np.fft.rfftfreq(len(s), 1 / HZ)
    return np.fft.irfft(np.fft.rfft(s) / (1 + (f / taglio) ** 4), len(s))


def tempo(d):
    return np.arange(int(d * HZ)) / HZ


def pizzico(n, d=0.35):
    t = tempo(d)
    s = sum(np.sin(2 * np.pi * hz(n) * k * t) * np.exp(-t * (9 + 6 * k)) / k for k in range(1, 7))
    return s * np.minimum(1, t / 0.003)


def archi(note, d, attacco=0.25, coda=0.5, taglio=1800):
    t = tempo(d + coda)
    s = np.zeros_like(t)
    for n in note:
        for c in (-0.07, 0.0, 0.06):
            f, v = hz(n + c), 0.004 * np.sin(2 * np.pi * 5.1 * t + n)
            s += sum(np.sin(2 * np.pi * f * k * t + v * k * 6 + n * k) / k for k in range(1, 9))
    return passa(s / (3 * len(note)), taglio) * np.minimum(1, t / attacco) * np.clip((d + coda - t) / coda, 0, 1)


def ottoni(note, d):
    t = tempo(d + 0.25)
    s = np.zeros_like(t)
    for n in note:
        for c in (-0.04, 0.05):
            s += sum(np.sin(2 * np.pi * hz(n + c) * k * t) * (1 - np.exp(-t * 60 / k)) / k ** 0.9 for k in range(1, 12))
    return passa(s / (2 * len(note)), 3200) * np.minimum(1, t / 0.012) * np.exp(-t * 0.9) * np.clip((d + 0.25 - t) / 0.25, 0, 1)


def timpano(n=33, d=1.4):
    t = tempo(d)
    f = hz(n) * (1 + 0.5 * np.exp(-t * 28))
    return np.sin(2 * np.pi * np.cumsum(f) / HZ) * np.exp(-t * 3.6) + 0.25 * passa(rng.normal(size=len(t)), 900) * np.exp(-t * 45)


def ticchio(d=0.05):
    t = tempo(d)
    r = rng.normal(size=len(t))
    return (r - passa(r, 6000)) * np.exp(-t * 110)


ACCORDI = [(45, (57, 60, 64)), (41, (57, 60, 65)), (48, (55, 60, 64)), (43, (55, 59, 62))]  # la m, fa, do, sol


def base():
    x = np.zeros(int(16 * HZ))
    for a, (b, acc) in enumerate(ACCORDI):
        t0 = a * 4
        metti(x, t0, archi(acc, 3.8), 0.30, True)
        giro = [acc[0] + 12, acc[2] + 12, acc[1] + 12, acc[2] + 12]
        for i in range(32):  # sedicesimi: il "battere della telescrivente"
            metti(x, t0 + i * B / 4, pizzico(giro[i % 4]), 0.26 if i % 4 == 0 else 0.15, True)
        for i in range(8):
            metti(x, t0 + i * B, pizzico(b, 0.45), 0.42, True)
            metti(x, t0 + i * B + B / 2, ticchio(), 0.20, True)
        metti(x, t0, timpano(b - 12), 0.35, True)
    return x


def sigla():
    x = np.zeros(int(4 * HZ))
    for t, d, acc in ((0, .4, (57, 64, 69, 72)), (.75, .15, (57, 64, 69, 72)), (1, .8, (60, 65, 69, 77)),
                      (2, .4, (60, 64, 67, 76)), (2.75, .15, (59, 62, 67, 74)), (3, .75, (59, 62, 67, 79))):
        metti(x, t, ottoni(acc, d), 0.55)
    for t, n in ((0, 33), (.75, 33), (1, 29), (2, 36), (2.75, 31), (3, 31), (3.5, 31), (3.75, 31)):
        metti(x, t, timpano(n), 0.6)
    for i in range(32):
        metti(x, i * B / 4, pizzico((69, 76, 72, 76)[i % 4] + (0 if i < 16 else -2 if i % 4 == 3 else 0)), 0.22)
        metti(x, i * B / 4, ticchio(), 0.10)
    return x


def finale():
    x = np.zeros(int(4.5 * HZ))
    for t, d, acc in ((0, .15, (55, 62, 67, 71)), (.25, .15, (55, 62, 67, 71)), (.5, 1.6, (57, 64, 69, 73, 76))):
        metti(x, t, ottoni(acc, d), 0.55)
    metti(x, .5, archi((57, 61, 64, 69), 1.6, 0.05, 2.2), 0.35)
    for t, n in ((0, 31), (.25, 31), (.5, 33)):
        metti(x, t, timpano(n, 2.5), 0.7)
    return x


if __name__ == "__main__":
    for nome, s in (("sigla", sigla()), ("base", base()), ("finale", finale())):
        s = s / np.abs(s).max() * 0.7
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "f32le", "-ar", str(HZ), "-ac", "1", "-i", "-",
                        "-sample_fmt", "s16", os.path.join(QUI, nome + ".flac")],
                       input=s.astype("<f4").tobytes(), check=True)
