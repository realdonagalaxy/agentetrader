# Registro delle modifiche

Versioni nel formato MAJOR.MINOR.PATCH:
- **PATCH** (1.0.1): correzioni di errori, senza funzioni nuove.
- **MINOR** (1.1.0): funzioni o comportamenti nuovi compatibili con l'esistente. Ogni modifica a come si aprono o chiudono gli ordini conta come MINOR.
- **MAJOR** (2.0.0): cambi di architettura o modifiche non compatibili con dati e impostazioni esistenti.
Quando sale MINOR, PATCH torna a 0; quando sale MAJOR, MINOR e PATCH tornano a 0. Una correzione che cambia il comportamento degli ordini va comunque annotata qui.

## 1.2.1 — 10/12/2026
- Correzione: se MT5 restituiva prezzo 0.00 (simbolo appena attivato, mercato chiuso o terminale non collegato) il segnale veniva rifiutato con «il prezzo (0.00) ha già superato lo SL». Ora il programma aspetta fino a 5 secondi una quotazione valida e, se non arriva, rifiuta con un messaggio che spiega il vero motivo. Vale anche per la seconda posizione dopo TP1.

## 1.2.0 — 02/12/2026
- Fascia oraria di apertura: i segnali aprono trade solo da lunedì 15:30 a venerdì 19:00 (ora italiana); fuori fascia sono ignorati, anche per la seconda posizione dopo TP1. Indicata nella pagina Automatico; configurabile con `FINESTRA*` in `config.env`.

## 1.1.1 — 01/12/2026
- Correzione: un canale aggiuntivo non accessibile (id sbagliato, account non iscritto: ChannelPrivateError) non ferma più la lettura degli altri canali; il messaggio dice quale canale è il problema. Gli id numerici dei canali si cercano prima tra le chat del tuo account.

## 1.1.0 — 25/11/2026
- Angoli sempre vivi in tutta l'interfaccia (nessun bordo tondo, anche nella pagina del PIN); etichetta della versione con lo stesso colore dell'ora.

## 1.0.0 — 25/11/2026
Prima versione numerata. Stato del programma:
- Gestione Conti come app desktop (finestra, icona nell'area di notifica, avvio unico di server e ascolto segnali); ramo `backup-webapp-2026-11-20` con la versione solo-web.
- Pagina Trade con equity curve e posizioni/ordini in corso; calendario; pagina Automatico con segnali per canale ed esiti (❌ SL, 🟰 BE, cerchio verde TP).
- Segnali da più canali Telegram (Cedric, AuraKage) con scarto di prezzo per canale e canali associati a ogni conto; un trade alla volta per conto.
- Ordini: mercato oppure LIMIT/STOP sull'entry se il prezzo è oltre 1,5 $ dall'entry atteso; parzializzazione a catena (una posizione con TP1, a TP1 si apre la seconda con SL all'entry della prima).
- Pulsanti «Dividi» e «BE», conti reali con conferma REALE; MT5 dedicato per conto; pulizia degli accessi salvati.
