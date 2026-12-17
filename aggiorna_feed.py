#!/usr/bin/env python3
"""Aggiunge notizie a feed_notizie_totale.xml e feed_notizie_filtrate.xml.
Uso: python3 -I aggiorna_feed.py nuovi.json
nuovi.json = {"totale":[{title,link,pubDate,source}], "filtrate":[{...}]}
Scarta i link gia' presenti, ordina dal piu' recente, tiene al massimo MAX item, valida l'XML."""
import json, os, sys
import xml.etree.ElementTree as ET
from xml.dom import minidom
from email.utils import parsedate_to_datetime, format_datetime
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

HERE = os.path.dirname(os.path.abspath(__file__))
FEEDS = {
    "totale": ("feed_notizie_totale.xml", "Notizie moto - tutte le fonti", "Tutte le notizie delle fonti attive (feed non ufficiale)", 300),
    "filtrate": ("feed_notizie_filtrate.xml", "Notizie moto - selezione", "Whitelist per intero, blacklist solo con elementi nuovi (feed non ufficiale)", 200),
}

def load(path, title, desc):
    if os.path.exists(path):
        return ET.parse(path).getroot()
    r = ET.Element("rss", version="2.0"); c = ET.SubElement(r, "channel")
    ET.SubElement(c, "title").text = title
    ET.SubElement(c, "link").text = "https://lb9104.github.io/motonotizie-feed-claude/"
    ET.SubElement(c, "description").text = desc
    ET.SubElement(c, "language").text = "it"
    ET.SubElement(c, "lastBuildDate")
    return r

def registra_scarti(voci):
    """Tiene in scarti.json per 7 giorni le notizie escluse, per poter controllare le decisioni."""
    p = os.path.join(HERE, "scarti.json")
    adesso = datetime.now(ZoneInfo("Europe/Rome"))
    vecchi = json.load(open(p, encoding="utf-8")) if os.path.exists(p) else []
    lim = (adesso - timedelta(days=7)).strftime("%Y-%m-%d %H:%M")
    noti = {(x["link"], x["motivo"]) for x in vecchi}
    nuovi = [{"quando": adesso.strftime("%Y-%m-%d %H:%M"), **v} for v in voci if (v["link"], v["motivo"]) not in noti]
    with open(p, "w", encoding="utf-8") as f:
        json.dump([x for x in vecchi if x["quando"] >= lim] + nuovi, f, ensure_ascii=False, indent=0)

def main(src):
    sys.path.insert(0, HERE)
    from raccogli import norm
    new = json.load(open(src, encoding="utf-8"))
    now = format_datetime(datetime.now(ZoneInfo("Europe/Rome")))
    for key, (fn, title, desc, mx) in FEEDS.items():
        path = os.path.join(HERE, fn)
        root = load(path, title, desc); ch = root.find("channel")
        items = ch.findall("item"); seen = {norm(i.findtext("guid") or i.findtext("link")) for i in items}
        added, nuovi = [], set()
        for n in new.get(key, []):
            if norm(n["link"]) in seen: continue
            seen.add(norm(n["link"]))
            it = ET.Element("item")
            ET.SubElement(it, "title").text = n["title"]
            ET.SubElement(it, "link").text = n["link"]
            g = ET.SubElement(it, "guid", isPermaLink="true"); g.text = n["link"]
            ET.SubElement(it, "pubDate").text = n["pubDate"]
            if n.get("source"): ET.SubElement(it, "category").text = n["source"]
            items.append(it); added.append(n); nuovi.add(id(it))
        # sort stabile: piu' recenti prima, a parita' di data l'ordine di inserimento della lista
        order = {id(i): k for k, i in enumerate(items)}
        items.sort(key=lambda i: (-parsedate_to_datetime(i.findtext("pubDate")).timestamp(), order[id(i)]))
        for i in ch.findall("item"): ch.remove(i)
        # le notizie appena aggiunte restano almeno un giro, anche se piu' vecchie dell'ultima tenuta
        for k, i in enumerate(items):
            if k < mx or id(i) in nuovi: ch.append(i)
        ch.find("lastBuildDate").text = now
        ET.indent(root)
        ET.ElementTree(root).write(path, encoding="utf-8", xml_declaration=True)
        minidom.parse(path)
        print(fn, "aggiunti:", len(added))
        for a in added: print("  +", a["pubDate"], "|", a.get("source",""), "|", a["title"])

if __name__ == "__main__":
    main(sys.argv[1])
