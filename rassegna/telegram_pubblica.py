#!/usr/bin/env python3
"""Pubblica la #rassegnastampa sul canale Telegram.

Legge il Google Doc 'Rassegna moto - notizie inedite' (export in testo semplice,
il documento deve essere visibile a chiunque abbia il link), lo trasforma nel
formato dei post del canale e lo invia con il bot.

Variabili d'ambiente:
  TELEGRAM_BOT_TOKEN  token del bot (secret del repo)
  TELEGRAM_CHAT_ID    canale, default @moto_notizie
  DOC_ID              ID del Google Doc
  FORZA               "1" per pubblicare anche se oggi e' gia' stata pubblicata
  PROVA               "1" per stampare il testo senza inviarlo
"""
import json, os, re, sys, urllib.parse, urllib.request
from datetime import datetime
from zoneinfo import ZoneInfo

HERE = os.path.dirname(os.path.abspath(__file__))
REGISTRO = os.path.join(HERE, "telegram_ultima.json")
CANALE = "https://t.me/moto_notizie"
SUBSTACK = "https://motonotizie.substack.com"
MESI = ["gennaio", "febbraio", "marzo", "aprile", "maggio", "giugno", "luglio",
        "agosto", "settembre", "ottobre", "novembre", "dicembre"]
LIMITE = 4000  # Telegram accetta al massimo 4096 caratteri per messaggio


def scarica_doc(doc_id):
    url = f"https://docs.google.com/document/d/{doc_id}/export?format=txt"
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=60) as r:
        testo = r.read().decode("utf-8-sig")
    if "<html" in testo[:500].lower():
        sys.exit("Il documento non e' pubblico: condividilo come 'Chiunque abbia il link - Visualizzatore'.")
    return testo


def componi(testo, oggi):
    righe = [r.strip() for r in testo.replace("\r", "").split("\n")]
    righe = [r for r in righe if not r.lower().startswith("ultimo feed valutato")]
    # togli l'intestazione del documento: la ricostruiamo sempre con la data di oggi
    corpo, saltando = [], True
    for r in righe:
        if saltando and (r == "" or r.lower() == "#rassegnastampa" or "t.me/moto_notizie" in r
                         or "substack.com" in r or re.fullmatch(r"\d{1,2} \w+ \d{4}", r)):
            continue
        saltando = False
        corpo.append(r)
    # blocchi per sezione: un titolo senza link seguito da coppie titolo + link
    blocchi, cur = [], []
    for r in corpo:
        if r == "":
            if cur: blocchi.append(cur); cur = []
        else:
            cur.append(r)
    if cur: blocchi.append(cur)
    blocchi = [b for b in blocchi if any(x.startswith("http") for x in b)]
    if not blocchi:
        return None
    data = f"{oggi.day} {MESI[oggi.month - 1]} {oggi.year}"
    intest = "\n".join(["#rassegnastampa", data, CANALE, SUBSTACK])
    return intest, ["\n".join(b) for b in blocchi]


def messaggi(intest, blocchi):
    out, cur = [], intest
    for b in blocchi:
        if len(cur) + 2 + len(b) > LIMITE:
            out.append(cur); cur = b
        else:
            cur += "\n\n" + b
    out.append(cur)
    return out


def da_file(oggi):
    """Bozza approvata dalla pagina 'Rassegna del mattino', gia' nel formato finale."""
    f = os.path.join(HERE, "telegram", "da_pubblicare.txt")
    righe = open(f, encoding="utf-8").read().replace("\r", "").split("\n")
    if not righe or righe[0].strip() != f"DATA: {oggi.isoformat()}":
        print(f"La bozza nel file non e' di oggi ({righe[0] if righe else 'vuoto'}): non pubblico.")
        return None
    testo = "\n".join(righe[1:]).strip()
    blocchi = [b.strip() for b in testo.split("\n\n") if b.strip()]
    return messaggi(blocchi[0], blocchi[1:]) if blocchi else None


def invia(token, chat, testo):
    dati = urllib.parse.urlencode({
        "chat_id": chat, "text": testo,
        "link_preview_options": json.dumps({"is_disabled": True}),
    }).encode()
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    try:
        with urllib.request.urlopen(url, data=dati, timeout=60) as r:
            risp = json.load(r)
    except urllib.error.HTTPError as e:
        sys.exit(f"Telegram ha rifiutato il messaggio: {e.read().decode()}")
    if not risp.get("ok"):
        sys.exit(f"Telegram ha rifiutato il messaggio: {risp}")
    return risp["result"]["message_id"]


def main():
    oggi = datetime.now(ZoneInfo("Europe/Rome")).date()
    prova = os.environ.get("PROVA") == "1"
    ids = []  # messaggi di oggi gia' inviati da un tentativo precedente
    if os.path.exists(REGISTRO) and os.environ.get("FORZA") != "1" and not prova:
        reg = json.load(open(REGISTRO))
        if reg.get("data") == oggi.isoformat():
            ids = reg.get("message_id", [])
            if len(ids) >= reg.get("totale", len(ids)):
                print("Rassegna di oggi gia' pubblicata: niente da fare (usa FORZA=1 per ripubblicare).")
                return
    if os.environ.get("SORGENTE") == "file":
        testi = da_file(oggi)
        if not testi:
            return
    else:
        risultato = componi(scarica_doc(os.environ["DOC_ID"]), oggi)
        if not risultato:
            print("Nessuna notizia nel documento: non pubblico nulla.")
            return
        testi = messaggi(*risultato)
    if prova:
        print("\n\n----- messaggio successivo -----\n\n".join(testi))
        return
    token = os.environ["TELEGRAM_BOT_TOKEN"]
    chat = os.environ.get("TELEGRAM_CHAT_ID") or "@moto_notizie"
    for t in testi[len(ids):]:
        ids.append(invia(token, chat, t))
        # subito su disco: se un invio successivo fallisce, il nuovo tentativo riparte da quello
        json.dump({"data": oggi.isoformat(), "message_id": ids, "totale": len(testi)}, open(REGISTRO, "w"))
    os.makedirs(os.path.join(HERE, "telegram", "archivio"), exist_ok=True)
    with open(os.path.join(HERE, "telegram", "archivio", f"{oggi.isoformat()}.txt"), "w", encoding="utf-8") as f:
        f.write("\n\n".join(testi) + "\n")
    print(f"Pubblicata la rassegna del {oggi} ({len(ids)} messaggi).")


if __name__ == "__main__":
    main()
