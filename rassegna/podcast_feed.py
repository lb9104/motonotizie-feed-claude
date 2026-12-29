#!/usr/bin/env python3
"""Podcast della rassegna: genera gli episodi mancanti, archivia gli MP3, aggiorna il feed.

  python3 -I rassegna/podcast_feed.py episodi [--rifai AAAA-MM-GG]   (GitHub Action podcast.yml)
  python3 -I rassegna/podcast_feed.py feed                            (riscrive solo podcast.xml)

Un episodio per ogni copione in rassegna/podcast/DATA.txt. Gli MP3 stanno nella release
"podcast" della repo, l'elenco degli episodi in rassegna/podcast/episodi.json.
Titolo e note vengono dalla bozza rassegna/substack/DATA.md.
"""
import argparse, glob, json, os, re, subprocess, sys, tempfile
import xml.etree.ElementTree as ET
from datetime import datetime, time
from email.utils import format_datetime
from html import escape
from zoneinfo import ZoneInfo

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
REGISTRO = os.path.join(HERE, "podcast", "episodi.json")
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


def leggi_registro():
    return json.load(open(REGISTRO, encoding="utf-8")) if os.path.exists(REGISTRO) else {}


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


def episodio(data, rifai):
    nome = f"{data}.mp3"
    if subprocess.run(["gh", "release", "view", TAG, "--repo", REPO], capture_output=True).returncode:
        gh("release", "create", TAG, "--title", "Archivio del podcast",
           "--notes", "Gli episodi del podcast, uno per giorno. Feed: " + SITO + "podcast.xml")
    presenti = {x["name"] for x in json.loads(gh("release", "view", TAG, "--json", "assets",
                                                 capture_output=True, text=True).stdout)["assets"]}
    with tempfile.TemporaryDirectory() as d:
        f = os.path.join(d, nome)
        if nome in presenti and not rifai:  # un giro precedente si e' fermato dopo l'archivio: non ripagare l'audio
            gh("release", "download", TAG, "--pattern", nome, "--dir", d)
        else:
            subprocess.run([sys.executable, "-I", os.path.join(HERE, "podcast_luca.py"),
                            "--data", data, "--out", f], check=True)
            gh("release", "upload", TAG, f, "--clobber")
        durata = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of",
                                       "csv=p=0", f], capture_output=True, text=True, check=True).stdout)
        peso = os.path.getsize(f)
    adesso = datetime.now(ROMA)
    giorno = datetime.strptime(data, "%Y-%m-%d").date()
    quando = adesso if giorno == adesso.date() else datetime.combine(giorno, time(8), ROMA)
    return {"pubblicato": quando.isoformat(timespec="seconds"), "secondi": round(durata), "byte": peso}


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
    ap.add_argument("cosa", choices=["episodi", "feed"])
    ap.add_argument("--rifai", default="", help="rigenera l'audio di questo giorno")
    a = ap.parse_args()
    reg, errori = leggi_registro(), []
    if a.cosa == "episodi":
        for f in sorted(glob.glob(os.path.join(HERE, "podcast", "*.txt"))):
            data = os.path.basename(f)[:-4]
            if not re.fullmatch(r"\d{4}-\d\d-\d\d", data) or (data in reg and data != a.rifai):
                continue
            n = len(open(f, encoding="utf-8").read())
            if n > MAX_CARATTERI:
                errori.append(f"{data}: copione troppo lungo ({n} caratteri)")
                continue
            try:
                nuovo = episodio(data, data == a.rifai)
            except subprocess.CalledProcessError as e:
                errori.append(f"{data}: {e}")
                continue
            if data in reg:
                nuovo["pubblicato"] = reg[data]["pubblicato"]
            reg[data] = nuovo
            json.dump(reg, open(REGISTRO, "w", encoding="utf-8"), indent=1, sort_keys=True)
    scrivi_feed(reg)
    print(f"Feed aggiornato: {len(reg)} episodi.")
    if errori:
        sys.exit("ERRORI:\n" + "\n".join(errori))


if __name__ == "__main__":
    main()
