#!/usr/bin/env python3
"""Podcast della rassegna: anteprime da approvare, archivio degli MP3, feed.

  python3 -I rassegna/podcast_feed.py episodi          (GitHub Action podcast.yml)
  python3 -I rassegna/podcast_feed.py feed             (riscrive solo podcast.xml)
  python3 -I rassegna/podcast_feed.py attendi DATA --dir CARTELLA   (aspetta e scarica l'anteprima)
  python3 -I rassegna/podcast_feed.py approva DATA VERSIONE         (segna l'approvazione, poi commit e push)

Ogni copione rassegna/podcast/DATA.txt ha una VERSIONE, l'impronta del testo: se cambia il testo
nasce una nuova anteprima (anteprima-DATA-VERSIONE.mp3 nella release "podcast"). L'episodio entra
nel feed, come DATA.mp3, solo quando approvati.json riporta la versione attuale per quel giorno.
Gli episodi pubblicati sono in episodi.json. Titolo e note vengono da rassegna/substack/DATA.md.
"""
import argparse, glob, hashlib, json, os, re, subprocess, sys, tempfile, time as orologio
import urllib.error, urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, time
from email.utils import format_datetime
from html import escape
from zoneinfo import ZoneInfo

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
REGISTRO = os.path.join(HERE, "podcast", "episodi.json")
APPROVATI = os.path.join(HERE, "podcast", "approvati.json")
REPO = "lb9104/motonotizie-feed-claude"
SITO = "https://lb9104.github.io/motonotizie-feed-claude/"
TAG = "podcast"
ROMA = ZoneInfo("Europe/Rome")
TITOLO = "Moto Notizie - La rassegna"
DESCRIZIONE = ("Le notizie del giorno dalle corse di moto, in un paio di minuti: MotoGP, Superbike, CIV e dintorni. "
               "Testi ricavati dalla rassegna stampa di Moto Notizie, voce generata con l'intelligenza artificiale.")
EMAIL = ""  # facoltativa e PUBBLICA: Spotify la usa per verificare di chi e' il podcast
MAX_CARATTERI = 4000  # freno alla spesa se un copione e' sbagliato
MESI = ["gennaio", "febbraio", "marzo", "aprile", "maggio", "giugno", "luglio",
        "agosto", "settembre", "ottobre", "novembre", "dicembre"]
ITUNES = "http://www.itunes.com/dtds/podcast-1.0.dtd"
ATOM = "http://www.w3.org/2005/Atom"
CONTENT = "http://purl.org/rss/1.0/modules/content/"


def leggi(f):
    return json.load(open(f, encoding="utf-8")) if os.path.exists(f) else {}


def salva(f, dati):
    with open(f, "w", encoding="utf-8") as o:
        json.dump(dati, o, indent=1, sort_keys=True)
        o.write("\n")


def copione(data):
    if not re.fullmatch(r"\d{4}-\d\d-\d\d", data):
        sys.exit("Data non valida: usa AAAA-MM-GG.")
    return os.path.join(HERE, "podcast", f"{data}.txt")


def versione(data):
    return hashlib.sha256(open(copione(data), "rb").read()).hexdigest()[:8]


def nome_anteprima(data, v):
    return f"anteprima-{data}-{v}.mp3"


def notizie(data):
    """[(titolo, link)] dalla bozza Substack del giorno; lista vuota se manca."""
    f = os.path.join(HERE, "substack", f"{data}.md")
    if not os.path.exists(f):
        return []
    out = []
    for r in open(f, encoding="utf-8").read().splitlines():
        if r.startswith("### "):
            out.append([r[4:].strip(), ""])
        elif out and not out[-1][1] and (m := re.fullmatch(r"<(https?://\S+)>", r.strip())):
            out[-1][1] = m[1]
    return out


def gh(*a, **k):
    return subprocess.run(["gh", *a, "--repo", REPO], check=True, **k)


def archivio():
    """Nomi dei file nella release, che viene creata se manca."""
    if subprocess.run(["gh", "release", "view", TAG, "--repo", REPO], capture_output=True).returncode:
        gh("release", "create", TAG, "--title", "Archivio del podcast",
           "--notes", "Gli episodi del podcast, uno per giorno. Feed: " + SITO + "podcast.xml")
    return {x["name"] for x in json.loads(gh("release", "view", TAG, "--json", "assets",
                                             capture_output=True, text=True).stdout)["assets"]}


def anteprima(data, v):
    with tempfile.TemporaryDirectory() as d:
        f = os.path.join(d, nome_anteprima(data, v))
        subprocess.run([sys.executable, "-I", os.path.join(HERE, "podcast_luca.py"),
                        "--data", data, "--out", f], check=True)
        gh("release", "upload", TAG, f, "--clobber")


def durata(f):
    return round(float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of",
                                       "csv=p=0", f], capture_output=True, text=True, check=True).stdout))


def pubblica(data, v, prima):
    """L'anteprima approvata diventa DATA.mp3, lo stesso identico file ascoltato."""
    with tempfile.TemporaryDirectory() as d:
        a, f = os.path.join(d, nome_anteprima(data, v)), os.path.join(d, f"{data}.mp3")
        gh("release", "download", TAG, "--pattern", os.path.basename(a), "--dir", d)
        os.rename(a, f)
        gh("release", "upload", TAG, f, "--clobber")
        return {"pubblicato": prima.get("pubblicato") or datetime.now(ROMA).isoformat(timespec="seconds"),
                "secondi": durata(f), "byte": os.path.getsize(f), "versione": v}


def attendi(data, cartella):
    v = versione(data)
    f = os.path.join(cartella, nome_anteprima(data, v))
    url = f"https://github.com/{REPO}/releases/download/{TAG}/{os.path.basename(f)}"
    for _ in range(28):
        try:
            with urllib.request.urlopen(url, timeout=60) as r:
                dati = r.read()
            os.makedirs(cartella, exist_ok=True)
            open(f, "wb").write(dati)
            print(json.dumps({"file": os.path.abspath(f), "nome": os.path.basename(f), "versione": v,
                              "byte": len(dati), "secondi": round(len(dati) / 16000)}))  # 128 kbit/s
            return
        except urllib.error.HTTPError as e:
            if e.code != 404:
                raise
        orologio.sleep(20)
    sys.exit("L'anteprima non e' arrivata in 9 minuti: guarda il log del workflow podcast.yml.")


def scrivi_feed(reg):
    for p, u in (("itunes", ITUNES), ("atom", ATOM), ("content", CONTENT)):
        ET.register_namespace(p, u)
    rss = ET.Element("rss", version="2.0")
    ch = ET.SubElement(rss, "channel")

    def el(padre, tag, testo=None, **attr):
        e = ET.SubElement(padre, tag, attr)
        e.text = testo
        return e
    it = lambda t: f"{{{ITUNES}}}{t}"
    el(ch, "title", TITOLO)
    el(ch, "link", SITO)
    el(ch, f"{{{ATOM}}}link", href=SITO + "podcast.xml", rel="self", type="application/rss+xml")
    el(ch, "description", DESCRIZIONE)
    el(ch, "language", "it")
    el(ch, it("author"), "Moto Notizie")
    el(ch, it("type"), "episodic")
    el(ch, it("explicit"), "false")
    el(ch, it("image"), href=SITO + "podcast.jpg")
    el(ch, it("category"), text="Sports")
    img = el(ch, "image")
    el(img, "url", SITO + "podcast.jpg"); el(img, "title", TITOLO); el(img, "link", SITO)
    if EMAIL:
        o = el(ch, it("owner"))
        el(o, it("name"), "Moto Notizie"); el(o, it("email"), EMAIL)
    for data in sorted(reg, reverse=True):
        e, g = reg[data], datetime.strptime(data, "%Y-%m-%d")
        nn = notizie(data)
        esteso = f"{g.day} {MESI[g.month - 1]} {g.year}"
        x = el(ch, "item")
        el(x, "title", (f"{nn[0][0]} - " if nn else "Rassegna del ") + esteso)
        coda = "Voce generata con l'intelligenza artificiale."
        el(x, "description", " ".join(t.rstrip(".") + "." for t, _ in nn) + (" " if nn else "") + coda)
        el(x, f"{{{CONTENT}}}encoded", "<p>In questa puntata:</p><ul>" + "".join(
            f'<li><a href="{escape(u)}">{escape(t)}</a></li>' if u else f"<li>{escape(t)}</li>" for t, u in nn)
            + f"</ul><p>{escape(coda)}</p>" if nn else f"<p>{escape(coda)}</p>")
        el(x, "enclosure", url=f"https://github.com/{REPO}/releases/download/{TAG}/{data}.mp3",
           length=str(e["byte"]), type="audio/mpeg")
        el(x, "guid", f"motonotizie-podcast-{data}", isPermaLink="false")
        el(x, "pubDate", format_datetime(datetime.fromisoformat(e["pubblicato"])))
        el(x, it("duration"), str(e["secondi"]))
        el(x, it("episodeType"), "full")
    ET.indent(rss)
    ET.ElementTree(rss).write(os.path.join(ROOT, "podcast.xml"), encoding="utf-8", xml_declaration=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cosa", choices=["episodi", "feed", "attendi", "approva"])
    ap.add_argument("data", nargs="?", default="")
    ap.add_argument("versione", nargs="?", default="")
    ap.add_argument("--dir", default=".")
    a = ap.parse_args()
    if a.cosa == "attendi":
        return attendi(a.data, a.dir)
    if a.cosa == "approva":
        if a.versione != versione(a.data):
            sys.exit("Il copione e' cambiato dopo l'anteprima ascoltata: serve una nuova approvazione.")
        salva(APPROVATI, {**leggi(APPROVATI), a.data: a.versione})
        return print(f"Approvato {a.data} {a.versione}")
    reg, ok, errori = leggi(REGISTRO), leggi(APPROVATI), []
    if a.cosa == "episodi":
        presenti = archivio()
        for f in sorted(glob.glob(os.path.join(HERE, "podcast", "????-??-??.txt"))):
            data = os.path.basename(f)[:-4]
            v = versione(data)
            if reg.get(data, {}).get("versione") == v:
                continue
            n = len(open(f, encoding="utf-8").read())
            if n > MAX_CARATTERI:
                errori.append(f"{data}: copione troppo lungo ({n} caratteri)")
                continue
            try:
                if nome_anteprima(data, v) not in presenti:
                    anteprima(data, v)
                    print(f"Anteprima pronta: {data} {v}")
                if ok.get(data) != v:
                    continue
                reg[data] = pubblica(data, v, reg.get(data, {}))
                salva(REGISTRO, reg)
                print(f"Pubblicato: {data} {v}")
                for x in presenti:
                    if x.startswith(f"anteprima-{data}-"):
                        subprocess.run(["gh", "release", "delete-asset", TAG, x, "--yes", "--repo", REPO])
            except subprocess.CalledProcessError as e:
                errori.append(f"{data}: {e}")
    scrivi_feed(reg)
    print(f"Feed: {len(reg)} episodi.")
    if errori:
        sys.exit("ERRORI:\n" + "\n".join(errori))


if __name__ == "__main__":
    main()
