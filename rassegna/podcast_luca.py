#!/usr/bin/env python3
"""Crea l'MP3 del podcast con la voce di Luca (Azure MAI-Voice-2.1, tramite Speko).

Uso:  SPEKO_API_KEY=... python3 -I rassegna/podcast_luca.py --data 2026-12-24 --out episodio.mp3

Legge il copione parlato in rassegna/podcast/DATA.txt e in coda aggiunge l'avviso sull'IA
(rassegna/podcast/avviso.mp3, letto veloce come negli spot dei farmaci). Serve ffmpeg.
I nomi in rassegna/podcast/pronunce.json vengono riscritti come si leggono solo per la voce.
L'ultimo paragrafo del copione e' il saluto: prima del saluto c'e' una pausa (STACCO).
Sotto la voce c'e' la musica di rassegna/podcast/musica (brano originale, composto da componi.py):
sigla, base bassa che sale un po' nella pausa, chiusura e poi l'avviso.
Il copione puo' iniziare con righe di regolazione, valide solo per quel giorno:
  VELOCITA: 1.15   (0.9-1.4, normale 1.08)
  MUSICA: -4       (decibel in piu' o in meno per la base, da -12 a 6; "MUSICA: no" la toglie)
Il repo e' pubblico: la chiave sta solo nei secret, l'audio non va mai in git.
"""
import argparse, array, json, math, os, re, subprocess, sys, tempfile, urllib.error, urllib.request, wave

HERE = os.path.dirname(os.path.abspath(__file__))
URL = "https://api.speko.dev/v1/synthesize"
VOCE = "it-IT-Luca:MAI-Voice-2.1"
MODELLO = "azure:MAI-Voice-2.1"
VELOCITA = 1.08   # Luca legge piano
AVVISO = os.path.join(HERE, "podcast", "avviso.mp3")
PAUSA = 0.55      # secondi: le pause piu' lunghe vengono accorciate


STACCO = 1.3      # secondi di pausa tra l'ultima notizia e il saluto
MUSICA = os.path.join(HERE, "podcast", "musica")
INGRESSO = 4.0    # la voce entra appena finisce la sigla
BASE = -12.5      # decibel della base sotto la voce
BATTITO = 0.5     # la musica e' a 120: la chiusura cade a tempo


def testo_parlato(data):
    """(testo da leggere, nomi riscritti): il copione con le grafie di pronunce.json."""
    t = open(os.path.join(HERE, "podcast", f"{data}.txt"), encoding="utf-8").read()
    f = os.path.join(HERE, "podcast", "pronunce.json")
    voci = json.load(open(f, encoding="utf-8")) if os.path.exists(f) else {}
    voci = {k: v["leggi"] for k, v in voci.items() if v.get("leggi") and v["leggi"] != k}
    if not voci:
        return t, {}
    usate = {}

    def cambia(m):
        usate[m[0]] = voci[m[0]]
        return voci[m[0]]
    nomi = "|".join(re.escape(k) for k in sorted(voci, key=len, reverse=True))
    return re.sub(rf"(?<!\w)(?:{nomi})(?!\w)", cambia, t), usate


def sintesi(testo, chiave):
    corpo = {"text": testo, "intent": {"language": "it"}, "voice": VOCE,
             "constraints": {"allowedProviders": {"tts": [MODELLO]}}}
    req = urllib.request.Request(URL, data=json.dumps(corpo).encode(), headers={
        "Authorization": f"Bearer {chiave}", "Content-Type": "application/json",
        "User-Agent": "podcast/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=300) as r:
            audio, h = r.read(), r.headers
    except urllib.error.HTTPError as e:
        sys.exit(f"Speko ha rifiutato la richiesta ({e.code}): {e.read().decode(errors='replace')[:500]}")
    tipo = h.get("Content-Type", "")
    chi, modello = h.get("X-Speko-Provider", ""), h.get("X-Speko-Model", "")
    print(f"Voce: {chi} {modello} | formato: {tipo} | {len(audio)} byte")
    if chi.lower() != "azure" or "MAI-Voice" not in modello:
        sys.exit("Non ha risposto la voce di Luca: controlla le impostazioni della chiave Speko.")
    return audio, tipo


def in_wav(audio, tipo, uscita):
    ingresso = []
    if "pcm" in tipo or "audio/l16" in tipo.lower():
        hz = re.search(r"rate=(\d+)", tipo)
        ingresso = ["-f", "s16le", "-ar", hz[1] if hz else "24000", "-ac", "1"]
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", *ingresso, "-i", "-",
                    "-ac", "1", "-ar", "24000", "-c:a", "pcm_s16le", uscita], input=audio, check=True)


def accorcia_pause(f, uscita):
    err = subprocess.run(["ffmpeg", "-hide_banner", "-i", f, "-af", "silencedetect=n=-40dB:d=0.4",
                          "-f", "null", "-"], capture_output=True, text=True, check=True).stderr
    inizi = [float(x) for x in re.findall(r"silence_start: (-?[\d.]+)", err)]
    fini = [float(x) for x in re.findall(r"silence_end: ([\d.]+)", err)]
    with wave.open(f) as w:
        par, hz = w.getparams(), w.getframerate()
        x = array.array("h", w.readframes(w.getnframes()))
    out, p = array.array("h"), 0
    for a, b in zip(inizi, fini):
        if b - a > PAUSA:
            out += x[p:int((max(a, 0) + PAUSA / 2) * hz)]
            p = int((b - PAUSA / 2) * hz)
    out += x[p:]
    with wave.open(uscita, "w") as w:
        w.setparams(par)
        w.writeframes(out.tobytes())
    return len(out) / hz


def secondi(f):
    with wave.open(f) as w:
        return w.getnframes() / w.getframerate()


def monta(pezzi, velocita, musica, d, uscita):
    """Voce, pausa prima del saluto, musica e avviso. Ritorna i secondi di voce."""
    ff = ["ffmpeg", "-y", "-loglevel", "error"]
    fmt = "aresample=44100,aformat=sample_fmts=fltp:channel_layouts=mono"
    puliti = []
    for n, p in enumerate(pezzi):  # via il silenzio in testa e in coda: le pause le decide il montaggio
        bordo = "silenceremove=start_periods=1:start_threshold=-45dB:start_silence=0.05"
        puliti.append(os.path.join(d, f"c{n}.wav"))
        subprocess.run([*ff, "-i", p, "-af", f"{bordo},areverse,{bordo},areverse,atempo={velocita},{fmt}",
                        "-c:a", "pcm_s16le", puliti[-1]], check=True)
    durate = [secondi(p) for p in puliti]
    voce = os.path.join(d, "voce.wav")
    catena = "".join(f"[{n}]apad=pad_dur={STACCO if n < len(puliti) - 1 else 0.01}[p{n}];" for n in range(len(puliti)))
    subprocess.run([*ff, *[x for p in puliti for x in ("-i", p)], "-filter_complex",
                    catena + "".join(f"[p{n}]" for n in range(len(puliti)))
                    + f"concat=n={len(puliti)}:v=0:a=1,loudnorm=I=-16:TP=-1.5,{fmt}[v]",
                    "-map", "[v]", "-c:a", "pcm_s16le", voce], check=True)
    esci = ["-ar", "44100", "-ac", "1", "-b:a", "128k", uscita]
    if musica is None:
        subprocess.run([*ff, "-i", voce, "-i", AVVISO, "-filter_complex",
                        f"[0]apad=pad_dur=0.5[a];[1]{fmt}[b];[a][b]concat=n=2:v=0:a=1[c]", "-map", "[c]", *esci], check=True)
        return sum(durate)
    fine = math.ceil((INGRESSO + secondi(voce) + 0.2) / BATTITO) * BATTITO  # chiusura sul battito dopo il saluto
    basso = 10 ** ((BASE + musica) / 20)
    volume = f"{basso:.4f}"
    if len(durate) > 1:  # nella pausa la base sale di circa 6 decibel e torna giu' con il saluto
        p = INGRESSO + durate[0] - 4
        volume += f"*(1+min(max((t-{p:.2f})/0.4,0),max(min(({p + STACCO:.2f}-t)/0.4,1),0)))"
    avviso = fine + 2.6   # sulla coda dell'accordo finale
    g = f"volume={min(musica, 0)}dB"
    ms = lambda x: int(x * 1000)
    subprocess.run([*ff, "-i", voce, "-i", os.path.join(MUSICA, "sigla.flac"),
                    "-stream_loop", "-1", "-i", os.path.join(MUSICA, "base.flac"),
                    "-i", os.path.join(MUSICA, "finale.flac"), "-i", AVVISO, "-filter_complex",
                    f"[0]{fmt},adelay={ms(INGRESSO)}[v];[1]{fmt},{g}[s];"
                    f"[2]{fmt},atrim=0:{fine - 4:.3f},volume='{volume}':eval=frame,afade=t=in:d=0.1,"
                    f"afade=t=out:st={fine - 4.05:.3f}:d=0.05,adelay=4000[b];"
                    f"[3]{fmt},{g},afade=t=out:st=1.6:d=1.8,adelay={ms(fine)}[f];"
                    f"[4]{fmt},adelay={ms(avviso)}[w];"
                    "[v][s][b][f][w]amix=inputs=5:duration=longest:normalize=0,alimiter=limit=0.84:level=0[c]",
                    "-map", "[c]", *esci], check=True)
    return sum(durate)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    chiave = os.environ.get("SPEKO_API_KEY", "").strip()
    if not chiave:
        sys.exit("Manca il secret SPEKO_API_KEY.")
    if not re.fullmatch(r"\d{4}-\d\d-\d\d", a.data):
        sys.exit("Data non valida: usa AAAA-MM-GG.")
    f = os.path.join(HERE, "podcast", f"{a.data}.txt")
    if not os.path.exists(f):
        sys.exit(f"Manca il copione {f}")
    testo, usate = testo_parlato(a.data)
    testo = testo.strip()
    print("Pronunce:", usate or "nessuna")
    velocita, musica = VELOCITA, 0.0
    while m := re.match(r"(VELOCITA|MUSICA):[ \t]*(\S+)[ \t]*\n", testo):
        try:
            if m[1] == "VELOCITA":
                velocita = min(1.4, max(0.9, float(m[2])))
            else:
                musica = None if m[2].lower() == "no" else min(6.0, max(-12.0, float(m[2])))
        except ValueError:
            sys.exit(f"Riga di regolazione non valida: {m[0].strip()}")
        testo = testo[m.end():].strip()
    parti = [p.strip() for p in re.split(r"\n\s*\n", testo) if p.strip()]
    parti = ["\n\n".join(parti[:-1]), parti[-1]] if len(parti) > 2 else [testo]
    with tempfile.TemporaryDirectory() as d:
        pezzi = []
        for n, p in enumerate(parti):
            grezzo, corto = os.path.join(d, f"a{n}.wav"), os.path.join(d, f"b{n}.wav")
            in_wav(*sintesi(p, chiave), grezzo)
            accorcia_pause(grezzo, corto)
            pezzi.append(corto)
        durata = monta(pezzi, velocita, musica, d, a.out)
    parole = len(testo.split())
    print(f"{a.out}: {durata:.0f} secondi, {parole} parole, {len(testo)} caratteri")
    if durata < parole / 5:
        sys.exit("L'audio e' troppo corto per il copione: probabilmente e' stato troncato.")


if __name__ == "__main__":
    main()
