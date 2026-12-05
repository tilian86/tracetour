#!/usr/bin/env python3
"""
Schneidet den Krimi-Trailer für die Startseite („Kostenlos reinhören“) aus dem Prolog.
Keine neue Vertonung: ausgewählte Sätze werden an den Sprechpausen geschnitten und weich überblendet.
Aufruf im Repo-Stamm:  python3 tools/teaser_krimi.py   → audio/teaser_krimi.mp3 + audio/en/teaser_krimi.mp3
Die Zeiten unten sind ungefähre Satzgrenzen (Sekunden im Prolog, aus einer Whisper-Abschrift); die genaue
Schnittstelle sucht das Skript selbst in der Pause. Wird der Prolog neu vertont: Zeiten neu bestimmen,
Ergebnis per Abschrift prüfen, Datei in MEDIA_REFRESH (sw.js) eintragen, CORE_CACHE hochzählen.
EN: Pausen werden am sauberen Original (audio_roh/, nur am Mac) gesucht, geschnitten wird die Fassung mit Atmo.
"""
import subprocess, os, sys, numpy as np
FF = os.path.expanduser('~/bin/ffmpeg'); SR = 44100; W = 441  # 10 ms
THR = -38.0

def load(f):
    raw = subprocess.run([FF, '-v', 'error', '-i', f, '-ac', '2', '-ar', str(SR), '-f', 's16le', '-'], capture_output=True).stdout
    return np.frombuffer(raw, dtype=np.int16).astype(np.float32).reshape(-1, 2) / 32768

def env(a):
    m = a.mean(1); w = m[: len(m) // W * W].reshape(-1, W)
    return 20 * np.log10(np.sqrt((w ** 2).mean(1)) + 1e-9)

def runs(r, lo, hi, minlen=8):
    """leise Abschnitte (>= 80 ms) zwischen lo und hi (Sekunden) als (start, ende) in Sekunden"""
    out = []; st = None
    i0, i1 = max(0, int(lo * 100)), min(len(r), int(hi * 100))
    for i in range(i0, i1 + 1):
        q = i < i1 and r[i] < THR
        if q and st is None: st = i
        if not q and st is not None:
            if i - st >= minlen: out.append((st / 100, i / 100))
            st = None
    return out

def build(src, pieces, out, detect=None):
    a = load(src); r = env(load(detect) if detect else a); dur = len(a) / SR
    segs = []
    for n, (t0, t1) in enumerate(pieces):
        if t0 <= 0.05:
            start, lead = 0.0, 0.0
        else:
            g = min(runs(r, t0 - 0.9, t0 + 0.3), key=lambda x: abs(x[1] - t0))
            lead = min(0.28, g[1] - g[0] - 0.04); start = g[1] - lead
        g = min(runs(r, t1 - 0.3, min(dur, t1 + 1.3)), key=lambda x: abs(x[0] - t1))
        tail = min(0.5, g[1] - g[0] - 0.05); end = g[0] + tail
        print(f'  Stück {n+1}: Sprache {start+lead:6.2f}–{g[0]:6.2f}  (Vorlauf {lead:.2f}, Nachlauf {tail:.2f}, Pause danach im Original {g[1]-g[0]:.2f})')
        segs.append((a[int(start * SR): int(end * SR)].copy(), lead, tail))
    res = segs[0][0]; prev_tail = segs[0][2]
    for seg, lead, tail in segs[1:]:
        xf = int(min(0.18, lead, prev_tail) * SR)
        t = np.linspace(0, np.pi / 2, xf)[:, None]
        mix = res[-xf:] * np.cos(t) + seg[:xf] * np.sin(t)          # gleich laut überblenden
        res = np.concatenate([res[:-xf], mix, seg[xf:]]); prev_tail = tail
    fo = int(0.35 * SR); res[-fo:] *= np.linspace(1, 0, fo)[:, None]
    pcm = (np.clip(res, -1, 1) * 32767).astype(np.int16).tobytes()
    subprocess.run([FF, '-v', 'error', '-y', '-f', 's16le', '-ar', str(SR), '-ac', '2', '-i', '-', '-codec:a', 'libmp3lame', '-b:a', '112k', out], input=pcm, check=True)
    print(f'  → {out}  {len(res)/SR:.2f} s, Spitze {20*np.log10(np.abs(res).max()):.1f} dB')

print('DE'); build('audio/prologue.mp3', [(0.0, 3.92), (21.60, 31.58), (42.98, 45.38), (51.58, 61.98), (69.88, 79.62)], 'audio/teaser_krimi.mp3')
print('EN'); build('audio/en/prologue.mp3', [(0.0, 2.74), (18.76, 29.42), (39.82, 42.20), (47.52, 58.00), (65.60, 76.12)], 'audio/en/teaser_krimi.mp3', detect='audio_roh/en/prologue.mp3')
