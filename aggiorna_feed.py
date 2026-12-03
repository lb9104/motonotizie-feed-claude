#!/usr/bin/env python3
"""Aggiunge notizie a feed_notizie_totale.xml e feed_notizie_filtrate.xml.
Uso: python3 -I aggiorna_feed.py nuovi.json
nuovi.json = {"totale":[{title,link,pubDate,source}], "filtrate":[{...}]}
Scarta i link gia' presenti, ordina dal piu' recente, tiene al massimo MAX item, valida l'XML."""
import json, os, sys
import xml.etree.ElementTree as ET
from xml.dom import minidom
from email.utils import parsedate_to_datetime, format_datetime
from datetime import datetime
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

def is_valid_title(title, link):
    """Check if title is valid (not too short, not matching first word of URL, not just link)."""
    if not title or len(title) < 10:
        return False
    if title == link:  # title is same as link
        return False
    # Check if title is just the first word of the URL slug
    link_slug = link.split("/")[-1].split("-")[0] if link else ""
    if link_slug and title.lower() == link_slug.lower():
        return False
    return True

def main(src):
    new = json.load(open(src, encoding="utf-8"))
    now = format_datetime(datetime.now(ZoneInfo("Europe/Rome")))
    for key, (fn, title, desc, mx) in FEEDS.items():
        path = os.path.join(HERE, fn)
        root = load(path, title, desc); ch = root.find("channel")
        items = ch.findall("item"); seen = {i.findtext("guid") or i.findtext("link") for i in items}
        added = []
        for n in new.get(key, []):
            if n["link"] in seen: continue
            seen.add(n["link"])
            it = ET.Element("item")
            ET.SubElement(it, "title").text = n["title"]
            ET.SubElement(it, "link").text = n["link"]
            g = ET.SubElement(it, "guid", isPermaLink="true"); g.text = n["link"]
            ET.SubElement(it, "pubDate").text = n["pubDate"]
            if n.get("source"): ET.SubElement(it, "category").text = n["source"]
            items.append(it); added.append(n)
        # sort stabile: piu' recenti prima, a parita' di data l'ordine di inserimento della lista
        order = {id(i): k for k, i in enumerate(items)}
        items.sort(key=lambda i: (-parsedate_to_datetime(i.findtext("pubDate")).timestamp(), order[id(i)]))
        for i in ch.findall("item"): ch.remove(i)
        for i in items[:mx]: ch.append(i)
        ch.find("lastBuildDate").text = now
        ET.indent(root)
        ET.ElementTree(root).write(path, encoding="utf-8", xml_declaration=True)
        minidom.parse(path)
        print(fn, "aggiunti:", len(added))
        for a in added: print("  +", a["pubDate"], "|", a.get("source",""), "|", a["title"])

if __name__ == "__main__":
    main(sys.argv[1])
