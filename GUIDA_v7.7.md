# Donny v7.7 — GUIDA — quote automatiche da The Odds API

Partita dalla v7.6. Modello Dixon-Coles, selezione mercati, soglie Modalità Precisa (MIN_KL 0,045 / MIN_EDGE 0,090, override slider OFF), calibrazione, esclusione Under 1.5 da Precisa e backtest NON toccati: funzioni `choose_pick`, `fit_temperatures`, `apply_temperatures`, `calibrate`, `predict`, `fit_ratings`, `run_backtest`, `analyze`, `outcome` byte-identiche alla v7.6 (verificato per confronto diretto). A parità di periodo i backtest devono restare quelli verificati il 24/12/2026 (60 partite = 34 pick, hit 47% vs prob. media 61%, log-loss 1,030, ROI -18,4% su 9 pick con quota; Tutto 480 = 95 pick, hit 57% vs 46%, log-loss 1,030).

Persistenza Supabase attiva (secrets `SUPABASE_URL`, `SUPABASE_KEY` anon public legacy, tabella `public.live_picks`, 10 pick 2-5 gennaio 2027, inizio test 2026-12-24). Stesso schema di base, stessa chiave upsert, stessi nomi secrets esistenti: i record non vengono persi, azzerati o duplicati. Uniche colonne nuove, retrocompatibili: `odds_source`, `odds_bookmaker`, `odds_fetched_at`, `closing_source`, `closing_bookmaker`, `closing_fetched_at` (SQL sotto, idempotente).

## Configurazione The Odds API

1. Crea la chiave gratuita su **the-odds-api.com**. Piano gratuito: **500 crediti al mese**; Donny ne consuma pochi (solo su pulsante esplicito, solo pick validi futuri senza quota, bulk + per-evento solo dove serve, massimo 10 chiamate per-evento per clic).
2. Streamlit Cloud → Manage app → Settings → Secrets, aggiungi:
   `ODDS_API_KEY = "la-tua-chiave"`
   Nome piatto, esattamente `ODDS_API_KEY`. Mai chiave nel codice, su GitHub o in chat; l'app non la mostra mai, neanche negli errori.
3. Senza `ODDS_API_KEY`: app come v7.6, messaggio "Quote automatiche non configurate: aggiungi ODDS_API_KEY nei Secrets di Streamlit Cloud per attivarle. L'inserimento manuale resta disponibile."
4. **Una tantum in Supabase** (SQL Editor → Run), colonne provenienza:
```sql
alter table public.live_picks add column if not exists odds_source text;
alter table public.live_picks add column if not exists odds_bookmaker text;
alter table public.live_picks add column if not exists odds_fetched_at text;
alter table public.live_picks add column if not exists closing_source text;
alter table public.live_picks add column if not exists closing_bookmaker text;
alter table public.live_picks add column if not exists closing_fetched_at text;
```
Se le colonne mancano, l'app lo dice, mostra lo SQL e non fa chiamate API (per non perdere provenienza). Il salvataggio manuale continua a funzionare anche senza colonne.

## Correzione chiave Supabase

La chiave da usare è la **anon public** (legacy, inizia con `eyJ`). **NON** la service_role/secret: bypassa le policy RLS e non va mai messa nei secrets di questa app. Nessuna frase in app/guida la descrive come consigliata.

## Come funziona

- Sport key `soccer_italy_serie_a`, regioni `eu`, quote decimali.
- Bulk `GET /v4/sports/soccer_italy_serie_a/odds` con `markets=h2h,totals` (solo i mercati che servono davvero): 1X2 e Over/Under 2.5.
- Per-evento `GET /v4/sports/soccer_italy_serie_a/events/{eventId}/odds` solo per partite che ne hanno bisogno: `alternate_totals` (Over/Under 1.5, 3.5, 4.5), `double_chance` (1X, X2, 12), `btts` (Gol/No Gol). EventId da bulk o endpoint eventi. Limite: 10 chiamate per-evento per clic, dichiarato in app.
- Nessuna chiamata al caricamento pagina: solo pulsante **Aggiorna quote automatiche** o **Registra quote di chiusura**. Crediti rimasti/usati mostrati dagli header `x-requests-remaining` / `x-requests-used` se presenti.
- Bookmaker riferimento fisso dichiarato: **pinnacle → bet365 → betfair_ex_eu**, primo che offre il mercato. Mai quota migliore tra tutti. Bookmaker usato registrato per ogni quota.
- Abbinamento per data/orario (entro 12 ore) + nomi normalizzati con alias Serie A (Venezia FC=Venezia, Como 1907=Como, Hellas Verona=Verona, Inter Milan/Internazionale=Inter, AC Milan=Milan, AS Roma=Roma, SS Lazio=Lazio, ecc.).
- Combo: non esistono in The Odds API, non stimate, non moltiplicate. Restano vuote e segnalate "combo: quota da inserire a mano", visibili in sezione test.
- Non abbinati elencati con motivo (partita non trovata, mercato non offerto, bookmaker priorità assente): campo lasciato vuoto, niente inventato.

## Integrità test

- Compila SOLO campi vuoti: quota manuale mai sovrascritta. Inserimento manuale sempre disponibile e prioritario; salvare a mano marca `odds_source=manual` (quota invariata conserva la fonte originale).
- Quota reale automatica solo prima del calcio d'inizio; dopo, nessuna scrittura.
- Chiusura automatica solo con pulsante separato e solo per partite entro le prossime **6 ore** dal fischio, solo campi chiusura vuoti.
- Ogni quota automatica registra fonte `the-odds-api`, bookmaker, data/ora recupero. Conta nel test come la manuale solo se recuperata prima del fischio, stessa marcatura in tempo/tardiva.
- Dashboard v7.6 invariata + conteggio quote automatiche vs manuali/legacy.
- Nessuna promessa di profitti: le quote automatiche servono a misurare.

## Verifica con dati finti (API simulata, in questa chat)

- Bulk h2h/totals + per-evento alternate_totals/btts/double_chance: 5 pick compilati (Inter 1 @ pinnacle 2.10 scelto anche se bet365 offriva 2.50: priorità fissa, non quota migliore; Over 2.5, Over 1.5 Venezia-Como, Goal Verona-Lazio, 1X Juventus-Torino), alias squadre ok.
- Combo lasciata vuota e segnalata manuale; quota manuale 3.30 non sovrascritta; partita già iniziata saltata; partita non trovata elencata con motivo; crediti rimasti/usati letti dagli header finti.
- Chiusura: scritta solo per partita entro 6 ore, non per quella del giorno dopo, non su combo, non sopra chiusura già presente.
- Senza chiave: messaggio di configurazione mancante, nessuna chiamata.
- Modello/backtest byte-identici alla v7.6.

In questa chat non ho la tua ODDS_API_KEY né connessione al tuo Supabase: la compilazione reale dei 10 pick la verifichi tu online dopo aver aggiunto il secret ed eseguito lo SQL colonne.

## Passi per caricare e verificare

1. Zip con SOLO `app.py`, `GUIDA_v7.7.md`, `supabase_live_picks.sql`, `README.md`, `requirements.txt`.
2. GitHub albertodeploy32/donny: sostituisci SOLO `app.py` (GUIDA/SQL se vuoi). Non toccare SUPABASE_URL/SUPABASE_KEY.
3. Supabase SQL Editor: esegui lo SQL colonne qui sopra (una volta).
4. Streamlit Cloud Secrets: aggiungi `ODDS_API_KEY = "..."`.
5. Reboot: in alto v7.7. Controlla backtest identici v7.6, 10 pick presenti senza duplicati, banner Supabase, stato quote automatiche configurate.
6. Premi **Aggiorna quote automatiche**: pick non-combo compilati con quota/bookmaker/fonte/timestamp, combo vuote segnalate manuali, crediti mostrati, nessun campo già compilato sovrascritto.
