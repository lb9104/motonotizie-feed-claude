#!/usr/bin/env python3
"""Podcast della rassegna: anteprime da approvare, archivio degli MP3, feed.

  python3 -I rassegna/podcast_feed.py episodi          (GitHub Action podcast.yml)
  python3 -I rassegna/podcast_feed.py feed             (riscrive solo podcast.xml)
  python3 -I rassegna/podcast_feed.py note DATA        (note dell'episodio, le stesse del feed)
  python3 -I rassegna/podcast_feed.py attendi DATA --dir CARTELLA   (aspetta e scarica l'anteprima)
  python3 -I rassegna/podcast_feed.py approva DATA VERSIONE         (segna l'approvazione, poi commit e push)
  python3 -I rassegna/podcast_feed.py pulisci          (elimina le anteprime degli episodi pubblicati)

Ogni copione rassegna/podcast/DATA.txt ha una VERSIONE, l'impronta del testo letto dalla voce
(nomi riscritti con pronunce.json compresi): se cambia, nasce una nuova anteprima (anteprima-DATA-VERSIONE.mp3 nella release "podcast"). L'episodio entra
nel feed, come DATA.mp3, solo quando approvati.json riporta la versione ascoltata per quel giorno.
Gli episodi pubblicati sono in episodi.json. Le note vengono da rassegna/substack/DATA.md.
Il nome della puntata e' "Rassegna stampa GG/MM/AA - <titolo>": il titolo sta in rassegna/podcast/titoli.json
({"AAAA-MM-GG": "Moreira: tirata d'orecchie da Honda"}); se manca, e' quello della prima notizia.
"""
import argparse, glob, hashlib, json, os, re, subprocess, sys, tempfile, time as orologio
import urllib.error, urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, time, timedelta
from email.utils import format_datetime
from html import escape
from zoneinfo import ZoneInfo

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from podcast_luca import testo_parlato

ROOT = os.path.dirname(HERE)
REGISTRO = os.path.join(HERE, "podcast", "episodi.json")
TITOLI = os.path.join(HERE, "podcast", "titoli.json")
APPROVATI = os.path.join(HERE, "podcast", "approvati.json")
REPO = "lb9104/motonotizie-feed-claude"
SITO = "https://lb9104.github.io/motonotizie-feed-claude/"
COPERTINA = SITO + "copertina.jpg"  # se cambia l'immagine cambia anche il nome: le app tengono in memoria la vecchia
TAG = "podcast"
ROMA = ZoneInfo("Europe/Rome")
TITOLO = "Moto Notizie - La rassegna"
DESCRIZIONE = ("Le notizie del giorno dalle corse di moto, in un paio di minuti: MotoGP, Superbike, CIV e dintorni. "
               "Podcast realizzato con intelligenza artificiale.")
CODA = "Podcast realizzato con intelligenza artificiale."
RIFERIMENTI = [("Canale Telegram", "https://t.me/moto_notizie"), ("Newsletter", "https://motonotizie.substack.com"),
               ("Podcast, feed RSS", SITO + "podcast.xml")]
EMAIL = ""  # facoltativa e PUBBLICA: Spotify la usa per verificare di chi e' il podcast
MAX_CARATTERI = 4000  # freno alla spesa se un copione e' sbagliato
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
    copione(data)
    return hashlib.sha256(testo_parlato(data)[0].encode()).hexdigest()[:8]


def impronta(data):
    """Il copione cosi' com'e' scritto: una nuova pronuncia non riapre gli episodi gia' usciti."""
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


def nome_puntata(data):
    nn = notizie(data)
    titolo = leggi(TITOLI).get(data, "").strip() or (nn[0][0] if nn else "")
    return f"Rassegna stampa {data[8:]}/{data[5:7]}/{data[2:4]}" + (f" - {titolo}" if titolo else "")


def introduzione(data):
    f = os.path.join(HERE, "substack", f"{data}.md")
    if not os.path.exists(f):
        return ""
    testa = open(f, encoding="utf-8").read().split("\n## ")[0].split("\n\n")
    return " ".join(p.strip() for p in testa if p.strip() and not p.lstrip().startswith(("#", "*", "<")))


def note(data):
    """Note dell'episodio: (testo semplice, HTML per il feed)."""
    nn, intro = notizie(data), introduzione(data)
    sito = lambda u: re.sub(r"^https?://(www\.)?([^/]+).*", r"\2", u)
    t, h = ([intro, ""], [f"<p>{escape(intro)}</p>"]) if intro else ([], [])
    if nn:
        t.append("In questa puntata:")
        h.append("<p>In questa puntata:</p><ul>")
        for titolo, u in nn:
            t.append(f"- {titolo}" + (f" ({sito(u)}): {u}" if u else ""))
            h.append(f'<li><a href="{escape(u)}">{escape(titolo)}</a> ({escape(sito(u))})</li>' if u
                     else f"<li>{escape(titolo)}</li>")
        t.append("")
        h.append("</ul>")
    t += ["Moto Notizie è anche qui:"] + [f"- {n}: {u}" for n, u in RIFERIMENTI] + ["", CODA]
    h.append("<p>Moto Notizie è anche qui:</p><ul>" + "".join(
        f'<li>{escape(n)}: <a href="{escape(u)}">{escape(u)}</a></li>' for n, u in RIFERIMENTI)
        + f"</ul><p>{escape(CODA)}</p>")
    return "\n".join(["Titolo: " + nome_puntata(data), ""] + t), "".join(h)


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
                "secondi": durata(f), "byte": os.path.getsize(f), "versione": v,
                "copione": impronta(data) if v == versione(data) else ""}


def da_eliminare(reg, file):
    """Anteprime dei giorni gia' usciti; file = {nome: byte} nella release.
    Restano quelle dei giorni senza un DATA.mp3 integro e quella di una correzione ancora da approvare."""
    out = []
    for x in sorted(file):
        m = re.fullmatch(r"anteprima-(\d{4}-\d\d-\d\d)-([0-9a-f]{8})\.mp3", x)
        e = reg.get(m[1]) if m else None
        if not e or file.get(f"{m[1]}.mp3") != e["byte"]:
            continue
        in_attesa = (m[2] != e["versione"] and os.path.exists(copione(m[1]))
                     and e["copione"] != impronta(m[1]) and m[2] == versione(m[1]))
        if not in_attesa:
            out.append(x)
    return out


def pulisci():
    """Dopo che feed e registro sono su main: via le anteprime degli episodi pubblicati."""
    dati = json.loads(gh("release", "view", TAG, "--json", "assets", capture_output=True, text=True).stdout)
    for x in da_eliminare(leggi(REGISTRO), {a["name"]: a["size"] for a in dati["assets"]}):
        gh("release", "delete-asset", TAG, x, "--yes")
        print(f"Eliminata: {x}")


def attendi(data, cartella):
    v = versione(data)
    f = os.path.join(cartella, nome_anteprima(data, v))
    url = f"https://github.com/{REPO}/releases/download/{TAG}/{os.path.basename(f)}"
    if leggi(REGISTRO).get(data, {}).get("versione") == v:  # gia' uscita: l'anteprima e' stata eliminata
        url = f"https://github.com/{REPO}/releases/download/{TAG}/{data}.mp3"
    for _ in range(28):
        try:
            with urllib.request.urlopen(url, timeout=60) as r:
                dati = r.read()
            os.makedirs(cartella, exist_ok=True)
            open(f, "wb").write(dati)
            print(json.dumps({"file": os.path.abspath(f), "nome": os.path.basename(f), "versione": v,
                              "byte": len(dati), "secondi": round(len(dati) / 16000),
                              "pronunce": testo_parlato(data)[1], "note": note(data)[0]}, ensure_ascii=False))  # 128 kbit/s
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
    el(ch, it("image"), href=COPERTINA)
    el(ch, it("category"), text="Sports")
    img = el(ch, "image")
    el(img, "url", COPERTINA); el(img, "title", TITOLO); el(img, "link", SITO)
    if EMAIL:
        o = el(ch, it("owner"))
        el(o, it("name"), "Moto Notizie"); el(o, it("email"), EMAIL)
    for data in sorted(reg, reverse=True):
        e = reg[data]
        x = el(ch, "item")
        el(x, "title", nome_puntata(data))
        el(x, it("image"), href=COPERTINA)
        testo_html = note(data)[1]
        el(x, "description", testo_html)
        el(x, f"{{{CONTENT}}}encoded", testo_html)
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
    ap.add_argument("cosa", choices=["episodi", "feed", "attendi", "approva", "note", "pulisci"])
    ap.add_argument("data", nargs="?", default="")
    ap.add_argument("versione", nargs="?", default="")
    ap.add_argument("--dir", default=".")
    a = ap.parse_args()
    if a.cosa == "attendi":
        return attendi(a.data, a.dir)
    if a.cosa == "approva":
        copione(a.data)
        if not re.fullmatch(r"[0-9a-f]{8}", a.versione):
            sys.exit("Versione non valida.")
        salva(APPROVATI, {**leggi(APPROVATI), a.data: a.versione})
        return print(f"Approvato {a.data} {a.versione}")
    if a.cosa == "pulisci":
        return pulisci()
    if a.cosa == "note":
        copione(a.data)
        return print(note(a.data)[0])
    reg, ok, errori = leggi(REGISTRO), leggi(APPROVATI), []
    if a.cosa == "episodi":
        presenti = archivio()
        limite = (datetime.now(ROMA) - timedelta(days=10)).strftime("%Y-%m-%d")  # niente spese per i giorni vecchi
        for f in sorted(glob.glob(os.path.join(HERE, "podcast", "????-??-??.txt"))):
            data = os.path.basename(f)[:-4]
            v, prima, si = versione(data), reg.get(data, {}), ok.get(data)
            try:
                if si and si != prima.get("versione"):  # approvata: esce proprio l'audio ascoltato
                    if nome_anteprima(data, si) not in presenti:
                        errori.append(f"{data}: manca l'anteprima approvata {si}")
                        continue
                    reg[data] = pubblica(data, si, prima)
                    salva(REGISTRO, reg)
                    print(f"Pubblicato: {data} {si}")
                    continue
                if prima.get("copione") == impronta(data) or data < limite or nome_anteprima(data, v) in presenti:
                    continue
                n = len(testo_parlato(data)[0])
                if n > MAX_CARATTERI:
                    errori.append(f"{data}: copione troppo lungo ({n} caratteri)")
                    continue
                anteprima(data, v)
                print(f"Anteprima pronta: {data} {v}")
            except subprocess.CalledProcessError as e:
                errori.append(f"{data}: {e}")
    scrivi_feed(reg)
    print(f"Feed: {len(reg)} episodi.")
    if errori:
        sys.exit("ERRORI:\n" + "\n".join(errori))


if __name__ == "__main__":
    main()
