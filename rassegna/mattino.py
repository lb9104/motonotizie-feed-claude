#!/usr/bin/env python3
"""Lavoro meccanico della rassegna stampa, per spendere meno passaggi e token nei task.

  python3 -I rassegna/mattino.py candidati --dopo "ISO o RFC822" [--n 5]
      Stampa in forma compatta:
      - i titoli delle ultime N rassegne pubblicate (archivio in rassegna/telegram/archivio/),
      - gli item di feed_notizie_totale.xml non presenti nel feed all'ultima valutazione (--dopo), senza i link gia' pubblicati,
        senza doppioni e senza interviste/video/podcast/dirette, con la lingua del sito,
      - ULTIMO: il momento del feed valutato (da salvare come nuovo ultimo_feed).

  python3 -I rassegna/mattino.py doc (--bozza rassegna/telegram/da_pubblicare.txt | --approvate FILE.json)
                                   --data AAAA-MM-GG (--doc READ_DOC.json | --fine N --rev REV)
      Stampa gli argomenti di update_doc (requests + writeControl) che riscrivono il Google Doc
      delle notizie con la rassegna approvata (dal testo del post, o da [{"sezione","titolo","link"}]).
      --fine = endIndex dell'ultimo elemento del body di read_doc, --rev = revisionId.
"""
import argparse, glob, json, os, re, subprocess, sys
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from urllib.parse import urlsplit, parse_qsl, urlencode
from zoneinfo import ZoneInfo

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
FEED = os.path.join(ROOT, "feed_notizie_totale.xml")
ARCHIVIO = os.path.join(HERE, "telegram", "archivio")
ROMA = ZoneInfo("Europe/Rome")
ORDINE = ["MotoGP", "Moto2", "Moto3", "MotoE", "WSBK", "WorldSSP", "WSPB", "WorldWCR", "BSB", "MotoAmerica", "CIV"]
MESI = ["gennaio", "febbraio", "marzo", "aprile", "maggio", "giugno", "luglio", "agosto",
        "settembre", "ottobre", "novembre", "dicembre"]
ESCLUDI = re.compile(r"\b(intervist\w*|interview\w*|entrevista\w*|podcast|video|live|diretta|gallery|fotogallery)\b", re.I)
BLU = {"color": {"rgbColor": {"red": 0.06666667, "green": 0.33333334, "blue": 0.8}}}
TRACK = {"utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content", "fbclid", "gclid", "ref"}
LINGUA = {  # dominio (o prefisso dominio+percorso) -> lingua del sito
    "gpone.com/it": "it", "gpone.com/en": "en", "speedweek.com/en": "en", "speedweek.com": "de",
    "it.motorsport.com": "it", "motorsport.com": "en", "de.motorsport.com": "de", "es.motorsport.com": "es",
    "nl.motorsport.com": "nl", "fr.motorsport.com": "fr", "motorsport-total.com": "de",
    "marca.com": "es", "as.com": "es", "mundodeportivo.com": "es", "motosan.es": "es", "todocircuito.com": "es",
    "elperiodico.com": "es", "racesport.nl": "nl", "crash.net": "en", "motomatters.com": "en",
    "the-race.com": "en", "visordown.com": "en", "speedcafe.com": "en", "worldsbk.com/en": "en",
    "worldsbk.com/it": "it", "motogp.com/en": "en", "motogp.com/it": "it", "ft.com": "en",
    "corsedimoto.com": "it", "moto.it": "it", "sport.sky.it": "it", "motosprint.it": "it",
    "gazzetta.it": "it", "insella.it": "it", "motociclismo.it": "it", "formulapassion.it": "it",
}


def norm(u):
    s = urlsplit(u.strip())
    host = s.netloc.lower()
    host = host[4:] if host.startswith("www.") else host
    q = urlencode([(k, v) for k, v in parse_qsl(s.query) if k.lower() not in TRACK])
    return host + s.path.rstrip("/") + ("?" + q if q else "")


def lingua(u):
    n = norm(u)
    host = n.split("/")[0]
    for k in sorted(LINGUA, key=len, reverse=True):
        if ("/" in k and n.startswith(k)) or ("/" not in k and (host == k or host.endswith("." + k))):
            return LINGUA[k]
    tld = n.split("/")[0].rsplit(".", 1)[-1]
    return {"it": "it", "uk": "en", "es": "es", "de": "de", "nl": "nl", "fr": "fr", "pt": "pt", "br": "pt"}.get(tld, "?")


def data_ora(s):
    s = s.strip()
    try:
        d = datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        d = parsedate_to_datetime(re.sub(r"([+-]\d\d):(\d\d)$", r"\1\2", s))
    return d if d.tzinfo else d.replace(tzinfo=ROMA)


def archivio(n=None):
    files = sorted(glob.glob(os.path.join(ARCHIVIO, "*.txt")))
    return files[-n:] if n else files


def git(*args):
    return subprocess.run(["git", "-C", ROOT, *args], capture_output=True, text=True, check=True).stdout.strip()


def link_gia_valutati(quando):
    """Link presenti nel feed com'era all'ultima valutazione (dalla storia di git). None se non si puo' sapere."""
    cerca = ("log", "-1", "--format=%H", f"--before={quando.isoformat()}", "--", "feed_notizie_totale.xml")
    try:
        c = git(*cerca)
        if not c and git("rev-parse", "--is-shallow-repository") == "true":
            git("fetch", "-q", f"--shallow-since={(quando - timedelta(days=2)).isoformat()}", "origin", "main")
            c = git(*cerca)
        if not c:
            return None
        xml = ET.fromstring(git("show", f"{c}:feed_notizie_totale.xml").encode())
    except (subprocess.CalledProcessError, OSError, ET.ParseError):
        return None
    return {norm(i.findtext("link") or "") for i in xml.findall(".//item")}


def cmd_candidati(a):
    dopo = data_ora(a.dopo) if a.dopo else datetime.now(ROMA) - timedelta(hours=24)
    pubblicati = set()
    for f in archivio():
        pubblicati |= {norm(u) for u in re.findall(r"https?://\S+", open(f, encoding="utf-8").read())}
    print(f"ULTIME {a.n} RASSEGNE (solo titoli, per controllare che il fatto sia nuovo):")
    for f in archivio(a.n):
        righe = [r.strip() for r in open(f, encoding="utf-8").read().split("\n")]
        tit = [r for r in righe[4:] if r and not r.startswith("http") and r not in ORDINE and len(r) > 25]
        print(f"[{os.path.basename(f)[:-4]}] " + " | ".join(tit))
    # una notizia puo' entrare nel feed in ritardo, con data precedente all'ultima valutazione:
    # conta se allora c'era gia', non la sua data. Limite inferiore: ieri alle 00:00 (regola dell'utente)
    valutati = link_gia_valutati(dopo)
    ieri = (datetime.now(ROMA) - timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    inizio = dopo if valutati is None else min(dopo, ieri)
    valutati = valutati or set()
    visti, out, esclusi = set(), [], 0
    for it in ET.parse(FEED).getroot().find("channel").findall("item"):
        link, tit = (it.findtext("link") or "").strip(), (it.findtext("title") or "").strip()
        d = data_ora(it.findtext("pubDate") or "")
        if d <= inizio:
            continue
        k = norm(link)
        if k in visti or k in pubblicati or k in valutati:
            continue
        visti.add(k)
        if ESCLUDI.search(tit) or ESCLUDI.search(urlsplit(link).path.replace("-", " ")):
            esclusi += 1
            continue
        out.append((d, it.findtext("category") or "", lingua(link), tit, link))
    out.sort()
    print(f"\nCANDIDATI non ancora valutati, pubblicati dopo {inizio.astimezone(ROMA):%d/%m %H:%M} ({len(out)}; {esclusi} esclusi come interviste/video/dirette):")
    print("n|ora|fonte|lingua sito|titolo|link")
    for i, (d, fonte, lg, tit, link) in enumerate(out, 1):
        print(f"{i}|{d.astimezone(ROMA):%d/%m %H:%M}|{fonte}|{lg}|{tit}|{link}")
    # momento del feed appena valutato, da salvare come ultimo_feed
    try:
        ultimo = data_ora(git("log", "-1", "--format=%cI", "--", "feed_notizie_totale.xml"))
    except (subprocess.CalledProcessError, ValueError, TypeError, OSError):
        ultimo = datetime.now(ROMA)
    print(f"\nULTIMO: {ultimo.astimezone(ROMA).isoformat()}")


def u16(s):
    return len(s.encode("utf-16-le")) // 2


def unwrap(x):
    if isinstance(x, str):
        try:
            return unwrap(json.loads(x))
        except ValueError:
            return x
    if isinstance(x, list):
        for b in x:
            if isinstance(b, dict) and b.get("type") == "text":
                r = unwrap(b.get("text"))
                if isinstance(r, dict):
                    return r
        return x
    if isinstance(x, dict) and "body" not in x and "tabs" not in x and "content" in x:
        return unwrap(x["content"])
    return x


def voci_da_bozza(f):
    """Ricava [{sezione,titolo,link}] dal testo del post (es. rassegna/telegram/da_pubblicare.txt)."""
    righe = [r.strip() for r in open(f, encoding="utf-8").read().replace("\r", "").split("\n")]
    righe = [r for r in righe if not r.startswith("DATA:")]
    blocchi, cur = [], []
    for r in righe + [""]:
        if r:
            cur.append(r)
        elif cur:
            blocchi.append(cur); cur = []
    voci = []
    for b in blocchi:
        if b[0].lower() == "#rassegnastampa":
            continue
        # prima riga = nome della sezione se la seguente non e' un link; poi titoli, ognuno col suo link se c'e'
        sez, resto = "Altro", b
        if len(b) > 1 and not b[0].startswith("http") and not b[1].startswith("http"):
            sez, resto = b[0], b[1:]
        for r in resto:
            if not r.startswith("http"):
                voci.append({"sezione": sez, "titolo": r, "link": ""})
            elif voci and not voci[-1]["link"]:
                voci[-1]["link"] = r
    return voci


def cmd_doc(a):
    voci = json.load(open(a.approvate, encoding="utf-8")) if a.approvate else voci_da_bozza(a.bozza)
    if a.doc:
        d = unwrap(json.load(open(a.doc, encoding="utf-8")))
        body = d["body"] if "body" in d else d["tabs"][0]["documentTab"]["body"]
        fine, rev = body["content"][-1]["endIndex"], d["revisionId"]
    else:
        fine, rev = a.fine, a.rev
    y, m, g = map(int, a.data.split("-"))
    par = [("#rassegnastampa", None), (f"{g} {MESI[m - 1]} {y}", None),
           ("https://t.me/moto_notizie", "link"), ("https://motonotizie.substack.com", "link"), ("", None)]
    gruppi = {}
    for v in voci:
        gruppi.setdefault(v.get("sezione") or "Altro", []).append(v)
    sez = [s for s in ORDINE if s in gruppi] + [s for s in gruppi if s not in ORDINE]
    for i, s in enumerate(sez):
        par.append((s, "h2"))
        for v in gruppi[s]:
            par.append((v["titolo"].strip(), None))
            if v.get("link", "").strip():
                par.append((v["link"].strip(), "link"))
        if i < len(sez) - 1:
            par.append(("", None))
    testo = "\n".join(p for p, _ in par)
    req = []
    if fine - 1 > 1:
        req.append({"deleteContentRange": {"range": {"startIndex": 1, "endIndex": fine - 1}}})
    req.append({"insertText": {"location": {"index": 1}, "text": testo}})
    tot = u16(testo)
    req.append({"updateParagraphStyle": {"range": {"startIndex": 1, "endIndex": 1 + tot},
                                         "paragraphStyle": {"namedStyleType": "NORMAL_TEXT"}, "fields": "namedStyleType"}})
    req.append({"updateTextStyle": {"range": {"startIndex": 1, "endIndex": 1 + tot}, "textStyle": {},
                                    "fields": "bold,italic,underline,strikethrough,fontSize,link,foregroundColor"}})
    pos = 1
    for p, tipo in par:
        n = u16(p)
        if tipo == "h2":
            req.append({"updateParagraphStyle": {"range": {"startIndex": pos, "endIndex": pos + n + 1},
                                                 "paragraphStyle": {"namedStyleType": "HEADING_2"}, "fields": "namedStyleType"}})
            req.append({"updateTextStyle": {"range": {"startIndex": pos, "endIndex": pos + n},
                                            "textStyle": {"bold": True}, "fields": "bold"}})
        elif tipo == "link" and p.startswith("http"):
            req.append({"updateTextStyle": {"range": {"startIndex": pos, "endIndex": pos + n},
                                            "textStyle": {"link": {"url": p}, "underline": True, "foregroundColor": BLU},
                                            "fields": "link,underline,foregroundColor"}})
        pos += n + 1
    print(json.dumps({"requests": req, "writeControl": {"requiredRevisionId": rev}}, ensure_ascii=False))


def main():
    ap = argparse.ArgumentParser()
    sp = ap.add_subparsers(dest="cmd", required=True)
    c = sp.add_parser("candidati"); c.add_argument("--dopo"); c.add_argument("--n", type=int, default=5)
    d = sp.add_parser("doc"); d.add_argument("--approvate"); d.add_argument("--bozza"); d.add_argument("--data", required=True)
    d.add_argument("--doc"); d.add_argument("--fine", type=int); d.add_argument("--rev")
    a = ap.parse_args()
    if a.cmd == "doc" and not a.doc and (a.fine is None or not a.rev):
        sys.exit("serve --doc oppure --fine e --rev")
    if a.cmd == "doc" and not (a.approvate or a.bozza):
        sys.exit("serve --bozza oppure --approvate")
    {"candidati": cmd_candidati, "doc": cmd_doc}[a.cmd](a)


if __name__ == "__main__":
    main()
