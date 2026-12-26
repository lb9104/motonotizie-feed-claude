#!/usr/bin/env python3
"""Trasforma la bozza Substack del giorno (rassegna/substack/AAAA-MM-GG.md) in un episodio audio.

  python3 -I rassegna/podcast.py copione [--data AAAA-MM-GG]
      Stampa il testo da leggere: senza link, foto e simboli, con le pronunce corrette.
      Se c'e' rassegna/podcast/AAAA-MM-GG.txt (copione scritto per la voce) usa quello.

  python3 -I rassegna/podcast.py audio --out FILE.mp3 [--data AAAA-MM-GG] [--voce giovanni|FILE] [--modello italian_24l]
      Legge il copione con Pocket TTS. --voce accetta una voce del catalogo, una registrazione
      (per clonarla) o un file .safetensors. Servono pocket-tts (con tokenizers<1) e ffmpeg; con faster-whisper ogni frase
      viene riascoltata e, se il modello ha saltato parole, riletta; per clonare serve anche
      un token Hugging Face che abbia accettato le condizioni di kyutai/pocket-tts.

La repo e' pubblica: registrazioni e file .safetensors della voce NON vanno mai salvati qui.
"""
import argparse, difflib, os, re, subprocess, sys, unicodedata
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
    "Superbike": "Superbaik", "Trackhouse": "Trechaus", "Racing": "Reising", "Team": "Tiim", "team": "tiim",
    "Aruba.it": "Aruba", "shakedown": "sceic daun", "Milwaukee": "Milwoki", "Aprilia": "Aprìlia", "paddock": "peddoc",
    "Speedweek": "Spid-uik", "Superbikes": "Superbaiks", "Kevin": "Chevin", "honoris": "onoris",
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


def spezza(p, limite=170):
    """Una frase alla volta, come vuole il modello. Quelle troppo lunghe (oltre 50 token salta parole)
    si dividono solo alla virgola piu' vicina a meta': altrove la cadenza diventa innaturale."""
    for frase in re.split(r"(?<=[.!?;:])\s+", p):
        virgole = [m.end() for m in re.finditer(r",\s", frase)]
        if len(frase) > limite and virgole:
            k = min(virgole, key=lambda x: abs(x - len(frase) / 2))
            yield from spezza(frase[:k].strip(), limite)
            yield from spezza(frase[k:].strip(), limite)
        elif frase:
            yield frase


PASSAGGI = ["Partiamo dalla {}.", "Passiamo alla {}.", "Andiamo ora alla {}.", "Spazio anche alla {}."]
NOMI = {"CIV": "Campionato Italiano Velocità", "BSB": "British Superbike", "EWC": "Mondiale Endurance",
        "Endurance": "Mondiale Endurance", "WorldWCR": "Mondiale femminile", "CIV Minimoto": "CIV Minimoto"}


def copione(md):
    """Paragrafi da leggere, dalla bozza Substack. I titoli delle notizie si saltano: letti da soli
    suonano come etichette e ripetono la frase che segue."""
    out, sezioni = [], 0
    for p in re.split(r"\n\s*\n", md.replace("\r", "")):
        p = p.strip()
        if not p or p.startswith(("<http", "http", "*Foto", "\\[FOTO", "### ")):
            continue
        if p.startswith("# "):
            p = f"Ciao, e benvenuti a Moto Notizie! Questa è la {p[2:3].lower()}{p[3:]}."
        elif p.startswith("## "):
            nome = p[3:].strip()
            frase = PASSAGGI[0 if not sezioni else 1 + (sezioni - 1) % 3].format(NOMI.get(nome, nome))
            if nome in NOMI:  # nomi maschili
                frase = frase.replace("dalla", "dal").replace("alla", "al")
            p, sezioni = frase, sezioni + 1
        out.append(leggibile(p))
    if not out:
        sys.exit("La bozza e' vuota.")
    return out + ["È tutto, per oggi! I link agli articoli li trovate sul canale Telegram, Moto Notizie. A domani!"]


def carica(data):
    """Il copione scritto per la voce (rassegna/podcast/DATA.txt), se c'e'; altrimenti quello ricavato dalla bozza."""
    f = os.path.join(HERE, "podcast", f"{data}.txt")
    if os.path.exists(f):
        return [leggibile(p) for p in re.split(r"\n\s*\n", open(f, encoding="utf-8").read()) if p.strip()]
    f = os.path.join(HERE, "substack", f"{data}.md")
    if not os.path.exists(f):
        sys.exit(f"Manca la bozza {f}")
    return copione(open(f, encoding="utf-8").read())


def prepara(voce, modello, brio):
    global M, STATO, W, torch
    import torch
    from pocket_tts import TTSModel
    torch.set_num_threads(2)
    M = TTSModel.load_model(language=modello, temp=brio)
    STATO = M.get_state_for_audio_prompt(voce)
    try:
        from faster_whisper import WhisperModel
        W = WhisperModel("small", device="cpu", compute_type="int8", cpu_threads=2)
    except ImportError:
        W = None


def lettere(t):
    t = unicodedata.normalize("NFD", numeri(RE_PRONUNCE.sub(lambda m: PRONUNCE[m[1]], t)).lower())
    return re.sub(r"[^a-z]", "", t)


def somiglianza(frase, x):
    """Quanto la lettura corrisponde al testo (0-1), contando a parte il finale: e' li' che il modello taglia."""
    import numpy as np
    n = int(len(x) * 16000 / M.sample_rate)
    y = np.interp(np.arange(n) * M.sample_rate / 16000, np.arange(len(x)), x).astype("float32")
    sentito = lettere(" ".join(p.text for p in W.transcribe(y, language="it", beam_size=1)[0]))
    atteso = lettere(frase)
    simile = lambda a, b: difflib.SequenceMatcher(None, a, b, autojunk=False).ratio()
    return min(simile(atteso, sentito), simile(atteso[-12:], sentito[-12:]) + 0.25)


def leggi(frase):
    migliore = (-1, None)
    for seme in range(1, 6):
        torch.manual_seed(seme)
        M.eos_threshold = -4.0 if seme == 1 else 0.0  # se ha tagliato il finale, piu' restio a fermarsi
        x = M.generate_audio(STATO, frase).numpy().astype("float32")
        voto = somiglianza(frase, x) if W else 1
        if voto > migliore[0]:
            migliore = (voto, x)
        if voto >= 0.92:
            break
    return M.sample_rate, migliore[1], migliore[0], seme


def senza_silenzi(x, hz):
    """Toglie il silenzio ai bordi: le pause le decide lo script."""
    import numpy as np
    voce = np.flatnonzero(np.abs(x) > 0.01)
    m = int(hz * 0.04)
    return x[max(voce[0] - m, 0):voce[-1] + m] if len(voce) else x


def audio(paragrafi, voce, modello, uscita, brio, velocita):
    import numpy as np
    from concurrent.futures import ProcessPoolExecutor
    from multiprocessing import get_context
    frasi = [(f, k == len(q) - 1) for q in (list(spezza(p)) for p in paragrafi) for k, f in enumerate(q)]
    with ProcessPoolExecutor(2, get_context("spawn"), prepara, (voce, modello, brio)) as pool:
        letture = list(pool.map(leggi, [f for f, _ in frasi]))
    hz, pezzi = letture[0][0], []
    for (frase, fine_paragrafo), (_, x, voto, prove) in zip(frasi, letture):
        if prove > 1:
            print(f"{'DA CONTROLLARE' if voto < 0.92 else 'ok'} dopo {prove} prove ({voto:.2f}): {frase}")
        sec = 0.5 if fine_paragrafo else 0.1 if frase.endswith(",") else 0.22
        pezzi += [senza_silenzi(x, hz), np.zeros(int(hz * sec), dtype=np.float32)]
    pcm = np.concatenate(pezzi)
    # volume standard dei podcast (-16 LUFS)
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "f32le", "-ar", str(hz), "-ac", "1", "-i", "-",
                    "-af", f"atempo={velocita},loudnorm=I=-16:TP=-1.5", "-ar", "44100", "-b:a", "96k", uscita], input=pcm.tobytes(), check=True)
    print(f"{uscita}: {len(pcm) / hz / velocita:.0f} secondi")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["copione", "audio"])
    ap.add_argument("--data", default=datetime.now(ZoneInfo("Europe/Rome")).date().isoformat())
    ap.add_argument("--voce", default="giovanni")
    ap.add_argument("--modello", default="italian_24l")
    ap.add_argument("--brio", type=float, default=0.5, help="espressivita' (temperatura del modello)")
    ap.add_argument("--velocita", type=float, default=1.05)
    ap.add_argument("--out")
    a = ap.parse_args()
    testo = carica(a.data)
    if a.cmd == "copione":
        print("\n\n".join(testo))
    elif not a.out:
        sys.exit("serve --out")
    else:
        audio(testo, a.voce, a.modello, a.out, a.brio, a.velocita)


if __name__ == "__main__":
    main()
