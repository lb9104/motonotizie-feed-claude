#!/usr/bin/env python3
"""Crea su Substack la bozza (o pubblica) dell'articolo della rassegna. Gira su GitHub Actions (substack.yml).

Legge rassegna/substack/AAAA-MM-GG.md (il piu' recente senza esito), con intestazione:
    ---
    titolo: Rassegna moto del 10 dicembre 2026
    sottotitolo: ...
    ---
    testo in Markdown (## sezioni, ### notizie, paragrafi, [link](url))
Accesso (secrets del repo): SUBSTACK_COOKIES = cookie del browser ("substack.sid=..."), oppure
SUBSTACK_EMAIL + SUBSTACK_PASSWORD. SUBSTACK_PUBBLICA = "1" per pubblicare invece di lasciare in bozza
(di default resta in bozza). Scrive l'esito in rassegna/substack/AAAA-MM-GG.esito.json.
"""
import glob, json, os, re, sys
from substack import Api

PUB = "https://motonotizie.substack.com"
HERE = os.path.dirname(os.path.abspath(__file__))


def leggi(f):
    t = open(f, encoding="utf-8").read()
    m = re.match(r"^---\n(.*?)\n---\n(.*)$", t, re.S)
    meta = dict(re.findall(r"^(\w+):\s*(.*)$", m.group(1), re.M)) if m else {}
    return meta, (m.group(2) if m else t).strip()


def main():
    da_fare = [f for f in sorted(glob.glob(os.path.join(HERE, "substack", "????-??-??.md")))
               if not os.path.exists(f[:-3] + ".esito.json")]
    if not da_fare:
        print("niente da fare"); return
    f = da_fare[-1]
    meta, testo = leggi(f)
    esito = {"file": os.path.basename(f)}
    try:
        if os.environ.get("SUBSTACK_COOKIES"):
            api = Api(cookies_string=os.environ["SUBSTACK_COOKIES"], publication_url=PUB)
        elif os.environ.get("SUBSTACK_EMAIL") and os.environ.get("SUBSTACK_PASSWORD"):
            api = Api(email=os.environ["SUBSTACK_EMAIL"], password=os.environ["SUBSTACK_PASSWORD"], publication_url=PUB)
        else:
            raise RuntimeError("mancano i secrets SUBSTACK_COOKIES oppure SUBSTACK_EMAIL e SUBSTACK_PASSWORD")
        pubblica = os.environ.get("SUBSTACK_PUBBLICA") == "1" or meta.get("pubblica", "").lower() in ("si", "sì", "true", "1")
        r = api.create_draft_from_markdown(title=meta.get("titolo") or "Rassegna moto", subtitle=meta.get("sottotitolo", ""),
                                           markdown=testo, publish=pubblica, send=pubblica)
        d = r.get("draft") or {}
        esito.update({"ok": True, "pubblicata": pubblica, "draft_id": d.get("id"),
                      "modifica": f"{PUB}/publish/post/{d.get('id')}", "slug": d.get("slug")})
    except Exception as e:
        esito.update({"ok": False, "errore": f"{type(e).__name__}: {str(e)[:500]}"})
    json.dump(esito, open(f[:-3] + ".esito.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(json.dumps(esito, ensure_ascii=False))
    if not esito["ok"]:
        sys.exit(1)


if __name__ == "__main__":
    main()
