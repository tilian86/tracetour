#!/usr/bin/env python3
"""
Baut den Krimi-Trailer für die Startseite („Kostenlos reinhören“): audio/trailer_krimi.mp3 + audio/en/trailer_krimi.mp3

Keine neue Vertonung. Der Trailer wird aus vorhandenen Aufnahmen geschnitten – im Wechsel der drei Stimmen
der Tour (Erzähler aus dem Prolog, Stadtführer aus fact_0, Heinrich aus diary_0/diary_6). Darunter liegt ein
Spannungsbett, das dieses Skript selbst errechnet (dunkler Klangteppich, Uhrenticken, tiefer Puls, Schlussakzent) –
also ohne ElevenLabs, ohne Kosten, ohne Lizenzfrage.

Aufruf im Repo-Stamm (am Mac, braucht audio_roh/ für die sauberen Originale ohne Atmo):
    python3 tools/trailer_krimi.py [Ordner für Kontrollbilder/Einzelspuren]

Die Zeiten unten sind ungefähre Satzgrenzen (Sekunden in der Quelldatei, aus einer Whisper-Abschrift); die genaue
Schnittstelle sucht das Skript selbst in der Sprechpause. Achtung: Whisper setzt Satzenden manchmal zu früh
(„Wissenschaftsgeschichte“ wurde so einmal abgeschnitten) – meldet das Skript „sehr kurze Pause“, Zeit nachbessern. Werden Quellaufnahmen neu vertont: Zeiten neu bestimmen,
Ergebnis per Abschrift prüfen, Datei umbenennen oder in MEDIA_REFRESH (sw.js) eintragen, CORE_CACHE hochzählen.
"""
import os, subprocess, sys
import numpy as np
from scipy.signal import butter, fftconvolve, sosfilt

FF = os.path.expanduser('~/bin/ffmpeg')
SR = 44100
W = 441                  # 10 ms
THR = -40.0              # darunter gilt ein 10-ms-Fenster als Pause (dBFS)
SPRACHE = -20.0          # Zielpegel der Sprache (dBFS, Mittel über die gesprochenen Fenster)
BETT_PAUSE = -31.0       # Pegel des Klangteppichs in Sprechpausen (dBFS) …
BETT_SPRACHE = -37.5     # … und unter der Sprache (wird weich abgesenkt)
ZIEL_LUFS = -15.5        # so laut wie die Tübi-Hörprobe (audio/kinder/prolog.mp3)
START = 1.25             # Sekunden Bett allein vor dem ersten Wort
NACHKLANG = 3.2          # Sekunden nach dem Schlussakzent

# (Quelle, von, bis, Pause danach in Sekunden) – Quelle ohne Ordner/Endung
TRAILER = {
    'de': [('prologue', 0.00, 3.92, 0.55),      # Erzähler: Tübingen im November des Jahres 1869.
           ('fact_0', 41.86, 49.42, 0.50),      # Stadtführer: Genau hier in der ehemaligen Schlossküche gelang 1869 …
           ('diary_0', 7.10, 16.64, 0.55),      # Heinrich: Drei Jahre Forschung … Das Ministerium will meine Formel für Waffen.
           ('prologue', 51.58, 53.76, 0.40),    # Erzähler: Heinrich hat vielleicht eine Stunde Vorsprung.
           ('diary_6', 19.24, 23.42, 0.60),     # Heinrich: Wie viel Zeit bleibt mir noch? Die Gendarmen können nicht weit sein.
           ('prologue', 69.88, 77.90, 0.75),    # Erzähler: Unterwegs versteckt er … seine Spur findet.
           ('prologue', 78.40, 79.62, 0.0)],    # Erzähler: Dieser Jemand bist du.
    'en': [('prologue', 0.00, 2.74, 0.55),
           ('fact_0', 44.56, 53.38, 0.50),
           ('diary_0', 6.78, 15.98, 0.55),
           ('prologue', 47.52, 49.92, 0.40),
           ('diary_6', 17.82, 21.60, 0.60),
           ('prologue', 65.60, 73.68, 0.75),
           ('prologue', 74.08, 76.12, 0.0)],
}
ZIEL = {'de': 'audio/trailer_krimi.mp3', 'en': 'audio/en/trailer_krimi.mp3'}


def db(x):
    return 20 * np.log10(x + 1e-9)


def load(f):
    raw = subprocess.run([FF, '-v', 'error', '-i', f, '-ac', '2', '-ar', str(SR), '-f', 's16le', '-'],
                         capture_output=True, check=True).stdout
    return np.frombuffer(raw, dtype=np.int16).astype(np.float32).reshape(-1, 2) / 32768


def env(a):
    m = a.mean(1)
    w = m[: len(m) // W * W].reshape(-1, W)
    return db(np.sqrt((w ** 2).mean(1)))


def quelle(lang, name):
    """saubere Aufnahme ohne Atmo, wenn vorhanden – sonst die ausgelieferte Datei"""
    roh = f'audio_roh/{lang}/{name}.mp3'
    return roh if os.path.exists(roh) else ('audio/' if lang == 'de' else 'audio/en/') + name + '.mp3'


def pausen(r, lo, hi, minlen=6):
    """leise Abschnitte (>= minlen·10 ms) zwischen lo und hi (Sekunden) als (start, ende) in Fenstern"""
    out, st = [], None
    i0, i1 = max(0, int(lo * 100)), min(len(r), int(hi * 100))
    for i in range(i0, i1 + 1):
        q = i < i1 and r[i] < THR
        if q and st is None:
            st = i
        if not q and st is not None:
            if i - st >= minlen:
                out.append((st, i))
            st = None
    return out


def stueck(a, r, t0, t1):
    """schneidet a zwischen den Sprechpausen bei t0 und t1 und bringt das Stück auf den Zielpegel"""
    dur = len(a) / SR
    vor = nach = 0.0
    # Anfang
    if t0 < 0.05:
        on = next((i for i in range(len(r)) if r[i] >= THR), 0) / 100
        lead = min(0.05, on)
    else:
        ps = pausen(r, t0 - 0.6, t0 + 0.2)
        if ps:
            p = min(ps, key=lambda x: abs(x[1] / 100 - t0))
            on = p[1] / 100
            vor = (p[1] - p[0]) / 100
            lead = max(0.02, min(0.12, vor - 0.02))
        else:
            i = int((t0 - 0.15) * 100)
            on = (i + int(np.argmin(r[i: i + 30]))) / 100
            lead = 0.02
    # Ende
    ps = pausen(r, t1 - 0.2, min(dur, t1 + 0.9))
    if ps:
        lang = [x for x in ps if x[1] - x[0] >= 15]          # echte Satzpause (>= 150 ms) geht vor: kurze Lücken
        p = lang[0] if lang else min(ps, key=lambda x: abs(x[0] / 100 - t1))   # sind oft nur Verschlusslaute (t, k, z)
        off = p[0] / 100
        nach = (p[1] - p[0]) / 100
        tail = max(0.03, min(0.35, nach - 0.02))
    else:
        i = int((t1 - 0.15) * 100)
        off = (i + int(np.argmin(r[i: i + 30]))) / 100
        tail = 0.03
    seg = a[int((on - lead) * SR): int(min(dur, off + tail) * SR)].copy()
    n_in, n_out = max(1, int(lead * SR)), max(1, int(tail * SR))
    seg[:n_in] *= (0.5 - 0.5 * np.cos(np.linspace(0, np.pi, n_in)))[:, None]
    seg[-n_out:] *= (0.5 + 0.5 * np.cos(np.linspace(0, np.pi, n_out)))[:, None]
    # Pegel: Mittel über die gesprochenen Fenster
    rr = r[int(on * 100): int(off * 100)]
    laut = 10 * np.log10(np.mean(10 ** (rr[rr > THR] / 10)))
    seg *= 10 ** ((SPRACHE - laut) / 20)
    return seg, lead, off - on, on, off, laut, vor, nach


# ───────────── Spannungsbett (errechnet) ─────────────

def hall(x, tau, nass, rng, hoehen=6000):
    n = int(tau * 5 * SR)
    t = np.arange(n) / SR
    out = x.copy()
    sos = butter(2, hoehen, 'low', fs=SR, output='sos')
    for ch in (0, 1):
        ir = sosfilt(sos, rng.standard_normal(n)) * np.exp(-t / tau)
        ir /= np.sqrt((ir ** 2).sum())
        out[:, ch] += nass * fftconvolve(x[:, ch], ir)[: len(x)]
    return out


def bett(T, t_hit, rng):
    n = int(T * SR)
    t = np.arange(n) / SR
    rel = np.clip(t / t_hit, 0, 1)

    # 1) dunkler Klangteppich in d-Moll, öffnet sich langsam. Die oberen Lagen (ab 147 Hz) sind wichtig:
    #    Handy-Lautsprecher geben unter etwa 250 Hz fast nichts wieder.
    fc = 700 + 1100 * rel ** 1.5
    pad = np.zeros((n, 2))
    for f0, g in ((73.42, 0.6), (110.0, 0.6), (146.83, 1.0), (220.0, 0.8), (293.66, 0.5), (349.23, 0.35)):
        for cent in (-7, 0, 6):
            f = f0 * 2 ** (cent / 1200)
            lfo = 0.8 + 0.2 * np.sin(2 * np.pi * rng.uniform(0.05, 0.13) * t + rng.uniform(0, 6.28))
            for ch in (0, 1):
                s = np.zeros(n)
                for k in range(1, 15):
                    fk = f * k
                    if fk > 3000:
                        break
                    s += (1 / k) / np.sqrt(1 + (fk / fc) ** 4) * np.sin(2 * np.pi * fk * t + rng.uniform(0, 6.28))
                pad[:, ch] += g * lfo * s
    # 2) hoher, leiser Streicherton, der zum Ende hin dazukommt
    hoch = np.zeros((n, 2))
    auf = np.clip((rel - 0.3) / 0.7, 0, 1) ** 2
    for f0, g in ((587.33, 1.0), (880.0, 0.6)):
        for ch in (0, 1):
            vib = 1 + 0.003 * np.sin(2 * np.pi * 5.1 * t + rng.uniform(0, 6.28))
            ph = 2 * np.pi * np.cumsum(f0 * vib) / SR + rng.uniform(0, 6.28)
            trem = 0.75 + 0.25 * np.sin(2 * np.pi * 6.3 * t + rng.uniform(0, 6.28))
            hoch[:, ch] += g * trem * (np.sin(ph) + 0.35 * np.sin(2 * ph) + 0.15 * np.sin(3 * ph))
    hoch *= auf[:, None]
    # etwas „Luft“ (gefiltertes Rauschen wie ferner Wind), damit der Teppich nicht steril klingt
    wind = butter(2, [250, 1100], 'band', fs=SR, output='sos')
    for ch in (0, 1):
        w = sosfilt(wind, rng.standard_normal(n)) * (0.6 + 0.4 * np.sin(2 * np.pi * 0.09 * t + rng.uniform(0, 6.28)))
        pad[:, ch] += 0.3 * np.sqrt((pad[:, ch] ** 2).mean()) * w / np.sqrt((w ** 2).mean())
    pad = hall(pad, 1.1, 0.6, rng, 3000)
    pad_rms = np.sqrt((pad[int(2 * SR): int(t_hit * SR)] ** 2).mean())
    pad /= pad_rms
    hoch *= 0.16 / np.sqrt((hoch[int(0.9 * t_hit * SR): int(t_hit * SR)] ** 2).mean() + 1e-12)
    nach = np.where(t < t_hit, 1.0, 1.9 * np.exp(-(t - t_hit) / 1.2))     # Akkord schwillt am Schluss kurz an und klingt aus
    hoch_nach = np.where(t < t_hit, 1.0, np.exp(-(t - t_hit) / 0.35))
    teppich = pad * nach[:, None] + hoch * hoch_nach[:, None]

    # 3) Uhrenticken (tick – tock, zwei pro Sekunde), hört mit dem Schlussakzent auf
    tick = np.zeros((n, 2))
    m = int(0.06 * SR)
    tt = np.arange(m) / SR
    bp = butter(2, [1800, 6500], 'band', fs=SR, output='sos')
    k = 0
    pos = 0.5
    while pos < t_hit - 0.2:
        f = 2500 if k % 2 == 0 else 1750
        s = 0.6 * sosfilt(bp, rng.standard_normal(m)) * np.exp(-tt / 0.004) + np.sin(2 * np.pi * f * tt) * np.exp(-tt / 0.011)
        s *= (1.0 if k % 2 == 0 else 0.8) / np.abs(s).max()
        i = int(pos * SR)
        tick[i: i + m] += s[:, None]
        k += 1
        pos += 0.5
    tick = hall(tick, 0.22, 0.22, rng)

    # 4) tiefer Puls: erst alle zwei Sekunden, in der zweiten Hälfte jede Sekunde
    puls = np.zeros((n, 2))
    m = int(0.9 * SR)
    tt = np.arange(m) / SR
    ph = 2 * np.pi * np.cumsum(55 + 45 * np.exp(-tt / 0.05)) / SR
    schlag = (np.sin(ph) + 0.5 * np.sin(2 * ph) + 0.25 * np.sin(3 * ph)) * np.exp(-tt / 0.2)
    schlag /= np.abs(schlag).max()
    pos = 2.0
    while pos < t_hit - 0.4:
        i = int(pos * SR)
        puls[i: i + m] += schlag[: n - i, None]
        pos += 2.0 if pos < 0.5 * t_hit else 1.0
    puls = hall(puls, 0.3, 0.15, rng, 1500)

    # 5) Schlussakzent
    hit = np.zeros((n, 2))
    m = min(n - int(t_hit * SR), int(3.0 * SR))
    tt = np.arange(m) / SR
    ph = 2 * np.pi * np.cumsum(38 + 85 * np.exp(-tt / 0.12)) / SR
    tief = (np.sin(ph) + 0.6 * np.sin(2 * ph) + 0.3 * np.sin(3 * ph) + 0.15 * np.sin(4 * ph)) * np.exp(-tt / 0.9)
    lp = butter(2, 900, 'low', fs=SR, output='sos')
    i = int(t_hit * SR)
    for ch in (0, 1):
        koerper = sosfilt(lp, rng.standard_normal(m)) * np.exp(-tt / 0.4)
        hit[i: i + m, ch] = tief / np.abs(tief).max() + 0.8 * koerper / np.abs(koerper).max()
    hit = hall(hit, 0.9, 0.5, rng, 2500)
    hit /= np.abs(hit).max()

    ein = np.clip(t / 1.2, 0, 1) ** 1.5
    aus = np.clip((T - t) / 0.7, 0, 1)
    schub = 10 ** ((0.0 + 3.0 * rel) / 20)                    # wird bis zum Schluss 3 dB kräftiger
    huelle = (ein * aus * schub)[:, None]
    return (teppich + 3.2 * tick + 2.6 * puls) * huelle, hit * aus[:, None]


def glaetten(aktiv, an=0.06, ab=0.4):
    """0/1-Verlauf (je 10 ms) weich machen: schnell runter, langsam hoch"""
    out = np.zeros(len(aktiv))
    v = 0.0
    ka, kb = 1 - np.exp(-0.01 / an), 1 - np.exp(-0.01 / ab)
    for i, x in enumerate(aktiv):
        v += (x - v) * (ka if x > v else kb)
        out[i] = v
    return out


def lufs(x):
    pcm = (np.clip(x, -1, 1) * 32767).astype(np.int16).tobytes()
    r = subprocess.run([FF, '-hide_banner', '-nostats', '-f', 's16le', '-ar', str(SR), '-ac', '2', '-i', '-',
                        '-af', 'ebur128', '-f', 'null', '-'], input=pcm, capture_output=True).stderr.decode()
    return float(r.split('Integrated loudness:')[1].split('I:')[1].split('LUFS')[0])


def schreiben(x, out, extra=None):
    pcm = (np.clip(x, -1, 1) * 32767).astype(np.int16).tobytes()
    cmd = [FF, '-v', 'error', '-y', '-f', 's16le', '-ar', str(SR), '-ac', '2', '-i', '-']
    if extra:
        cmd += ['-af', extra]
    subprocess.run(cmd + ['-codec:a', 'libmp3lame', '-b:a', '128k', out], input=pcm, check=True)


def bauen(lang, kontrolle=None):
    print(lang.upper())
    rng = np.random.default_rng(1869)
    cache = {}
    teile = []
    pos = START
    for name, t0, t1, pause in TRAILER[lang]:
        f = quelle(lang, name)
        if f not in cache:
            a = load(f)
            cache[f] = (a, env(a))
        seg, lead, dauer, on, off, laut, vor, nach = stueck(*cache[f], t0, t1)
        warn = '' if (vor >= 0.15 or t0 < 0.05) and nach >= 0.15 else '   ⚠️ sehr kurze Pause – Schnitt prüfen'
        print(f'  {name:9s} Sprache {on:6.2f}–{off:6.2f} ({dauer:5.2f} s, Pegel {laut:5.1f} dB, Pause davor {vor:.2f} / danach {nach:.2f}) → ab {pos:5.2f} s{warn}')
        teile.append((pos - lead, seg))
        pos += dauer + pause
    t_hit = pos + 0.35
    T = t_hit + NACHKLANG
    n = int(T * SR)
    stimme = np.zeros((n, 2))
    for p, seg in teile:
        i = int(p * SR)
        stimme[i: i + len(seg)] += seg
    teppich, hit = bett(T, t_hit, rng)
    # Bett unter der Sprache weich absenken
    r = env(stimme.astype(np.float32))
    weich = np.repeat(glaetten((r > -45).astype(float)), W)
    weich = np.concatenate([weich, np.full(n - len(weich), weich[-1])])
    g = 10 ** ((BETT_PAUSE + (BETT_SPRACHE - BETT_PAUSE) * weich) / 20)
    teppich = teppich * g[:, None]
    hit = hit * 10 ** (-9.0 / 20)                                   # Spitze des Schlussakzents: -9 dBFS
    mix = stimme + teppich + hit
    l0 = lufs(mix)
    gain = ZIEL_LUFS - l0
    print(f'  Sprache allein {lufs(stimme):.1f} LUFS, Bett allein {lufs(teppich + hit):.1f} LUFS, zusammen {l0:.1f} LUFS → {gain:+.1f} dB')
    schreiben(mix, ZIEL[lang], f'volume={gain:.2f}dB,alimiter=limit=0.89:attack=4:release=60:level=disabled')
    print(f'  → {ZIEL[lang]}  {T:.2f} s (Schlussakzent bei {t_hit:.2f} s)')
    if kontrolle:
        schreiben(stimme, f'{kontrolle}/stimme_{lang}.mp3')
        schreiben((teppich + hit) * 10 ** (gain / 20), f'{kontrolle}/bett_{lang}.mp3')
        subprocess.run([FF, '-v', 'error', '-y', '-i', ZIEL[lang], '-lavfi',
                        'showspectrumpic=s=1400x500:legend=0:scale=log:fscale=log:start=40:stop=9000', f'{kontrolle}/bild_{lang}.png'], check=True)


if __name__ == '__main__':
    k = sys.argv[1] if len(sys.argv) > 1 else None
    for lang in ('de', 'en'):
        bauen(lang, k)
