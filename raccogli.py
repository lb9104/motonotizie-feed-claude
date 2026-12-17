#!/usr/bin/env python3
"""Raccolta automatica delle notizie da tutte le fonti (gira su GitHub Actions, senza Claude).

Fonti: fonti.json (copia del database "sources" della pagina Centrale Feed Moto)
Regole tecniche per fonte: fonti_regole.json (come leggere la pagina, filtri sugli URL, ecc.)
Stato: stato_fonti.json (link gia' visti per fonte, errori)

Per ogni fonte abilitata (tranne type "search", che resta al task Claude):
  - legge RSS/Atom, sitemap o pagina HTML e ricava titolo, link e data;
  - scarta link gia' nel feed o gia' visti, applica i filtri sugli URL;
  - notizie "dirette" (fonte whitelist, lingua it/en, nessun criterio da valutare o regola auto)
    -> entrano subito in feed_notizie_totale.xml e feed_notizie_filtrate.xml;
  - fonti blacklist in it/en senza criteri -> entrano subito nel totale, e vanno in coda solo
    per decidere il filtrato;
  - tutto il resto (titoli da tradurre, criteri tematici, blacklist) -> coda/AAAAMMGG-HHMM.json,
    che il task Claude smaltisce ogni 3 ore con coda.py.

Uso: python3 -I raccogli.py [--prova]   (--prova: non scrive nulla, stampa un resoconto per fonte)
"""
import hashlib, html, json, os, re, sys, tempfile, urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime, format_datetime
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit, parse_qsl, urlencode
from zoneinfo import ZoneInfo

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
ROMA = ZoneInfo("Europe/Rome")
FUORISTRADA = re.compile(r"(?i)\b(motocross|mxgp|mx2|supercross|enduro|endurocross|superenduro|hard ?enduro|trial|trials|x-?trial|dakar|rally-raid|rally raid|flat ?track|speedway|fmx|isde|mxon|off-?road|fuoristrada)\b")
# filtro senza token per le fonti blacklist senza criteri, su titolo, sommario e categorie/tag:
# fuori solo se parla di auto e non nomina mai le moto
AUTO = re.compile(r"(?i)\b(f[oó]rmula[ -]?(1|2|3|4|e|uno|one)|formel[ -]?(1|e)|F1|WEC|DTM|WRC|nascar|indycar|hypercar|monoplaza|monoposto|cuatro ruedas|quattro ruote|automovilismo|automobilismo)\b")
MOTO = re.compile(r"(?i)\b(motos?|moto ?gp|moto[23e]|motocicl\w*|motorrad\w*|motorbikes?|motorcycl\w*|motociclist\w*|centauros?|superbikes?|wsbk|sbk|supersport|sportbike|ducati|aprilia|ktm|m[aá]rquez|bagnaia|bezzecchi|acosta|quartararo|razgatlioglu|bulega|rossi)\b")
# regola dell'utente (17/12/2026): categorie e tag comandano; se collocano la notizia nelle corse di moto non va filtrata
RACING = re.compile(r"(?i)\b(moto ?gp|moto[23e]|superbikes?|wsbk|sbk|supersport|sportbike|worldwcr|bsb)\b")
ATOM = "{http://www.w3.org/2005/Atom}"
NEWS = "{http://www.google.com/schemas/sitemap-news/0.9}"
SM = "{http://www.sitemaps.org/schemas/sitemap/0.9}"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
TRACK = {"utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content", "fbclid", "gclid", "ref"}
PROVA = "--prova" in sys.argv
ADESSO = datetime.now(ROMA).replace(second=0, microsecond=0)


def norm(u):
    s = urlsplit(u.strip())
    host = s.netloc.lower()
    host = host[4:] if host.startswith("www.") else host
    q = urlencode([(k, v) for k, v in parse_qsl(s.query) if k.lower() not in TRACK])
    return host + s.path.rstrip("/") + ("?" + q if q else "")


def quando(s):
    s = (s or "").strip()
    if not s:
        return None
    try:
        d = parsedate_to_datetime(s.replace("CEST", "+0200").replace("CET", "+0100"))
    except Exception:
        try:
            d = datetime.fromisoformat(s.replace("Z", "+00:00"))
        except Exception:
            return None
    return d if d.tzinfo else d.replace(tzinfo=ROMA)


def testo(s):
    s = html.unescape(re.sub(r"<[^>]+>", " ", s or ""))
    return re.sub(r"\s+", " ", s).strip()


def scarica(url):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "*/*", "Accept-Language": "it,en;q=0.8"})
    with urllib.request.urlopen(req, timeout=40) as r:
        return r.read()


def etichette(nomi):
    """Categorie/tag di un articolo come testo ("Motori/Motociclismo/MotoGP_news" -> parole separate)."""
    return re.sub(r"[/_]+", " ", " ".join(testo(n) for n in nomi if n))


def da_rss(raw, base):
    root = ET.fromstring(raw)
    for it in root.iter("item"):
        cat = etichette(c.text for c in it.findall("category"))
        yield testo(it.findtext("title")), html.unescape(it.findtext("link") or "").strip(), quando(
            it.findtext("pubDate") or it.findtext("{http://purl.org/dc/elements/1.1/}date")), testo(it.findtext("description")), cat
    for e in root.iter(ATOM + "entry"):
        l = next((x.get("href") for x in e.findall(ATOM + "link") if x.get("rel", "alternate") == "alternate"), "")
        cat = etichette(c.get("term") for c in e.findall(ATOM + "category"))
        yield testo(e.findtext(ATOM + "title")), l, quando(e.findtext(ATOM + "published") or e.findtext(ATOM + "updated")), testo(e.findtext(ATOM + "summary")), cat


def da_sitemap(raw, base):
    root = ET.fromstring(raw)
    for u in root.iter(SM + "url"):
        loc = (u.findtext(SM + "loc") or "").strip()
        n = u.find(NEWS + "news")
        tit = testo(n.findtext(NEWS + "title")) if n is not None else ""
        d = quando((n.findtext(NEWS + "publication_date") if n is not None else None) or u.findtext(SM + "lastmod"))
        yield tit, loc, d, ""


class Ancore(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out, self.cur = [], None

    def handle_starttag(self, tag, attrs):
        if tag == "a":
            self.cur = [dict(attrs).get("href") or "", [], dict(attrs).get("title") or ""]

    def handle_data(self, data):
        if self.cur is not None:
            self.cur[1].append(data)

    def handle_endtag(self, tag):
        if tag == "a" and self.cur is not None:
            self.out.append((self.cur[0], re.sub(r"\s+", " ", "".join(self.cur[1])).strip() or self.cur[2].strip()))
            self.cur = None


def da_html(raw, base):
    p = Ancore()
    p.feed(raw.decode("utf-8", "replace"))
    migliori = {}
    for href, t in p.out:
        if not href or href.startswith(("#", "javascript:", "mailto:")):
            continue
        u = urljoin(base, href)
        if len(t) > len(migliori.get(u, "")):
            migliori[u] = t
    for u, t in migliori.items():
        m = re.search(r"/(20\d\d)[/-](\d\d)[/-](\d\d)(?:[/-]|$)", u)
        # la data nell'URL serve solo a scartare le notizie vecchie: l'orario resta quello della raccolta
        d = datetime(int(m[1]), int(m[2]), int(m[3]), 23, 59, tzinfo=ROMA) if m else None
        yield t, u, d, ""


def da_fim(raw, base):
    """Schede di https://www.fim-moto.com/en/search: <time datetime> seguito dal link con title."""
    h = raw.decode("utf-8", "replace")
    for m in re.finditer(r'<time datetime="(\d{4}-\d\d-\d\d)"(?:(?!<time ).)*?<a ([^>]*news-detail/article[^>]*)>', h, re.S):
        a = dict(re.findall(r'(\w+)="([^"]*)"', m[2]))
        d = datetime.fromisoformat(m[1]).replace(hour=23, minute=59, tzinfo=ROMA)
        yield testo(a.get("title")), urljoin(base, a.get("href", "")), d, ""


def da_motojunior(raw, base):
    """API JSON usata da https://fimmotojunior.com/news (la pagina si disegna in JavaScript)."""
    for n in json.loads(raw)["data"]:
        d = quando(n.get("created_at"))
        yield testo(n.get("title")), f"https://fimmotojunior.com/news/{d.year}/{n['slug']}", d, ""


TRADOTTI = {"chiamate": 0, "errori": 0, "stop": False}


def traduci(t, lingua):
    """Titolo in inglese con MyMemory (gratuito). None se non riesce: allora traduce il task Claude.
    Senza email il limite e' circa 5.000 caratteri al giorno; con il secret MYMEMORY_EMAIL ~50.000."""
    if TRADOTTI["stop"] or lingua in ("it", "en"):
        return None
    sorgente = {"es": "es", "de": "de", "nl": "nl", "fr": "fr", "pt": "pt", "ca": "ca"}.get(lingua)
    if not sorgente:
        return None
    par = {"q": t[:450], "langpair": f"{sorgente}|en"}
    if os.environ.get("MYMEMORY_EMAIL"):
        par["de"] = os.environ["MYMEMORY_EMAIL"]
    try:
        TRADOTTI["chiamate"] += 1
        r = json.load(urllib.request.urlopen("https://api.mymemory.translated.net/get?" + urlencode(par), timeout=20))
        tr = html.unescape(r["responseData"]["translatedText"] or "").strip()
        if int(r.get("responseStatus", 200)) != 200 or not tr or "MYMEMORY WARNING" in tr.upper() or tr.upper() == t.upper():
            raise ValueError(tr[:80] or "vuota")
        return tr
    except Exception as e:
        TRADOTTI["errori"] += 1
        if "429" in str(e) or "WARNING" in str(e).upper():
            TRADOTTI["stop"] = True  # quota esaurita: il resto lo traduce il task Claude
        return None


LETTORI = {"rss": da_rss, "sitemap": da_sitemap, "html": da_html, "fim": da_fim, "motojunior": da_motojunior}
SOLO_DATA = (da_html, da_fim)  # danno il giorno ma non l'ora


def main():
    fonti = json.load(open(os.path.join(HERE, "fonti.json"), encoding="utf-8"))
    regole = json.load(open(os.path.join(HERE, "fonti_regole.json"), encoding="utf-8"))
    p_stato = os.path.join(HERE, "stato_fonti.json")
    stato = json.load(open(p_stato, encoding="utf-8")) if os.path.exists(p_stato) else {}
    feed = ET.parse(os.path.join(HERE, "feed_notizie_totale.xml")).findall(".//item")
    noti = {norm(i.findtext("link") or "") for i in feed}
    dirette, coda, report, scarti = [], [], [], []
    for f in fonti:
        r = regole.get(f["sid"], {})
        if not f.get("enabled", True) or r.get("salta") or r.get("claude") or (f.get("type") in ("search", "html") and not r):
            continue
        lettore = LETTORI.get(r.get("parser") or f["type"], da_html)
        url = r.get("url") or f["url"]
        st = stato.setdefault(f["sid"], {"visti": [], "errori": 0})
        try:
            items = list(lettore(scarica(url), url))
            if not items:
                raise ValueError("nessuna notizia riconosciuta: la pagina ha cambiato struttura?")
        except Exception as e:
            st["errori"] = st.get("errori", 0) + 1
            st["ultimo_errore"] = f"{ADESSO:%d/%m %H:%M} {type(e).__name__}: {str(e)[:120]}"
            report.append(f"ERRORE {f['name']}: {st['ultimo_errore']}")
            continue
        if f["sid"] in os.environ.get("DUMP", "").split(","):
            report.append(f"DUMP {f['name']} ({len(items)}):\n    " + "\n    ".join(f"{t[:70]} | {l}" for t, l, *_ in items[:80]))
        tinc = re.compile(r["titolo_includi"], re.I) if r.get("titolo_includi") else None
        inc = re.compile(r["includi"]) if r.get("includi") else None
        esc = re.compile(r["escludi"]) if r.get("escludi") else None
        visti, aggiunti = set(st["visti"]), []
        prima_volta = not st["visti"]
        nuovi, letti = [], 0
        for tit, link, d, sommario, *resto in items:
            if not link or not link.startswith("http"):
                continue
            if r.get("solo_dominio", True) and norm(link).split("/")[0].split(".")[-2:] != norm(url).split("/")[0].split(".")[-2:]:
                continue
            if (inc and not inc.search(link)) or (esc and esc.search(link)):
                continue
            cat = resto[0] if resto else ""
            cat_ok = bool(RACING.search(cat)) and not FUORISTRADA.search(cat)
            if len(tit) < r.get("titolo_min", 15) or (tinc and not cat_ok and not tinc.search(tit + " " + link)):
                continue
            letti += 1
            k = norm(link)
            if k in noti or k in visti:
                continue
            visti.add(k); aggiunti.append(k)
            if prima_volta and d is None:
                continue  # prima lettura di una pagina senza date: segna i link come visti e basta
            solo_data = lettore in SOLO_DATA
            # al massimo 4 giorni (2 alla prima lettura di una fonte); MotoMatters non va mai saltata
            eta = timedelta(days=2 if prima_volta else 4)
            if d is not None and not r.get("mai_saltare") and d < ADESSO - eta:
                continue
            tutto = f"{tit} {sommario} {cat}"
            if f["list"] == "black" and not f.get("criteria") and not cat_ok and AUTO.search(tutto) and not MOTO.search(tutto):
                scarti.append({"fonte": f["name"], "titolo": tit, "link": link.strip(), "motivo": "filtro auto dello script"})
                continue
            nuovi.append({"title": tit, "link": link.strip(), "d": None if solo_data else d, "cat_ok": cat_ok})
        # pagina letta ma nessun link riconosciuto: la struttura e' cambiata (con titolo_includi lo zero e' normale)
        if not letti and inc and not tinc:
            st["errori"] = st.get("errori", 0) + 1
            st["ultimo_errore"] = f"{ADESSO:%d/%m %H:%M} nessuna notizia riconosciuta: la pagina ha cambiato struttura?"
            report.append(f"ERRORE {f['name']}: {st['ultimo_errore']}")
            continue
        st["visti"] = (st["visti"] + aggiunti)[-600:]
        st["errori"] = 0
        st["ultimo_ok"] = f"{ADESSO:%d/%m %H:%M}"
        nuovi.sort(key=lambda x: x["d"] or ADESSO, reverse=True)
        diretta = f["list"] == "white" and f["lang"] in ("it", "en") and (not f.get("criteria") or r.get("auto"))
        # regola dell'utente (10/12/2026): niente fuoristrada nel filtrato senza una valutazione -> in coda
        fuori = [x for x in nuovi if not x["cat_ok"] and FUORISTRADA.search(x["title"] + " " + x["link"])] if diretta else []
        straniera = f["lang"] not in ("it", "en")
        lingua = r.get("lingua") or f["lang"]
        for x in nuovi:  # regola dell'utente (17/12/2026): nessun massimo per fonte
            pd = format_datetime((x["d"] or ADESSO).astimezone(ROMA))
            tr = traduci(x["title"], lingua) if straniera and not PROVA else None
            voce = {"title": tr or x["title"], "link": x["link"], "pubDate": pd, "source": f["name"]}
            # blacklist senza criteri: il titolo e' gia' in it/en (o tradotto) -> subito nel totale, al task solo il filtrato
            # con la categoria giusta i criteri della fonte sono gia' soddisfatti
            solo_filtrato = f["list"] == "black" and (not f.get("criteria") or x["cat_ok"]) and (not straniera or tr is not None)
            if (diretta or (x["cat_ok"] and f["list"] == "white" and not straniera)) and x not in fuori:
                dirette.append(voce)
            else:
                coda.append({**voce, **({"originale": x["title"]} if tr else {}), "id": hashlib.sha1(norm(x["link"]).encode()).hexdigest()[:7], "sid": f["sid"],
                             "lang": f["lang"], "list": f["list"], "grab": x["d"] is None, "in_totale": solo_filtrato,
                             "da_tradurre": straniera and tr is None, "cat_ok": x["cat_ok"]})
                if solo_filtrato:
                    dirette.append({**voce, "_solo_totale": True})
        report.append(f"{f['name']}: letti {letti}, nuovi {len(nuovi)} ({'diretti' if diretta else 'in coda'})"
                      + (" [prima lettura]" if prima_volta else "")
                      + ("" if not PROVA else "\n    " + "\n    ".join(f"{t[:90]} | {l}" for t, l, *_ in items[:3])))
    if TRADOTTI["chiamate"]:
        report.append(f"Traduzioni MyMemory: {TRADOTTI['chiamate'] - TRADOTTI['errori']} riuscite, {TRADOTTI['errori']} fallite"
                      + (" (quota esaurita: il resto lo traduce il task)" if TRADOTTI["stop"] else ""))
    print("\n".join(report))
    if PROVA:
        for x in scarti:
            print(f"  filtrata {x['fonte']}: {x['titolo'][:90]}")
        print(f"\nTOTALE dirette {len(dirette)}, in coda {len(coda)}")
        for x in coda[:40]:
            print(f"  coda {x['source']}: {x['title'][:90]}")
        return
    if scarti:
        import aggiorna_feed
        aggiorna_feed.registra_scarti(scarti)
    json.dump(stato, open(p_stato, "w", encoding="utf-8"), ensure_ascii=False, indent=0)
    if coda:
        os.makedirs(os.path.join(HERE, "coda"), exist_ok=True)
        json.dump(coda, open(os.path.join(HERE, "coda", f"{datetime.now(ROMA):%Y%m%d-%H%M%S}.json"), "w", encoding="utf-8"),
                  ensure_ascii=False, indent=0)
    tot = [{k: v for k, v in x.items() if k != "_solo_totale"} for x in dirette]
    fil = [{k: v for k, v in x.items() if k != "_solo_totale"} for x in dirette if not x.get("_solo_totale")]
    if tot:
        import aggiorna_feed
        tmp = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8")
        json.dump({"totale": tot, "filtrate": fil}, tmp, ensure_ascii=False)
        tmp.close()
        aggiorna_feed.main(tmp.name)


if __name__ == "__main__":
    main()
