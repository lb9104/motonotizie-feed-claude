#!/usr/bin/env python3
"""Estrazione compatta delle notizie nuove.
  python3 -I estrai.py piano DIR_FONTI      -> GRAB, fonti, lotti di fetch
  python3 -I estrai.py nuovi DIR_FONTI      -> candidate nuove dai risultati TinyFish salvati
DIR_FONTI: cartella out_dir di ArtifactData (cerca ricorsivamente i .json con url e type).
"""
import json, re, sys, glob, os, html, subprocess, datetime as dt, email.utils as eu
import xml.etree.ElementTree as ET
from urllib.parse import urlparse
from zoneinfo import ZoneInfo

ROME = ZoneInfo("Europe/Rome")
REPO = os.path.dirname(os.path.abspath(__file__))
RX = re.compile(r"(?:(?:Mon|Tue|Wed|Thu|Fri|Sat|Sun), )?\b\d{1,2} (?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec) \d{4} \d\d:\d\d:\d\d (?:[+-]\d{4}|GMT|CEST|CET)"
                r"|\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:[+-]\d\d:?\d\d|Z)")
URL = re.compile(r"https?://[^\s<>\"'\]\[)(]+")

AUTO = {a["url"] for a in json.load(open(os.path.join(REPO, "fonti_auto.json")))}  # gestite da auto_feed.py (GitHub Actions)

def sources(d):
    out = []
    for f in glob.glob(d + "/**/*.json", recursive=True):
        x = json.load(open(f)); x = x.get("data", x)
        if "url" in x and "type" in x and x.get("enabled", True) and x["url"] not in AUTO:
            out.append(x)
    return sorted(out, key=lambda x: x["name"])

def feed(name):
    return ET.parse(os.path.join(REPO, name)).findall(".//item")

def norm(u):
    return u.split("?utm")[0].rstrip("/")

def hkey(u):
    return re.sub(r"^(www|feeds)\.", "", urlparse(u).netloc)

def state():
    known, th = set(), {}
    for i in feed("feed_notizie_totale.xml"):
        l = i.findtext("link"); known.add(norm(l))
        h = hkey(l); d = eu.parsedate_to_datetime(i.findtext("pubDate"))
        if d.tzinfo is None: d = d.replace(tzinfo=ROME)
        if h not in th or d > th[h]: th[h] = d
    return known, th

def parse_date(s):
    if s[:4].isdigit():
        d = dt.datetime.fromisoformat(s.replace("Z", "+00:00"))
    else:
        s = s.replace("CEST", "+0200").replace("CET", "+0100")
        d = eu.parsedate_to_datetime(s)
    if d.tzinfo is None: d = d.replace(tzinfo=ROME)
    return d

def clean(s):
    s = html.unescape(re.sub(r"<!\[CDATA\[|\]\]>|<[^>]+>", " ", s)).replace("\\", "")
    return re.sub(r"\s+", " ", s).strip()

def results():
    out = {}
    pat = os.path.expanduser("~/.claude/projects/*/*/tool-results/*fetch_content*.txt")
    for f in sorted(glob.glob(pat), key=os.path.getmtime):
        try:
            for r in json.load(open(f)).get("results", []): out[r["url"]] = r
        except ValueError: pass
    return out

def youtube(t):
    for block in t.split("yt:video:")[1:]:
        block = block.replace("\\", "")
        m = RX.search(block)
        if m: yield "https://www.youtube.com/watch?v=" + block[:11], parse_date(m[0]), clean(block[:m.start()])[-220:]

def is_valid_title(title, url):
    """Validate if title is acceptable (minimum length, not URL slug, etc)."""
    if not title or len(title) < 15:
        return False
    # Reject if title is just underscores or hyphens
    if re.sub(r"[_\-\s]", "", title) == "":
        return False
    # Reject if title is just one or two short words (likely incomplete)
    words = title.split()
    if len(words) <= 2 and all(len(w) < 8 for w in words):
        return False
    # Reject if too many underscores/hyphens (malformed)
    if title.count("_") > 3 or title.count("-") > 5:
        return False
    return True

def rss(t, host):
    t = t.replace("\\_", "_").replace("&amp;", "&")
    base = ".".join(host.split(".")[-2:])
    prev, used = 0, set()
    for m in RX.finditer(t):
        seg = t[prev:m.start()]; good = None
        for u in URL.finditer(seg):
            v = re.sub(r"/[0-9a-f]{24}[A-Z].*$", "/", u[0].rstrip(".,;")); p = urlparse(v)
            if (p.netloc.endswith(base) and len(p.path) > 12 and norm(v) not in used
                    and not re.search(r"wp-content|\.(jpg|png|gif|webp|ico)|/news/\?|__motogp/?$|/users/|/feed/?$|[?&]p=\d|#", v)):
                good = (v, u.start())
        if good:
            v, pos = good; used.add(norm(v))
            if "elperiodico" in host: v = v.split("?")[0]
            # Estrai titolo: cerca il testo più significativo prima dell'URL
            before = clean(seg[:pos])
            # Prendi il testo più recente (ultimi 220 car) che non sia un frammento HTML/menu
            title_before = before[-220:] if before else ""
            # Rimuovi comuni frammenti di menu/footer che finiscono prima dell'URL
            title_before = re.sub(r".*(?:homepage|newsroom|RSS bot|scritto da|published by|per|ricerca|notizie|news|archivio|archivos|MOTOGP|MOTOCICLISMO|Life is Racing|content/uploads[^|]*\|?)", "", title_before, flags=re.IGNORECASE).strip()

            # Se il titolo è vuoto, usa il testo prima dell'URL
            if not title_before or len(title_before) < 15:
                title_before = before[-160:] if before else ""

            # Estrai titolo dal testo dopo la data: prendi fino al primo "||" o fine della frase
            after_date = clean(t[m.end():m.end()+300])
            # Estrai fino al primo "||" o punto seguido da maiuscola/numero (fine frase logica)
            title_after_match = re.search(r"^([^|]{20,180}?)(?:\s+\|\||\.(?=\s+[A-Z0-9])|$)", after_date)
            title_after = title_after_match.group(1).strip() if title_after_match else ""

            # Scegli il titolo più significativo: preferisci quello dopo se è più pulito e non è un frammento
            if title_after and not re.search(r"^(content|http|www|\[|<|=)", title_after, re.IGNORECASE) and len(title_after) > 20:
                ctx = title_after
            elif title_before and not re.search(r"^(content|http|www|logo|\d+x\d+|transparent|\[|<|=)", title_before, re.IGNORECASE):
                ctx = title_before
            else:
                # Fallback: concatena comunque ma più pulito
                ctx = (title_after or title_before or clean(before)[-150:])[:160]

            # Validate title before yielding
            if is_valid_title(ctx, v):
                yield v, parse_date(m[0]), ctx
            prev = m.end()

def piano(d):
    S = sources(d)
    print("GRAB", subprocess.check_output(["date", "-R"], env={"TZ": "Europe/Rome"}).decode().strip())
    for s in S:
        print(f"- {s['name']} [{s['type']},{s['lang']},{s['list']},max {s['max']}] {s['url']}\n  criteri: {s.get('criteria') or '-'}" +
              (f"\n  hints: {s['hints']}" if s.get("hints") else ""))
    batches = []
    for s in (x for x in S if x["type"] != "search"):
        site = ".".join(urlparse(s["url"]).netloc.split(".")[-2:])
        links = s["type"] != "rss"
        for b in batches:
            if b[0] == links and len(b[1]) < 10 and site not in b[1]: b[1][site] = s["url"]; break
        else: batches.append((links, {site: s["url"]}))
    for links, b in batches:
        print("FETCH links=%s %s" % (str(links).lower(), json.dumps(list(b.values()))))

def nuovi(d):
    known, th = state(); R = results()
    floor = dt.datetime.now(ROME) - dt.timedelta(hours=48)
    for s in sources(d):
        if s["type"] == "search": continue
        r = R.get(s["url"])
        if not r: print(f"## {s['name']}: NON LETTA (risultato non su file: valutalo dalla risposta, o segnala)"); continue
        host = urlparse(s["url"]).netloc; t = r.get("text", ""); limit = th.get(hkey(s["url"]), floor)
        head = f"## {s['name']} (soglia {limit.astimezone(ROME):%d/%m %H:%M})"
        if s["type"] == "rss":
            items = list(youtube(t) if "youtube.com" in host else rss(t, host))
            if not items: print(head, "FORMATO NON INTERPRETATO, inizio testo:", clean(t)[:600]); continue
            new = {norm(u): (u, w, c) for u, w, c in items if w > limit and norm(u) not in known}
            new = sorted(new.values(), key=lambda x: x[1], reverse=True)[: s["max"] * 2]
            if new: print(head)
            for u, w, c in new: print(f"{eu.format_datetime(w.astimezone(ROME))} | {u}\n   {c}")
        elif "speedweek" in host:
            hits = [m for m in re.finditer(r"(\d\d\.\d\d\.\d{4}) - (\d\d:\d\d)", t)
                    if dt.datetime.strptime(m[1] + m[2], "%d.%m.%Y%H:%M").replace(tzinfo=ROME) > limit]
            if not hits: continue
            print(head); seen = set()
            for m in hits:
                c = clean(t[max(0, m.start()-220):m.end()])
                if m[0] not in seen and re.search(r"(Moto|Superbike|Supersport|Sportbike)[^.]{0,20}\d\d\.\d\d\.\d{4}", c): print("  ", c); seen.add(m[0])
            for u in dict.fromkeys(r.get("links", []) if seen else []):
                if re.search(r"/a/(moto(gp|2|3|e)|superbike|supersport|sportbike)", u) and norm(u) not in known: print("   LINK", u)
        else:
            links = list(dict.fromkeys(u for u in (r.get("links") or URL.findall(t)) if urlparse(u).netloc == host))
            if "motorsportmagazine" in host: links = [u for u in links if re.search(r"/articles/motorcycles/motogp/[^/]+/$", u)]
            if "motosprint" in host: links = [u for u in links if ("/news/" in u or "/foto/" in u) and not re.search(r"/(off-road|formula|auto)", u)]
            if "motojunior" in host: links = [u for u in links if re.search(r"/news/\d{4}/", u)]
            new = []
            for u in links:
                if norm(u) in known:
                    if "motosprint" in host: continue
                    break
                m = re.search(r"/(\d{4})/(\d\d)[/-](\d\d)", u)
                if m and dt.date(*map(int, m.groups())) < limit.astimezone(ROME).date(): continue
                new.append(u)
            if new: print(head, "senza orario: verifica la prima"); print("\n".join(new[: s["max"]]))
    print("## TITOLI it/en recenti nel filtrato (per la blacklist)")
    lang = {s["name"]: s["lang"] for s in sources(d)}
    rec = [i for i in feed("feed_notizie_filtrate.xml") if lang.get(i.findtext("category")) in ("it", "en")]
    for i in rec[:40]: print(f"{lang[i.findtext('category')]} | {i.findtext('title')}")

{"piano": piano, "nuovi": nuovi}[sys.argv[1]](sys.argv[2])
