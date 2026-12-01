"""Lettura SOLO LETTURA di un canale Telegram (anche privato) con il TUO account, tramite Telethon. Non invia messaggi, non entra in altri canali, non apre ordini.

Ogni messaggio va in journal/canale_messaggi.csv; quelli che sembrano un segnale e si leggono (src.mt5_orders.parse_signal) vanno anche in journal/canale_segnali.csv
(orario UTC, simbolo, direzione, entry, SL, TP1/2/3, testo). Così il canale si misura per settimane prima di usarlo con soldi veri.

Prima volta: crea l'app su https://my.telegram.org (API development tools) e metti in config.env TELEGRAM_API_ID e TELEGRAM_API_HASH. Al primo avvio Telegram manda un codice
nell'app: il file di sessione journal/telegram.session resta sul PC (è come una chiave del tuo account: mai su Git, mai condiviso).

Uso: python -m src.telegram_reader --elenca                      (elenca chat e canali con il loro id)
     python -m src.telegram_reader --canale "Nome o id" --storico 200   (scarica gli ultimi 200 messaggi)
     python -m src.telegram_reader --canale "Nome o id"                  (resta in ascolto dei nuovi messaggi)
"""
import argparse
import csv
import re
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

from src.mt5_orders import clean_text, looks_like_signal, parse_signal

JOURNAL = Path(os.environ.get("JOURNAL_DIR", "journal"))
MSG_CSV = JOURNAL / "canale_messaggi.csv"
SIG_CSV = JOURNAL / "canale_segnali.csv"
SESSION = str(JOURNAL / "telegram")                                  # Telethon aggiunge .session
MSG_COLS = ["time_utc", "msg_id", "testo"]
SIG_COLS = ["time_utc", "msg_id", "symbol", "side", "entry", "sl", "tp1", "tp2", "tp3", "inferred", "errore", "testo"]


def _append(path: Path, cols: list, row: dict) -> None:
    JOURNAL.mkdir(exist_ok=True)
    new = not path.exists()
    with path.open("a", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
        if new:
            w.writeheader()
        w.writerow(row)


def write_status(**kw) -> None:
    """Stato del collegamento al canale, letto da Gestione Conti (journal/canale_stato.json). Si aggiornano solo i campi passati."""
    import json
    import time
    f = JOURNAL / "canale_stato.json"
    try:
        cur = json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        cur = {}
    cur.update(kw, ts=time.time())
    try:
        JOURNAL.mkdir(exist_ok=True)
        f.write_text(json.dumps(cur, ensure_ascii=False), encoding="utf-8")
    except OSError:
        pass


def seen_ids() -> set:
    if not MSG_CSV.exists():
        return set()
    with MSG_CSV.open(encoding="utf-8") as f:
        return {r["msg_id"] for r in csv.DictReader(f)}


RES_CSV = JOURNAL / "canale_esiti.csv"
RES_COLS = ["time_utc", "msg_id", "reply_to", "tipo", "pips", "testo"]


def parse_result(text: str):
    """Messaggi di esito di Cedric: «✅ TP1 HIT +50pips», «✅ TP2 HIT +100pips», «❌ STOP LOSS -150pips». Ritorna (tipo, pips) con tipo tp1/tp2/tp3/sl, oppure None."""
    import re
    t = clean_text(text or "")
    m = re.search(r"\bTP\s*([123])\s*HIT\b[^0-9+-]*([+-]?\d+)?", t, re.I)
    if m:
        return f"tp{m.group(1)}", float(m.group(2)) if m.group(2) else None
    m = re.search(r"\bSTOP\s*LOSS\b[^0-9+-]*([+-]?\d+)?", t, re.I)
    if m:
        return "sl", -abs(float(m.group(1))) if m.group(1) else None
    return None


def record_result(msg) -> bool:
    """Registra in canale_esiti.csv un messaggio di esito di Cedric (TP/SL) con il segnale a cui risponde (reply_to), se non c'è già. Ritorna True se l'ha aggiunto."""
    r = parse_result(msg.message or "")
    if r is None:
        return False
    if RES_CSV.exists():
        with RES_CSV.open(encoding="utf-8") as f:
            if str(msg.id) in {x.get("msg_id") for x in csv.DictReader(f)}:
                return False
    rt = getattr(getattr(msg, "reply_to", None), "reply_to_msg_id", None)
    _append(RES_CSV, RES_COLS, {"time_utc": msg.date.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S"), "msg_id": msg.id, "reply_to": rt or "", "tipo": r[0],
                                "pips": "" if r[1] is None else r[1], "testo": clean_text(msg.message or "")})
    return True


def record_signal(text: str, when, msg_id) -> bool:
    """Solo REGISTRA un segnale del canale in canale_segnali.csv se non c'è già (mai eseguito): serve a scaricare la cronologia di un giorno. Ritorna True se l'ha aggiunto."""
    text = clean_text(text or "")
    if not is_signal_text(text):
        return False
    if SIG_CSV.exists():
        with SIG_CSV.open(encoding="utf-8") as f:
            if str(msg_id) in {r.get("msg_id") for r in csv.DictReader(f)}:
                return False
    t = when.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    row = {"time_utc": t, "msg_id": msg_id, "testo": text}
    try:
        sig = parse_signal(text)
        row.update({k: sig.get(k, "") for k in ("symbol", "side", "entry", "sl", "tp1", "tp2", "tp3", "inferred")})
    except ValueError as e:
        row["errore"] = str(e)
    _append(SIG_CSV, SIG_COLS, row)
    return True


def process(text: str, when, msg_id, seen: set | None = None) -> str:
    """Salva un messaggio e, se è un segnale, anche il segnale. Ritorna 'dup', 'msg' (messaggio normale), 'segnale' o 'illeggibile'."""
    if seen is not None:
        if str(msg_id) in seen:
            return "dup"
        seen.add(str(msg_id))
    text = clean_text(text or "")
    if not text.strip():
        return "msg"
    t = when.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S") if when.tzinfo else when.strftime("%Y-%m-%d %H:%M:%S")
    _append(MSG_CSV, MSG_COLS, {"time_utc": t, "msg_id": msg_id, "testo": text})
    if not is_signal_text(text):                                          # annunci come «SEGNALE DI SELL IN ARRIVO» restano semplici messaggi
        return "msg"
    row = {"time_utc": t, "msg_id": msg_id, "testo": text}
    try:
        sig = parse_signal(text)
        row.update({k: sig.get(k, "") for k in ("symbol", "side", "entry", "sl", "tp1", "tp2", "tp3", "inferred")})
        out = "segnale"
    except ValueError as e:
        row["errore"] = str(e)
        out = "illeggibile"
    _append(SIG_CSV, SIG_COLS, row)
    return out


def is_signal_text(text: str) -> bool:
    """Un vero segnale ha i livelli (Entry compreso): l'annuncio «SEGNALE DI SELL IN ARRIVO» contiene SELL ma non va aperto."""
    import re
    t = clean_text(text or "")
    return looks_like_signal(t) and bool(re.search(r"\b(?:Entry|EP)\s*[:=]?\s*\d", t, re.I))


class MsgOffset:
    """Messaggio di un canale AGGIUNTIVO: l'id è spostato di indice × 1 miliardo, così i numeri dei messaggi di canali diversi non si scontrano (registri, prenotazioni, risposte). Il primo canale resta invariato."""

    def __init__(self, m, off: int):
        self._m, self._off, self.id = m, off, m.id + off

    def __getattr__(self, k):
        return getattr(self._m, k)

    @property
    def reply_to(self):
        from types import SimpleNamespace
        r = getattr(self._m, "reply_to", None)
        rid = getattr(r, "reply_to_msg_id", None)
        return SimpleNamespace(reply_to_msg_id=(rid + self._off) if rid else None)


def handle_message(msg, edited: bool, seen: set, acted: set, q=None, max_age: float = 120.0, skew: float = 0.0, channel: str = "") -> str:
    """Un messaggio nuovo o MODIFICATO del canale. Cedric pubblica il segnale come foto e ne scrive il testo pochi secondi dopo modificando il messaggio:
    alla creazione il testo è vuoto, quindi si agisce anche sulle modifiche. Ogni messaggio-segnale viene aperto una sola volta (acted).
    skew = secondi di anticipo (+) o ritardo (-) dell'orologio del PC rispetto a quello di Telegram: l'età del messaggio si calcola con l'ora di Telegram, così un PC con l'ora sbagliata non scarta i segnali."""
    import time
    text = msg.message or ""
    print(f"[canale] {'modifica' if edited else 'nuovo'} id={msg.id} {msg.date.astimezone():%H:%M:%S} testo={text[:70]!r}", flush=True)     # traccia di ogni evento ricevuto: nel registro si vede se il messaggio è arrivato
    if is_signal_text(text):
        if msg.id in acted:
            return "gia_visto"
        acted.add(msg.id)
        process(text, msg.date, msg.id, None)                           # registro: anche se il messaggio era già stato visto senza testo
        ts = msg.date.timestamp() + skew                                  # ora del messaggio espressa nell'orologio del PC
        age = time.time() - ts
        if q is not None:
            if age <= max_age:
                q.put((text, msg.id, ts, False, channel) if channel else (text, msg.id, ts))
                print(f"[canale] segnale #{msg.id}{(' [' + channel + ']') if channel else ''} in coda ({age:.0f} s dalla pubblicazione)", flush=True)
            else:
                print(f"[canale] segnale #{msg.id} SCARTATO: pubblicato {age:.0f} s fa (limite {max_age:.0f} s)", flush=True)
        return "segnale"
    if record_result(msg):                                              # «TP1 HIT» / «STOP LOSS»: si collega al segnale per la pagina Segnali
        return "esito"
    if not edited:
        return process(text, msg.date, msg.id, seen)
    return "msg"


async def download_day(client, ent, start, end) -> dict:
    """Registra segnali ed esiti di Cedric (TP/SL) dei messaggi del canale tra start e end (UTC) più le 24 ore successive per gli esiti; non esegue nulla."""
    new = seen_n = new_res = n_sig = 0
    first_t = last_t = None
    miss = []                                                  # messaggi che sembrano segnali ma non vengono riconosciuti: servono a capire cosa manca
    from datetime import timedelta
    async for m in client.iter_messages(ent, offset_date=end + timedelta(days=1), limit=3000):      # gli esiti (TP/SL) di un segnale possono arrivare il giorno dopo
        if m.date < start:
            break
        if m.date < end:
            seen_n += 1
            first_t, last_t = (m.date if first_t is None else first_t), m.date
            if is_signal_text(m.message or ""):
                n_sig += 1
            elif len(miss) < 5 and parse_result(m.message or "") is None and re.search(r"\b(BUY|SELL|SL|TP\s*1|Entry)\b", m.message or "", re.I) and not re.search(r"IN\s+ARRIVO", m.message or "", re.I):
                miss.append({"t": m.date.astimezone(timezone.utc).strftime("%H:%M"), "testo": clean_text(m.message or "")[:140]})
            if record_signal(m.message or "", m.date, m.id):
                new += 1
        if record_result(m):
            new_res += 1
    return {"ok": True, "messaggi": seen_n, "segnali": n_sig, "nuovi": new, "esiti": new_res, "non_riconosciuti": miss,
           "dal": last_t.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M") if last_t else "", "al": first_t.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M") if first_t else ""}



def _client():
    from dotenv import load_dotenv
    load_dotenv("config.env")
    api_id, api_hash = os.environ.get("TELEGRAM_API_ID", "").strip(), os.environ.get("TELEGRAM_API_HASH", "").strip()
    if not api_id.isdigit() or not api_hash:
        sys.exit("Mancano TELEGRAM_API_ID e TELEGRAM_API_HASH in config.env (si creano su https://my.telegram.org -> API development tools).")
    try:
        from telethon import TelegramClient
    except ImportError:
        sys.exit("Manca telethon: pip install telethon")
    JOURNAL.mkdir(exist_ok=True)
    return TelegramClient(SESSION, int(api_id), api_hash)


def _norm(t: str) -> str:
    """Confronto tollerante: maiuscole, accenti (È/É/E), lettere speciali dei font e spazi multipli non contano."""
    import unicodedata
    t = unicodedata.normalize("NFKD", unicodedata.normalize("NFKC", t))
    t = "".join(" " if unicodedata.category(c) in ("Pd", "Pc") else c for c in t if not unicodedata.combining(c))
    return " ".join(t.lower().split())


async def _find(client, name: str):
    """Canale per id numerico, @username o titolo (maiuscole ignorate, basta una parte del titolo se è unica)."""
    if name.lstrip("-").isdigit():
        want = int(name)
        try:                                                              # prima tra le chat del tuo account (così l'id si trova anche se la sessione non lo ha in memoria)
            for d_ in await client.get_dialogs():
                if d_.id == want or abs(d_.id) == abs(want) or str(d_.id) == f"-100{abs(want)}":
                    return d_.entity
        except Exception:
            pass
        try:
            return await client.get_entity(want)
        except ValueError:
            sys.exit(f"Nessuna chat con id {name} nel tuo account. Esegui --elenca e copia l'id reale (il numero nell'esempio della guida è inventato).")
        except Exception as e:
            if type(e).__name__ in ("ChannelPrivateError", "ChannelInvalidError", "PeerIdInvalidError"):
                sys.exit(f"Il tuo account Telegram non vede il canale {name}: non sei iscritto, sei stato rimosso oppure l'id è sbagliato. Controlla con --elenca (l'id che compare lì è quello giusto).")
            raise
    if name.startswith("@"):
        return await client.get_entity(name)
    norm = _norm(name)
    matches = [d for d in await client.get_dialogs() if norm in _norm(d.name or "")]
    exact = [d for d in matches if _norm(d.name or "") == norm]
    matches = exact or matches
    if len(matches) != 1:
        sys.exit(f"Canale «{name}»: {'nessuno trovato' if not matches else 'più di uno: ' + ', '.join(d.name for d in matches)}. Usa --elenca e passa l'id.")
    return matches[0].entity


def start_channel_feed(name: str, q, notify=None) -> None:
    """Per il listener degli ordini: ascolta il canale in un thread e mette in coda (testo, id, timestamp) di ogni nuovo messaggio. Richiede la sessione già creata con --elenca. Sola lettura."""
    import asyncio
    import threading

    def tell(msg: str) -> None:
        print(msg, flush=True)
        write_status(detail=msg)
        if notify:
            try:
                notify(msg)
            except Exception:
                pass

    def work():
        import time
        from telethon import events
        asyncio.set_event_loop(asyncio.new_event_loop())
        client = _client()
        seen = seen_ids()
        acted: set = set()
        state = {"told": False}

        async def run():
            await client.connect()
            if not await client.is_user_authorized():
                write_status(state="errore")
                tell("Canale Telegram: sessione non autorizzata. Esegui prima: python -m src.telegram_reader --elenca")
                return False
            names = [x.strip() for x in str(name).split(",") if x.strip()]         # più canali: «Cedric FX - Élite, AuraKage»; il primo è quello storico
            ent = await _find(client, names[0])
            title = getattr(ent, "title", None) or names[0]
            extras = []                                                          # (indice, nome, entità) dei canali aggiuntivi
            for i, nm in enumerate(names[1:], start=1):
                try:
                    extras.append((i, nm, await _find(client, nm)))
                except (SystemExit, Exception) as e:                             # un canale aggiuntivo non trovato o non accessibile non deve fermare il primo
                    tell(f"Canale aggiuntivo «{nm}» NON collegato ({type(e).__name__}): {e}. Gli altri canali funzionano.")
            try:                                                                 # elenco dei canali (indice -> nome) per Gestione Conti
                import json as _j
                (JOURNAL / "canali.json").write_text(_j.dumps({"0": title, **{str(i): getattr(e, "title", None) or nm for i, nm, e in extras}}, ensure_ascii=False), encoding="utf-8")
            except OSError:
                pass
            if extras:
                title = title + " + " + " + ".join(getattr(e, "title", None) or nm for _, nm, e in extras)
            write_status(state="collegato", title=title, detail="")

            from src.mt5_orders import MAX_AGE_S
            try:                                                              # ora di Telegram: serve a non scartare i segnali se l'orologio del PC è sfasato
                from telethon import functions
                cfg = await client(functions.help.GetConfigRequest())
                state["skew"] = time.time() - cfg.date.timestamp()
                if abs(state["skew"]) > 5:
                    tell(f"ATTENZIONE: l'orologio del PC è sfasato di {state['skew']:+.0f} s rispetto a Telegram: correggi data e ora di Windows (la differenza viene compensata, ma può dare problemi con MT5).")
            except Exception as e:
                print("Orologio di Telegram non leggibile:", type(e).__name__, flush=True)

            @client.on(events.NewMessage(chats=ent))
            async def handler(ev):
                r = handle_message(ev.message, False, seen, acted, q, MAX_AGE_S, state.get("skew", 0.0))
                write_status(last_msg=ev.message.date.timestamp(), last_signal=(r == "segnale") or None)

            @client.on(events.MessageEdited(chats=ent))
            async def handler_edit(ev):
                r = handle_message(ev.message, True, seen, acted, q, MAX_AGE_S, state.get("skew", 0.0))
                if r == "segnale":
                    write_status(last_msg=ev.message.date.timestamp(), last_signal=True)

            for i, nm, e in extras:                                           # canali aggiuntivi: stessa connessione, id spostati per non scontrarsi con quelli del primo canale
                label = getattr(e, "title", None) or nm

                def _mk(i=i, label=label, e=e):
                    @client.on(events.NewMessage(chats=e))
                    async def h_new(ev):
                        r_ = handle_message(MsgOffset(ev.message, i * 10 ** 9), False, seen, acted, q, MAX_AGE_S, state.get("skew", 0.0), channel=label)
                        write_status(last_msg=ev.message.date.timestamp(), last_signal=(r_ == "segnale") or None)

                    @client.on(events.MessageEdited(chats=e))
                    async def h_edit(ev):
                        r_ = handle_message(MsgOffset(ev.message, i * 10 ** 9), True, seen, acted, q, MAX_AGE_S, state.get("skew", 0.0), channel=label)
                        if r_ == "segnale":
                            write_status(last_msg=ev.message.date.timestamp(), last_signal=True)
                _mk()

            async def pulse():                                                # ogni 15 s: connessione viva? (serve a Gestione Conti per mostrare lo stato vero)
                while True:
                    write_status(state="collegato" if client.is_connected() else "riconnessione", title=title)
                    await asyncio.sleep(15)

            async def watch_requests():                                       # il pulsante «Apri l'ultimo segnale» di Gestione Conti crea questo file: si cerca l'ultimo segnale e lo si passa ai conti
                import json
                import time as _t
                flag, info = JOURNAL / "richiesta_ultimo.flag", JOURNAL / "ultimo_segnale_info.json"
                while True:
                    if flag.exists():
                        try:
                            flag.unlink()
                        except OSError:
                            pass
                        found = None
                        try:
                            async for m in client.iter_messages(ent, limit=60):
                                if is_signal_text(m.message or ""):
                                    found = m
                                    break
                            if found is None:
                                res = {"ok": False, "msg": "Nessun segnale con Entry, SL e TP tra gli ultimi 60 messaggi del canale."}
                            else:
                                q.put((found.message, found.id, found.date.timestamp(), True))
                                age = (_t.time() - found.date.timestamp()) / 60
                                res = {"ok": True, "age_min": round(age, 1), "text": clean_text(found.message), "id": found.id}
                        except Exception as e:
                            res = {"ok": False, "msg": f"Lettura del canale non riuscita: {type(e).__name__} {str(e)[:150]}"}
                        res["ts"] = _t.time()
                        info.write_text(json.dumps(res, ensure_ascii=False), encoding="utf-8")
                    await asyncio.sleep(2)

            async def watch_day():                                            # «Scarica dal canale» in Gestione Conti: registra tutti i segnali di un giorno (senza eseguirli)
                import json
                import time as _t
                req, info = JOURNAL / "richiesta_giorno.json", JOURNAL / "giorno_info.json"
                while True:
                    if req.exists():
                        try:
                            r = json.loads(req.read_text(encoding="utf-8"))
                            req.unlink()
                            start, end = datetime.fromtimestamp(r["start"], tz=timezone.utc), datetime.fromtimestamp(r["end"], tz=timezone.utc)
                            res = await download_day(client, ent, start, end)
                        except Exception as e:
                            res = {"ok": False, "msg": f"Scarico non riuscito: {type(e).__name__} {str(e)[:150]}"}
                        res["ts"] = _t.time()
                        info.write_text(json.dumps(res, ensure_ascii=False), encoding="utf-8")
                    await asyncio.sleep(2)

            pulse_task = asyncio.ensure_future(pulse())
            watch_task = asyncio.ensure_future(watch_requests())
            day_task = asyncio.ensure_future(watch_day())

            if not state["told"]:                                             # il messaggio di collegamento una volta sola, anche dopo una riconnessione
                tell(f"Canale «{getattr(ent, 'title', name)}» collegato (sola lettura).")
                state["told"] = True
            else:
                print("Canale ricollegato.", flush=True)
            try:
                await client.run_until_disconnected()
            finally:
                pulse_task.cancel()
                watch_task.cancel()
                day_task.cancel()
            return True

        wait = 10
        while True:                                                           # sempre in ascolto: se la connessione cade si riprova
            try:
                if asyncio.get_event_loop().run_until_complete(run()) is False:
                    return
                wait = 10
            except BaseException as e:                                        # SystemExit di _find incluso: il listener continua con il solo canale del bot
                write_status(state="errore" if not state["told"] else "riconnessione")
                if not state["told"] or wait == 10:
                    tell(f"Canale Telegram non collegato: {type(e).__name__} {str(e)[:200]}. Riprovo.")
                if isinstance(e, SystemExit) and not state["told"]:
                    return                                                    # canale non trovato: inutile riprovare
                wait = min(wait * 2, 300)
            time.sleep(wait)

    threading.Thread(target=work, daemon=True, name="canale-telegram").start()


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--elenca", action="store_true", help="elenca chat e canali con id")
    ap.add_argument("--canale", help="titolo, @username o id del canale")
    ap.add_argument("--ultimo", action="store_true", help="mostra l'ultimo messaggio del canale e lo manda al tuo bot Telegram (chat TELEGRAM_CHAT_ID)")
    ap.add_argument("--apri-ultimo-segnale", action="store_true", help="trova l'ultimo segnale del canale (Entry, SL, TP) e lo passa al listener in esecuzione, che lo applica ai conti demo (controlli di prezzo e spread compresi, senza il limite dei 2 minuti)")
    ap.add_argument("--prova", type=int, nargs="?", const=5, default=0, metavar="N", help="PROVA DI LETTURA: mostra gli ultimi N messaggi (5 se omesso) con il testo e dice se il programma li riconosce come segnale e come li legge. Non salva e non apre nulla.")
    ap.add_argument("--storico", type=int, default=0, help="scarica gli ultimi N messaggi invece di ascoltare")
    a = ap.parse_args()
    try:
        from dotenv import load_dotenv
        load_dotenv("config.env")
    except ImportError:
        pass
    a.canale = a.canale or os.environ.get("TELEGRAM_CANALE", "").strip() or None             # senza --canale si usa quello di config.env
    if not a.elenca and not a.canale:
        ap.error("serve --elenca oppure --canale (o TELEGRAM_CANALE in config.env)")
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    from telethon import events
    client = _client()

    async def run():
        await client.start()                                              # primo avvio: chiede telefono e codice
        if a.elenca:
            for d in await client.get_dialogs():
                kind = "canale" if d.is_channel and not d.is_group else "gruppo" if d.is_group else "chat"
                print(f"{d.id:>16}  {kind:7s} {d.name}")
            return
        ent = await _find(client, a.canale)
        title = getattr(ent, "title", None) or a.canale
        seen = seen_ids()
        if a.prova:
            from src.mt5_orders import parse_signal
            msgs = [m async for m in client.iter_messages(ent, limit=a.prova)]
            print(f"Sala «{title}»: ultimi {len(msgs)} messaggi (l’ultimo in fondo è il più recente)\n")
            for m in reversed(msgs):
                txt = clean_text(m.message or "")
                when = m.date.astimezone().strftime("%d/%m %H:%M")
                print(f"--- #{m.id} · {when} ---")
                print(txt if txt else "(nessun testo: immagine o altro)")
                if is_signal_text(txt):
                    try:
                        sg = parse_signal(txt)
                        zona = f" zona {sg['zone'][0]:g}-{sg['zone'][1]:g}" if sg.get("zone") else ""
                        print(f"=> SEGNALE LETTO: {sg['side'].upper()} {sg['symbol']} entry {sg['entry']:g}{zona} SL {sg['sl']:g} TP1 {sg['tp1']:g}" + (f" TP2 {sg['tp2']:g}" if sg.get("tp2") else "") + (f" TP3 {sg['tp3']:g}" if sg.get("tp3") else ""))
                    except ValueError as e:
                        print(f"=> sembra un segnale ma NON si legge: {e}")
                elif parse_result(txt):
                    print(f"=> esito riconosciuto: {parse_result(txt)}")
                else:
                    print("=> non è un segnale")
                print()
            return
        if a.apri_ultimo_segnale:
            import json
            import time
            found = None
            async for m in client.iter_messages(ent, limit=60):
                if is_signal_text(m.message or ""):
                    found = m
                    break
            if found is None:
                print("Nessun segnale con Entry, SL e TP tra gli ultimi 60 messaggi del canale.")
                return
            age = (time.time() - found.date.timestamp()) / 60
            print(f"Ultimo segnale ({found.date.astimezone():%d/%m/%Y %H:%M}, {age:.0f} minuti fa):\n\n{clean_text(found.message)}\n")
            JOURNAL.mkdir(exist_ok=True)
            (JOURNAL / "segnale_manuale.json").write_text(json.dumps({"text": found.message, "id": found.id, "date": found.date.timestamp()}), encoding="utf-8")
            print("Passato al listener: se è in esecuzione lo applica entro pochi secondi (controlla Gestione Conti e journal\\mt5_orders.log). Se non lo è, avvialo: il segnale resta in attesa.")
            return
        if a.ultimo:
            msgs = [m async for m in client.iter_messages(ent, limit=1)]
            if not msgs:
                print("Il canale non ha messaggi.")
                return
            m = msgs[0]
            when = m.date.astimezone().strftime("%d/%m/%Y %H:%M")
            body = clean_text(m.message or "") or "(messaggio senza testo: immagine o altro)"
            text = f"📨 Ultimo messaggio di «{title}» ({when}):\n\n{body}"
            print(text)
            from dotenv import load_dotenv
            load_dotenv("config.env")
            if os.environ.get("TELEGRAM_BOT_TOKEN") and os.environ.get("TELEGRAM_CHAT_ID"):
                from src.telegram_bot import TelegramBot
                bot = TelegramBot()
                bot._call("sendMessage", chat_id=bot.chat_id, text=text)
                print("Inviato al tuo bot Telegram.")
            return
        if a.storico:
            counts = {}
            async for m in client.iter_messages(ent, limit=a.storico):
                r = process(m.message or "", m.date, m.id, seen)
                counts[r] = counts.get(r, 0) + 1
            print(f"{title}: letti {a.storico} messaggi -> {counts}. File: {MSG_CSV}, {SIG_CSV}")
            return

        acted: set = set()

        @client.on(events.NewMessage(chats=ent))
        @client.on(events.MessageEdited(chats=ent))
        async def handler(ev):
            r = handle_message(ev.message, False if isinstance(ev, events.NewMessage.Event) else True, seen, acted)
            if r in ("segnale", "illeggibile"):
                print(f"[{ev.message.date:%H:%M:%S}] {r}: {(ev.message.message or '')[:80]!r}", flush=True)

        print(f"In ascolto su «{title}» (sola lettura). Ctrl+C per fermare.", flush=True)
        await client.run_until_disconnected()

    with client:
        client.loop.run_until_complete(run())


if __name__ == "__main__":
    main()
