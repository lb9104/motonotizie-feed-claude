#!/usr/bin/env python3
"""Strumenti per la rassegna stampa moto (Excel + Word su GitHub).
Uso (sempre con -I):
  python3 -I rassegna/rassegna.py leggi [--dopo "RFC822"]
      Stampa JSON: righe di notizie.xlsx (scheda Notizie) e item di feed_notizie_totale.xml
      piu' recenti di stato.json (o di --dopo) e con link non ancora nell'Excel.
  python3 -I rassegna/rassegna.py applica FILE.json
      FILE.json = {"link_rassegne":[...], "cancella":[...], "aggiungi":[{data,ora,sezione,titolo,link,note,tipo}],
                   "ultimo_pubdate":"RFC822" (facoltativo)}
      Cancella dall'Excel le righe i cui link sono in link_rassegne o in cancella (confronto normalizzato),
      aggiunge le righe nuove (se il link non c'e' gia'), ricostruisce la scheda Telegram, aggiorna stato.json.
  python3 -I rassegna/rassegna.py word FILE.json
      FILE.json = {"data":"AAAA-MM-GG","titolo":"...","intro":"...","notizie":[{sezione,titolo,testo,link}]}
      Crea rassegna/substack/AAAA-MM-GG.docx."""
import json, os, re, sys
import xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime
from urllib.parse import urlsplit, parse_qsl, urlencode
from openpyxl import Workbook, load_workbook

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
XLSX = os.path.join(HERE, "notizie.xlsx")
STATO = os.path.join(HERE, "stato.json")
FEED = os.path.join(ROOT, "feed_notizie_totale.xml")
COLS = ["Data", "Ora", "Sezione", "Titolo", "Link", "Note", "Tipo"]
SEZIONI = ["MotoGP", "Moto2", "Moto3", "MotoE", "WSBK", "WorldSSP", "BSB", "CIV"]
TRACK = {"utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content", "fbclid", "gclid", "ref"}

def norm(u):
    s = urlsplit(u.strip())
    host = s.netloc.lower()
    host = host[4:] if host.startswith("www.") else host
    q = urlencode([(k, v) for k, v in parse_qsl(s.query) if k.lower() not in TRACK])
    return host + s.path.rstrip("/") + ("?" + q if q else "")

def open_wb():
    if os.path.exists(XLSX):
        wb = load_workbook(XLSX)
    else:
        wb = Workbook(); ws = wb.active; ws.title = "Notizie"; ws.append(COLS)
        wb.create_sheet("Telegram")
    return wb

def rows(wb):
    ws = wb["Notizie"]
    return [[("" if c is None else str(c)) for c in r[:7]] + [""] * (7 - len(r[:7])) for r in ws.iter_rows(min_row=2, values_only=True) if r and r[4]]

def cmd_leggi(args):
    dopo = None
    if "--dopo" in args:
        dopo = parsedate_to_datetime(args[args.index("--dopo") + 1])
    elif os.path.exists(STATO):
        dopo = parsedate_to_datetime(json.load(open(STATO))["ultimo_pubdate"])
    wb = open_wb(); r = rows(wb); have = {norm(x[4]) for x in r}
    new = []
    for it in ET.parse(FEED).getroot().find("channel").findall("item"):
        pubdate_str = it.findtext("pubDate")
        # Normalize timezone format: +01:00 -> +0100 for parsedate_to_datetime
        pubdate_str = pubdate_str.replace("+01:00", "+0100").replace("+02:00", "+0200").replace("+03:00", "+0300").replace("+04:00", "+0400").replace("+05:00", "+0500").replace("-01:00", "-0100").replace("-02:00", "-0200").replace("-03:00", "-0300").replace("-04:00", "-0400").replace("-05:00", "-0500").replace("-06:00", "-0600").replace("-07:00", "-0700").replace("-08:00", "-0800").replace("-09:00", "-0900").replace("-10:00", "-1000").replace("-11:00", "-1100").replace("-12:00", "-1200")
        d = parsedate_to_datetime(pubdate_str)
        if d.tzinfo is None:
            from zoneinfo import ZoneInfo
            ROME = ZoneInfo("Europe/Rome")
            d = d.replace(tzinfo=ROME)
        if dopo and d <= dopo: continue
        if norm(it.findtext("link")) in have: continue
        new.append({"title": it.findtext("title"), "link": it.findtext("link"), "pubDate": it.findtext("pubDate"), "source": it.findtext("category") or ""})
    out = {"dopo": dopo.strftime("%a, %d %b %Y %H:%M:%S %z") if dopo else None,
           "excel": [dict(zip(COLS, x), riga=i + 2) for i, x in enumerate(r)], "nuovi_feed": new}
    print(json.dumps(out, ensure_ascii=False, indent=1))

def telegram_lines(r):
    sez = {}
    for x in r: sez.setdefault(x[2] or "Altro", []).append(x)
    order = [s for s in SEZIONI if s in sez] + [s for s in sez if s not in SEZIONI]
    lines = []
    for s in order:
        items = sorted(sez[s], key=lambda x: (0 if x[6] == "risultato" else 1, x[0], x[1]))
        lines.append(s)
        for x in items: lines += [x[3], x[4]]
        lines.append("")
    return lines[:-1] if lines else []

def _blocks(lines):
    """Raggruppa le righe in blocchi per sezione (separati da riga vuota); in Markdown ogni riga va a capo con due spazi."""
    out, cur = [], []
    for l in lines + [""]:
        if l == "":
            if cur: out.append(cur); cur = []
        else: cur.append(l + "  ")
    return out

def cmd_applica(args):
    p = json.load(open(args[0], encoding="utf-8"))
    wb = open_wb(); ws = wb["Notizie"]
    rem = {norm(u) for u in p.get("link_rassegne", []) + p.get("cancella", [])}
    keep = [x for x in rows(wb) if norm(x[4]) not in rem]
    deleted = len(rows(wb)) - len(keep)
    have = {norm(x[4]) for x in keep}; added = 0
    for n in p.get("aggiungi", []):
        if norm(n["link"]) in have: continue
        have.add(norm(n["link"])); added += 1
        keep.append([n["data"], n["ora"], n["sezione"], n["titolo"], n["link"], n.get("note", ""), n.get("tipo", "altro")])
    ws.delete_rows(2, ws.max_row)
    for x in keep: ws.append(x)
    for col, w in zip("ABCDEFG", (11, 7, 11, 90, 70, 40, 10)): ws.column_dimensions[col].width = w
    tg = wb["Telegram"]; tg.delete_rows(1, tg.max_row)
    lines = telegram_lines(keep)
    for l in lines: tg.append([l])
    tg.column_dimensions["A"].width = 120
    wb.save(XLSX)
    open(os.path.join(HERE, "telegram.md"), "w", encoding="utf-8").write("\n\n".join("\n".join(b) for b in _blocks(lines)) + "\n" if lines else "Nessuna notizia in attesa.\n")
    up = p.get("ultimo_pubdate")
    if not up:
        ds = []
        for i in ET.parse(FEED).getroot().find("channel").findall("item"):
            pubdate_str = i.findtext("pubDate")
            # Normalize timezone format: +01:00 -> +0100 for parsedate_to_datetime
            pubdate_str = pubdate_str.replace("+01:00", "+0100").replace("+02:00", "+0200").replace("+03:00", "+0300").replace("+04:00", "+0400").replace("+05:00", "+0500").replace("-01:00", "-0100").replace("-02:00", "-0200").replace("-03:00", "-0300").replace("-04:00", "-0400").replace("-05:00", "-0500").replace("-06:00", "-0600").replace("-07:00", "-0700").replace("-08:00", "-0800").replace("-09:00", "-0900").replace("-10:00", "-1000").replace("-11:00", "-1100").replace("-12:00", "-1200")
            d = parsedate_to_datetime(pubdate_str)
            if d.tzinfo is None:
                from zoneinfo import ZoneInfo
                ROME = ZoneInfo("Europe/Rome")
                d = d.replace(tzinfo=ROME)
            ds.append(d)
        up = max(ds).strftime("%a, %d %b %Y %H:%M:%S %z")
    json.dump({"ultimo_pubdate": up}, open(STATO, "w"))
    print(f"cancellate {deleted}, aggiunte {added}, in Excel ora {len(keep)}, stato = {up}")
    print("--- BOZZA TELEGRAM ---"); print("\n".join(lines))

def add_link(par, url, text):
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    rid = par.part.relate_to(url, "http://schemas.openxmlformats.org/officeDocument/2006/relationships/hyperlink", is_external=True)
    h = OxmlElement("w:hyperlink"); h.set(qn("r:id"), rid)
    r = OxmlElement("w:r"); rp = OxmlElement("w:rPr")
    c = OxmlElement("w:color"); c.set(qn("w:val"), "0563C1"); u = OxmlElement("w:u"); u.set(qn("w:val"), "single")
    rp.append(c); rp.append(u); r.append(rp)
    t = OxmlElement("w:t"); t.text = text; r.append(t); h.append(r); par._p.append(h)

def cmd_word(args):
    from docx import Document
    p = json.load(open(args[0], encoding="utf-8"))
    d = Document()
    d.add_heading(p["titolo"], 1)
    if p.get("intro"): d.add_paragraph(p["intro"])
    sez = {}
    for n in p["notizie"]: sez.setdefault(n["sezione"], []).append(n)
    order = [s for s in SEZIONI if s in sez] + [s for s in sez if s not in SEZIONI]
    for s in order:
        d.add_heading(s, 2)
        for n in sez[s]:
            par = d.add_paragraph(); par.add_run(n["titolo"]).bold = True
            d.add_paragraph(n["testo"])
            lp = d.add_paragraph(); add_link(lp, n["link"], n["link"])
    out = os.path.join(HERE, "substack", p["data"] + ".docx")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    d.save(out)
    md = [f"# {p['titolo']}", ""]
    if p.get("intro"): md += [p["intro"], ""]
    for s_ in order:
        md += [f"## {s_}", ""]
        for n in sez[s_]: md += [f"**{n['titolo']}**", "", n["testo"], "", n["link"], ""]
    open(out[:-5] + ".md", "w", encoding="utf-8").write("\n".join(md))
    print(out, out[:-5] + ".md")

if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    {"leggi": cmd_leggi, "applica": cmd_applica, "word": cmd_word}.get(cmd, lambda a: print(__doc__))(sys.argv[2:])
