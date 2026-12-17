#!/usr/bin/env python3
"""La parte del feed che resta al task Claude: smaltire la coda preparata da raccogli.py.

  python3 -I coda.py mostra
      Stampa in forma compatta le notizie in coda (cartella coda/), raggruppate per fonte con i
      criteri e gli hint della fonte, piu' i titoli it/en recenti del filtrato (per la regola
      blacklist). Salva in /tmp/coda_mostrata.json gli id mostrati.

  python3 -I coda.py applica DECISIONI.json
      DECISIONI.json = {"tieni": {"<id>": "<titolo finale, '' = invariato>", ...},
                        "filtrate": ["<id>", ...],
                        "extra": [{"title","link","pubDate","source","filtrate":true|false}, ...]}
      - "tieni": notizie da mettere nel feed totale (con titolo tradotto in inglese se serve);
      - "filtrate": quali di queste (o di quelle gia' nel totale) vanno anche nel filtrato;
      - "extra": notizie trovate dal task stesso (fonti lette con TinyFish, articoli originali).
      Tutto cio' che era mostrato e non e' in "tieni" viene scartato. Toglie dalla coda gli id
      mostrati, aggiorna i due feed con aggiorna_feed.py. Si puo' rilanciare dopo un git reset.

  python3 -I coda.py filtra URL [URL ...]
      Stampa solo gli URL non ancora nel feed totale (per le fonti lette con TinyFish).

  python3 -I coda.py sync CARTELLA
      Rigenera fonti.json dai file JSON del database "sources" (out_dir di ArtifactData).
"""
import glob, json, os, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
CODA = os.path.join(HERE, "coda")
MOSTRATA = "/tmp/coda_mostrata.json"
CAMPI = ["sid", "name", "type", "url", "lang", "list", "criteria", "hints", "enabled"]


def voci():
    for f in sorted(glob.glob(os.path.join(CODA, "*.json"))):
        for v in json.load(open(f, encoding="utf-8")):
            yield f, v


# oltre questa misura l'output del comando viene troncato: il resto aspetta il passaggio successivo
MAX_CODA, MAX_TITOLI = 15000, 8000


def mostra():
    fonti = {f["sid"]: f for f in json.load(open(os.path.join(HERE, "fonti.json"), encoding="utf-8"))}
    gruppi, ids = {}, []
    usati, restano = 0, set()
    for _, v in voci():
        if v["id"] in ids:
            continue
        f = fonti.get(v["sid"], {})
        peso = len(v["title"]) + len(v["link"]) + len(v.get("originale", "")) + 80
        if v["sid"] not in gruppi:
            peso += len(f.get("criteria", "")) + len(f.get("hints", "")) + 80
        if restano or (ids and usati + peso > MAX_CODA):
            restano.add(v["id"])
            continue
        usati += peso
        ids.append(v["id"])
        gruppi.setdefault(v["sid"], []).append(v)
    if not ids:
        print("CODA VUOTA")
    for sid, vv in gruppi.items():
        f = fonti.get(sid, {})
        print(f"## {f.get('name', sid)} [{f.get('lang')}, {f.get('list')}]"
              + (f" criteri: {f['criteria']}" if f.get("criteria") else "")
              + (f" | hint: {f['hints']}" if f.get("hints") else ""))
        for v in vv:
            flag = " [gia' nel totale: decidi solo il filtrato]" if v.get("in_totale") else ""
            if v.get("cat_ok") and not v.get("in_totale"):
                flag += " [categoria corse moto: va tenuta]"
            if v.get("originale"):
                flag += f" [tradotto da: {v['originale']}]"
            elif v.get("da_tradurre"):
                flag += " [DA TRADURRE in inglese]"
            print(f"{v['id']} | {v['pubDate'][5:22]}{' GRAB' if v.get('grab') else ''} | {v['title']} | {v['link']}{flag}")
    if restano:
        print(f"\nRESTANO IN CODA altre {len(restano)} notizie: dopo applica e push rilancia mostra.")
    regole = json.load(open(os.path.join(HERE, "fonti_regole.json"), encoding="utf-8"))
    manuali = [f for f in fonti.values() if f.get("enabled", True) and (regole.get(f["sid"], {}).get("claude")
               or (f["type"] in ("search", "html") and f["sid"] not in regole))]
    if manuali:
        print("\n## FONTI DA LEGGERE CON TINYFISH (la raccolta automatica non le gestisce)")
        for f in manuali:
            print(f"- {f['name']} [{f['type']}, {f['lang']}, {f['list']}] {f['url']}"
                  + (f" criteri: {f['criteria']}" if f.get("criteria") else "") + (f" | hint: {f['hints']}" if f.get("hints") else ""))
    p_stato = os.path.join(HERE, "stato_fonti.json")
    stato = json.load(open(p_stato, encoding="utf-8")) if os.path.exists(p_stato) else {}
    err = [f"- {fonti[k]['name'] if k in fonti else k}: {v.get('errori')} letture fallite di fila, ultima {v.get('ultimo_errore')}"
           for k, v in stato.items() if v.get("errori")]
    if err:
        print("\n## FONTI IN ERRORE nella raccolta automatica (da segnalare; se 3 o piu' errori, leggila con TinyFish)")
        print("\n".join(err))
    print("\n## TITOLI it/en del filtrato nelle ultime 36 ore (regola blacklist)")
    import xml.etree.ElementTree as ET
    from email.utils import parsedate_to_datetime
    from datetime import datetime, timedelta, timezone
    lingua = {f["name"]: f["lang"] for f in fonti.values()}
    lim = datetime.now(timezone.utc) - timedelta(hours=36)
    scritti = 0
    for i in ET.parse(os.path.join(HERE, "feed_notizie_filtrate.xml")).findall(".//item"):
        try:
            if lingua.get(i.findtext("category")) in ("it", "en") and parsedate_to_datetime(i.findtext("pubDate")) > lim:
                scritti += len(i.findtext("title")) + 3
                if scritti > MAX_TITOLI:
                    break
                print("-", i.findtext("title"))
        except Exception:
            pass
    json.dump(ids, open(MOSTRATA, "w"))


def vecchio(u):
    """True se l'URL ha una data /AAAA/MM/GG/ di oltre 4 giorni fa (Europe/Rome): stessa eta' massima di raccogli.py."""
    import datetime, re
    from zoneinfo import ZoneInfo
    m = re.search(r"/(20\d\d)[/-](\d\d)[/-](\d\d)(?:[/-]|$)", u)
    if not m:
        return False
    try:
        d = datetime.date(*map(int, m.groups()))
    except ValueError:
        return False
    return d < datetime.datetime.now(ZoneInfo("Europe/Rome")).date() - datetime.timedelta(days=4)


def applica(path):
    dec = json.load(open(path, encoding="utf-8"))
    ids = set(json.load(open(MOSTRATA)))
    tieni, fil = dec.get("tieni", {}), set(dec.get("filtrate", []))
    tot, filt, visti, scarti = [], [], set(), []
    for f, v in voci():
        if v["id"] not in ids or v["id"] in visti:
            continue
        visti.add(v["id"])
        voce = {"title": (tieni.get(v["id"]) or v["title"]).strip(), "link": v["link"], "pubDate": v["pubDate"], "source": v["source"]}
        if v["id"] in tieni and not v.get("in_totale"):
            tot.append(voce)
        if v["id"] in fil and (v["id"] in tieni or v.get("in_totale")):
            filt.append(voce)
        motivo = ("scartata dal task" if v["id"] not in tieni and not v.get("in_totale")
                  else "fuori dal filtrato" if v["id"] not in fil else "")
        if motivo:
            scarti.append({"fonte": v["source"], "titolo": voce["title"], "link": v["link"], "motivo": motivo})
    for x in dec.get("extra", []):
        if x["source"] != "MotoMatters" and vecchio(x["link"]):
            print("scartata (data nell'URL di oltre 4 giorni fa):", x["link"])
            continue
        voce = {k: x[k] for k in ("title", "link", "pubDate", "source")}
        tot.append(voce)
        if x.get("filtrate"):
            filt.append(voce)
    for f in glob.glob(os.path.join(CODA, "*.json")):
        resto = [v for v in json.load(open(f, encoding="utf-8")) if v["id"] not in ids]
        if resto:
            json.dump(resto, open(f, "w", encoding="utf-8"), ensure_ascii=False, indent=0)
        else:
            os.remove(f)
    import aggiorna_feed
    if scarti:
        aggiorna_feed.registra_scarti(scarti)
    if tot or filt:
        tmp = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8")
        json.dump({"totale": tot, "filtrate": filt}, tmp, ensure_ascii=False)
        tmp.close()
        aggiorna_feed.main(tmp.name)
    print(f"coda: {len(visti)} valutate, {len(tot)} nel totale, {len(filt)} nel filtrato")


def filtra(urls):
    """Stampa solo gli URL non ancora presenti nel feed totale."""
    import xml.etree.ElementTree as ET
    sys.path.insert(0, HERE)
    from raccogli import norm
    noti = {norm(i.findtext("link") or "") for i in ET.parse(os.path.join(HERE, "feed_notizie_totale.xml")).findall(".//item")}
    for u in dict.fromkeys(urls):
        if norm(u) not in noti and not vecchio(u):
            print(u)


def sync(cartella):
    # accetta una cartella di file .json (uno per fonte) oppure il file di db_list (un oggetto JSON per riga)
    out, docs = [], []
    files = [cartella] if os.path.isfile(cartella) else glob.glob(os.path.join(cartella, "**", "*"), recursive=True)
    for f in files:
        if not os.path.isfile(f):
            continue
        testo = open(f, encoding="utf-8").read()
        try:
            docs.append(json.loads(testo))
        except ValueError:
            for riga in testo.splitlines():
                try:
                    docs.append(json.loads(riga))
                except ValueError:
                    pass
    for x in docs:
        x = x.get("data", x) if isinstance(x, dict) else x
        if isinstance(x, dict) and "url" in x and "type" in x:
            out.append({k: x.get(k, True if k == "enabled" else "") for k in CAMPI})
    if not out:
        sys.exit("nessuna fonte trovata: fonti.json non modificato")
    out.sort(key=lambda x: x["sid"])
    p = os.path.join(HERE, "fonti.json")
    vecchio = open(p, encoding="utf-8").read() if os.path.exists(p) else ""
    nuovo = json.dumps(out, ensure_ascii=False, indent=1) + "\n"
    if nuovo != vecchio:
        open(p, "w", encoding="utf-8").write(nuovo)
        print(f"fonti.json aggiornato ({len(out)} fonti)")
    else:
        print("fonti.json invariato")


if __name__ == "__main__":
    sys.path.insert(0, HERE)
    cmd = sys.argv[1]
    {"mostra": lambda: mostra(), "applica": lambda: applica(sys.argv[2]), "sync": lambda: sync(sys.argv[2]),
     "filtra": lambda: filtra(sys.argv[2:])}[cmd]()
