#!/usr/bin/env python3
"""Aggiunge direttamente ai feed (totale e filtrato) le notizie nuove delle fonti RSS whitelist in fonti_auto.json.
Nessun intervento manuale: scarica l'RSS/Atom, scarta link gia' presenti e item piu' vecchi dell'ultimo gia' inserito per la fonte."""
import json, os, sys, tempfile, urllib.request, html
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta
from email.utils import parsedate_to_datetime, format_datetime
from zoneinfo import ZoneInfo
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import aggiorna_feed
ROME = ZoneInfo("Europe/Rome")
ATOM = "{http://www.w3.org/2005/Atom}"

def norm(u): return u.split("?utm")[0].rstrip("/")

def when(s):
    s = (s or "").strip()
    try: d = parsedate_to_datetime(s)
    except Exception: d = datetime.fromisoformat(s.replace("Z", "+00:00"))
    return d if d.tzinfo else d.replace(tzinfo=ROME)

def entries(xml):
    root = ET.fromstring(xml)
    for it in root.iter("item"):
        yield it.findtext("title"), it.findtext("link"), it.findtext("pubDate") or it.findtext("{http://purl.org/dc/elements/1.1/}date")
    for e in root.iter(ATOM + "entry"):
        l = next((x.get("href") for x in e.findall(ATOM + "link") if x.get("rel", "alternate") == "alternate"), None)
        yield e.findtext(ATOM + "title"), l, e.findtext(ATOM + "published") or e.findtext(ATOM + "updated")

def main():
    src = json.load(open(os.path.join(HERE, "fonti_auto.json"), encoding="utf-8"))
    cur = ET.parse(os.path.join(HERE, "feed_notizie_totale.xml")).findall(".//item")
    known = {norm(i.findtext("link")) for i in cur}
    last = {}
    for i in cur:
        c, d = i.findtext("category"), when(i.findtext("pubDate"))
        if c not in last or d > last[c]: last[c] = d
    floor = datetime.now(ROME) - timedelta(hours=48)
    out = []
    for s in src:
        try:
            req = urllib.request.Request(s["url"], headers={"User-Agent": "Mozilla/5.0 (compatible; motonotizie-feed)"})
            xml = urllib.request.urlopen(req, timeout=30).read()
            items = list(entries(xml))
        except Exception as e:
            print("ERRORE", s["name"], e); continue
        limit = last.get(s["name"], floor)
        new = []
        for t, l, p in items:
            try:
                if not (t and l and p): continue
                t, l = html.unescape(t).strip(), l.strip()
                d = when(p)
                if d > limit and norm(l) not in known and not (s.get("exclude") and s["exclude"] in l):
                    new.append({"title": t, "link": l, "pubDate": format_datetime(d.astimezone(ROME)), "source": s["name"], "_d": d})
            except Exception: continue
        new.sort(key=lambda n: n["_d"], reverse=True)
        out += new[:10]
        print(s["name"], "nuovi:", len(new[:10]))
    for n in out: n.pop("_d")
    if not out: return
    f = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8")
    json.dump({"totale": out, "filtrate": out}, f, ensure_ascii=False); f.close()
    aggiorna_feed.main(f.name)

main()
