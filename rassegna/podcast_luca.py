#!/usr/bin/env python3
"""Crea l'MP3 del podcast con la voce di Luca (Azure MAI-Voice-2.1, tramite Speko).

Uso:  SPEKO_API_KEY=... python3 -I rassegna/podcast_luca.py --data 2026-12-24 --out episodio.mp3

Legge il copione parlato in rassegna/podcast/DATA.txt e in coda aggiunge l'avviso sull'IA
(rassegna/podcast/avviso.mp3, letto veloce come negli spot dei farmaci). Serve ffmpeg.
I nomi in rassegna/podcast/pronunce.json vengono riscritti come si leggono solo per la voce.
Il copione puo' iniziare con una riga "VELOCITA: 1.15" (0.9-1.4) per cambiare il ritmo di quel giorno.
Il repo e' pubblico: la chiave sta solo nei secret, l'audio non va mai in git.
"""
import argparse, array, json, os, re, subprocess, sys, tempfile, urllib.error, urllib.request, wave

HERE = os.path.dirname(os.path.abspath(__file__))
URL = "https://api.speko.dev/v1/synthesize"
VOCE = "it-IT-Luca:MAI-Voice-2.1"
MODELLO = "azure:MAI-Voice-2.1"
VELOCITA = 1.08   # Luca legge piano
AVVISO = os.path.join(HERE, "podcast", "avviso.mp3")
PAUSA = 0.55      # secondi: le pause piu' lunghe vengono accorciate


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
    velocita = VELOCITA
    if m := re.match(r"VELOCITA:\s*(\d(?:\.\d+)?)\s*\n", testo):
        velocita, testo = min(1.4, max(0.9, float(m[1]))), testo[m.end():].strip()
    audio, tipo = sintesi(testo, chiave)
    with tempfile.TemporaryDirectory() as d:
        grezzo, corto = os.path.join(d, "a.wav"), os.path.join(d, "b.wav")
        in_wav(audio, tipo, grezzo)
        durata = accorcia_pause(grezzo, corto) / velocita
        fmt = "aresample=44100,aformat=sample_fmts=fltp:channel_layouts=mono"
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", corto, "-i", AVVISO, "-filter_complex",
                        f"[0]atempo={velocita},loudnorm=I=-16:TP=-1.5,{fmt},apad=pad_dur=0.5[a];[1]{fmt}[b];"
                        "[a][b]concat=n=2:v=0:a=1[c]", "-map", "[c]", "-ar", "44100", "-ac", "1",
                        "-b:a", "128k", a.out], check=True)
    parole = len(testo.split())
    print(f"{a.out}: {durata:.0f} secondi, {parole} parole, {len(testo)} caratteri")
    if durata < parole / 5:
        sys.exit("L'audio e' troppo corto per il copione: probabilmente e' stato troncato.")


if __name__ == "__main__":
    main()
