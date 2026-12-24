#!/usr/bin/env python3
"""Trasforma la bozza Substack del giorno (rassegna/substack/AAAA-MM-GG.md) in un episodio audio.

  python3 -I rassegna/podcast.py copione [--data AAAA-MM-GG]
      Stampa il testo da leggere: senza link, foto e simboli, con le pronunce corrette.

  python3 -I rassegna/podcast.py audio --out FILE.mp3 [--data AAAA-MM-GG] [--voce giovanni|FILE] [--modello italian_24l]
      Legge il copione con Pocket TTS. --voce accetta una voce del catalogo, una registrazione
      (per clonarla) o un file .safetensors. Servono pocket-tts e ffmpeg; per clonare serve anche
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
    "WSBK": "Superbike", "WorldSBK": "Superbike", "WorldSSP": "Supersport", "WorldWCR": "Mondiale femminile",
    "BSB": "British Superbike", "CIV": "Civ", "EWC": "Mondiale Endurance", "FIM": "Fim", "GP": "Gi Pi",
    "GPOne": "Gi Pi One", "HRC": "acca erre ci", "KTM": "cappa ti emme", "BMW": "bi emme vu",
    "FP1": "prime prove libere", "CV": "cavalli", "kg": "chili",
}
RE_PRONUNCE = re.compile(r"(?<!\w)(" + "|".join(sorted(map(re.escape, PRONUNCE), key=len, reverse=True)) + r")(?!\w)")


def leggibile(t):
    t = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", t)
    t = re.sub(r"(?<=\d)\.(?=\d{3}\b)", "", t)          # 16.300 -> 16300
    t = re.sub(r"(\d+)\s*cc\b", r"\1", t)               # 850cc -> 850
    t = re.sub(r"\b(\d{1,2}):00\b", r"\1", t)           # 15:00 -> 15
    t = re.sub(r"(\d)\s*%", r"\1 per cento", t)
    t = re.sub(r"\b(\d+)-(\d+) (?=(?:gennaio|febbraio|marzo|aprile|maggio|giugno|luglio|a"
               r"gosto|settembre|ottobre|novembre|dicembre))", r"dal \1 al \2 ", t)
    t = re.sub(r"(\d+)-(\d+)", r"\1 a \2", t)           # 3-0 -> 3 a 0
    t = re.sub(r"(?<=\w)-(?=[A-Z])", " ", t)            # Tech3-KTM -> Tech3 KTM
    t = re.sub(r"\bGP (?=d['’]|del|di\b)", "Gran Premio ", t)
    t = RE_PRONUNCE.sub(lambda m: PRONUNCE[m[1]], t)
    return re.sub(r"\s+", " ", re.sub(r"[*_#]", "", t)).strip()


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
    pezzi = []
    for p in paragrafi:
        pezzi += [m.generate_audio(stato, p).numpy().astype(np.float32), pausa]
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
