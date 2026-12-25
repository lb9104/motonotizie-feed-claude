#!/usr/bin/env python3
"""Trasforma la bozza Substack del giorno (rassegna/substack/AAAA-MM-GG.md) in un episodio audio.

  python3 -I rassegna/podcast.py copione [--data AAAA-MM-GG]
      Stampa il testo da leggere: senza link, foto e simboli, con le pronunce corrette.

  python3 -I rassegna/podcast.py audio --out FILE.mp3 [--data AAAA-MM-GG] [--voce giovanni|FILE] [--modello italian_24l]
      Legge il copione con Pocket TTS. --voce accetta una voce del catalogo, una registrazione
      (per clonarla) o un file .safetensors. Servono pocket-tts (con tokenizers<1) e ffmpeg; per clonare serve anche
      un token Hugging Face che abbia accettato le condizioni di kyutai/pocket-tts.

La repo e' pubblica: registrazioni e file .safetensors della voce NON vanno mai salvati qui.
"""
import argparse, os, re, subprocess, sys
from datetime import datetime
from zoneinfo import ZoneInfo

HERE = os.path.dirname(os.path.abspath(__file__))
# come si scrive -> come si legge; da ritoccare a orecchio
PRONUNCE = {
    "MotoGP": "Moto Gi Pi", "Moto2": "Moto due", "Moto3": "Moto tre", "MotoE": "Moto E",
    "WSBK": "Superbaik", "WorldSBK": "Superbaik", "WorldSSP": "Supersport", "WorldWCR": "Mondiale femminile",
    "BSB": "British Superbaik", "EWC": "Mondiale Endurance", "GP": "Gi Pi", "GPOne": "Gi Pi Uan",
    "CIV": "Civ", "FIM": "Fim", "IVA": "iva", "FP1": "prime prove libere", "CV": "cavalli", "kg": "chili",
    "HRC": "acca erre ci", "IDM": "i di emme", "AMT": "a emme ti", "R&B": "erre e bi",
    "Superbike": "Superbaik", "Trackhouse": "Trec-haus", "Racing": "Reising", "Team": "Tim", "team": "tim",
    "Aruba.it": "Aruba", "shakedown": "sceic daun", "Milwaukee": "Miluoki", "paddock": "peddoc",
    "Speedweek": "Spid-uik", "Superbikes": "Superbaiks",
}
RE_PRONUNCE = re.compile(r"(?<!\w)(" + "|".join(sorted(map(re.escape, PRONUNCE), key=len, reverse=True)) + r")(?!\w)")
MESI = "gennaio|febbraio|marzo|aprile|maggio|giugno|luglio|agosto|settembre|ottobre|novembre|dicembre"
LETTERE = dict(zip("BCDFGHJKLMNPQRSTVWXYZ", "bi ci di effe gi acca gei cappa elle emme enne pi cu erre esse ti vu vu ics ipsilon zeta".split()))
UNITA = ("zero uno due tre quattro cinque sei sette otto nove dieci undici dodici tredici quattordici quindici "
         "sedici diciassette diciotto diciannove").split()
DECINE = "x x venti trenta quaranta cinquanta sessanta settanta ottanta novanta".split()


def in_lettere(n):
    """Pocket TTS non sa leggere le cifre: i numeri vanno scritti per esteso."""
    if n < 20:
        return UNITA[n]
    if n < 100:
        d, u = DECINE[n // 10], n % 10
        return (d[:-1] if u in (1, 8) else d) + (UNITA[u] if u else "")
    if n < 1000:
        c, r = divmod(n, 100)
        return ("" if c == 1 else UNITA[c]) + "cento" + (in_lettere(r) if r else "")
    if n < 10**6:
        m, r = divmod(n, 1000)
        return ("mille" if m == 1 else in_lettere(m) + "mila") + (in_lettere(r) if r else "")
    m, r = divmod(n, 10**6)
    return ("un milione" if m == 1 else in_lettere(m) + " milioni") + (" " + in_lettere(r) if r else "")


def numeri(t):
    t = re.sub(r"\b1 (?=(?:" + MESI + r")\b)", "primo ", t)
    t = re.sub(r"\b(\d{1,2}):00\b", r"\1", t)                  # 15:00 -> 15
    t = re.sub(r"\b(\d{1,2}):(\d\d)\b", r"\1 e \2", t)
    t = re.sub(r"(\d+)enne\b", lambda m: in_lettere(int(m[1]))[:-1] + "enne", t)
    t = re.sub(r"(\d+)mila\b", lambda m: in_lettere(int(m[1])) + "mila", t)
    t = re.sub(r"(\d+),(\d+)", lambda m: in_lettere(int(m[1])) + " virgola " + in_lettere(int(m[2])), t)
    t = re.sub(r"(?<=[^\W\d])(?=\d)|(?<=\d)(?=[^\W\d])", " ", t)  # V4 -> V 4
    return re.sub(r"\d+", lambda m: in_lettere(int(m[0])), t)


def leggibile(t):
    t = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", t)
    t = RE_PRONUNCE.sub(lambda m: PRONUNCE[m[1]], re.sub(r"\bGP (?=d['’]|del|di\b)", "Gran Premio ", t))
    t = re.sub(r"(?<=\d)\.(?=\d{3}\b)", "", t)                  # 16.300 -> 16300
    t = re.sub(r"(\d+)\s*cc\b", r"\1", t)                       # 850cc -> 850
    t = re.sub(r"(\d)\s*%", r"\1 per cento", t)
    t = re.sub(r"\b(\d+)-(\d+) (?=(?:" + MESI + r")\b)", r"dal \1 al \2 ", t)
    t = re.sub(r"(\d+)-(\d+)", r"\1 a \2", t)                   # 3-0 -> 3 a 0
    t = re.sub(r"(?<=\w)-(?=[A-Z])", " ", t)                    # Tech3-KTM -> Tech3 KTM
    t = numeri(t)
    # sigle senza vocali: lettera per lettera (KTM -> cappa ti emme)
    t = re.sub(r"\b[B-DF-HJ-NP-TV-Z]{1,4}\b(?!['’])", lambda m: " ".join(LETTERE[c] for c in m[0]), t)
    return re.sub(r"\s+", " ", re.sub(r"[*_#]", "", t)).strip()


def spezza(p, limite=130):
    """Frasi brevi: oltre 50 token Pocket TTS puo' saltare parole."""
    for frase in re.split(r"(?<=[.!?;:])\s+", p):
        while len(frase) > limite:
            tagli = [m.end() for m in re.finditer(r",\s|\s(?=(?:e|ma|che|con|per|nel|al|in|di|del|della)\s)", frase[:limite])]
            virgole = [x for x in tagli if frase[x - 2] == "," and x > 40]
            k = (virgole or [x for x in tagli if x > 40] or [limite])[-1]
            yield frase[:k].strip()
            frase = frase[k:].strip()
        if frase:
            yield frase


def copione(md):
    """Paragrafi da leggere, nell'ordine."""
    out = []
    for p in re.split(r"\n\s*\n", md.replace("\r", "")):
        p = p.strip()
        if not p or p.startswith(("<http", "http", "*Foto", "\\[FOTO")):
            continue
        t = leggibile(p.lstrip("# "))
        if p.startswith("# "):
            t = f"Ciao, e benvenuti a Moto Notizie. {t}."
        elif p.startswith("#") and t[-1] not in ".!?":
            t += "."
        out.append(t)
    if not out:
        sys.exit("La bozza e' vuota.")
    return out + ["È tutto per oggi. I link agli articoli sono sul canale Telegram Moto Notizie. A domani!"]


def audio(paragrafi, voce, modello, uscita):
    import numpy as np
    from pocket_tts import TTSModel
    m = TTSModel.load_model(language=modello)
    stato = m.get_state_for_audio_prompt(voce)
    pausa = np.zeros(int(m.sample_rate * 0.5), dtype=np.float32)
    respiro = pausa[:len(pausa) // 5]
    pezzi = []
    for p in paragrafi:
        for frase in spezza(p):
            pezzi += [m.generate_audio(stato, frase).numpy().astype(np.float32), respiro]
        pezzi.append(pausa)
    pcm = np.concatenate(pezzi)
    # volume standard dei podcast (-16 LUFS)
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "f32le", "-ar", str(m.sample_rate), "-ac", "1", "-i", "-",
                    "-af", "loudnorm=I=-16:TP=-1.5", "-ar", "44100", "-b:a", "96k", uscita], input=pcm.tobytes(), check=True)
    print(f"{uscita}: {len(pcm) / m.sample_rate:.0f} secondi")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["copione", "audio"])
    ap.add_argument("--data", default=datetime.now(ZoneInfo("Europe/Rome")).date().isoformat())
    ap.add_argument("--voce", default="giovanni")
    ap.add_argument("--modello", default="italian_24l")
    ap.add_argument("--out")
    a = ap.parse_args()
    f = os.path.join(HERE, "substack", f"{a.data}.md")
    if not os.path.exists(f):
        sys.exit(f"Manca la bozza {f}")
    testo = copione(open(f, encoding="utf-8").read())
    if a.cmd == "copione":
        print("\n\n".join(testo))
    elif not a.out:
        sys.exit("serve --out")
    else:
        audio(testo, a.voce, a.modello, a.out)


if __name__ == "__main__":
    main()
