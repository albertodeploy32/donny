# Donny v7.6 — GUIDA — correzioni dopo verifica v7.5

Partita dalla v7.5 caricata online e verificata. Modello, soglie, Modalità Precisa e calcoli del backtest NON toccati: a parità di periodo i numeri devono restare identici alla v7.5. Funzioni `choose_pick`, `fit_temperatures`, `apply_temperatures`, `calibrate`, `predict`, `fit_ratings`, `run_backtest`, `analyze` byte-identiche alla v7.5 (verificato per confronto diretto).

Persistenza attiva dal 24/12/2026: secrets `SUPABASE_URL` e `SUPABASE_KEY` (anon legacy) su Streamlit Cloud, tabella `public.live_picks`, banner "Registro persistente: Supabase configurato", 10 pick Precisa per le partite del 2-5 gennaio 2027 (inizio test 24/12/2026), nessuno con quota ancora inserita. La v7.6 NON perde, azzera o duplica questi record: stesso schema tabella, stessa chiave di deduplica/upsert (`key` = id partita + mercato), stessi nomi di secrets. In più, ricaricare l'app non riscrive i record esistenti se non sono cambiati, e `app_version`/`settings` originali di un record esistente vengono preservati.

## Correzione 1 — Niente partite già giocate nel test dal vivo

- `load_league`: le partite in programma devono avere status SCHEDULED/TIMED **e** data/ora di inizio futura. Prima mancava il filtro sulla data: una partita già giocata (Juventus–Monza 14/12) con status ancora TIMED in API/cache compariva in programma e veniva registrata.
- Difesa in profondità a ogni run (cache 6h): `filter_future_fixtures` esclude partite con inizio già passato o con risultato già noto nel dataset (stesse squadre, data entro 36h).
- Registro: un pick viene registrato solo se la partita non è ancora iniziata.
- Record già nel registro per una partita già giocata **al momento della registrazione** (`generated_at >= match_datetime`, oppure risultato già noto alla registrazione): marcato `Escluso — partita già giocata`, con nota dichiarata in `manual_note`, fuori da ROI, CLV e conteggio verso i 100 pick, ma conservato e visibile in dashboard (avviso con dettaglio) e nel registro completo. Correzione reversibile: nessun record cancellato, cambia solo `result` + nota.
- Un pick legittimo registrato prima del calcio d'inizio e poi giocato NON viene escluso: resta `In attesa` finché non viene risolto.
- Idempotente: ricaricando non ricompaiono duplicati né esclusi nuovi (verificato con dati finti: seconda passata 0 modifiche).

## Correzione 2 — Quota reale vuota di default

- Campo quota reale vuoto all'apertura (niente più 2,00 precompilato). Stessa regola per quota di chiusura e quote complete per il de-vig, e per i campi quota nella sezione "Quota reale + probabilità mista" / filtro valore dal vivo (prima precompilati con quota di pareggio / 2.20 / 3.20 / 3.10 / 1.90).
- Se una quota è già stata salvata per quel pick, il campo mostra quel valore salvato (modifica), mai un valore fittizio.
- Salvataggio bloccato con messaggio chiaro se quota reale vuota, uguale a 0 o ≤ 1,00. Chiusura e quote complete, se inserite, devono essere > 1,00 (vuote = non inserite).
- Chiavi widget per singolo pick: cambiando pick nel menu non erediti la quota digitata per il pick precedente.

## Correzione 3 — Dashboard: breakdown, % che batte la chiusura, niente None%

Metriche esistenti mantenute (ROI, CLV medio, avviso campione piccolo, obiettivo 100 pick). Aggiunte:

- Breakdown per gruppo mercato sempre visibile, tutti i gruppi (1X2, Over/Under, GG/NG = Gol/No Gol, Combo): pick validi registrati, pick risolti con quota in tempo (n), hit %, prob. media calibrata %, profitto, ROI %, CLV medio %, batte chiusura con denominatore.
- Definizione dichiarata in app: **batte la chiusura = quota reale > quota di chiusura** (equivalente a CLV > 0, con CLV% = quota reale / quota chiusura − 1). Denominatore esplicito: solo pick validi, risolti, con quota in tempo e chiusura inserita (es. `2/3 (66.7%)`). Stessa colonna nel breakdown per singolo mercato.
- Gruppo con meno di 10 pick risolti: colonna Campione = "⚠️ troppo piccolo (<10): percentuali non affidabili".
- Campione vuoto: `n/d` al posto di `None%` (hit, ROI, CLV, secondaria soli giocati, tabelle).

## Correzione 4 — Guida in app e chiavi Supabase nuove

- La GUIDA v7.6 dentro l'app contiene ora le istruzioni Supabase complete: nomi secrets (`SUPABASE_URL`, `SUPABASE_KEY`), tabella `public.live_picks`, SQL completo con grant API (`grant usage on schema public to anon, authenticated;` e `grant select, insert, update, delete on table public.live_picks to anon, authenticated;`), perché nei progetti nuovi le tabelle non sono esposte all'API di default. Allineata a questo file e a `supabase_live_picks.sql`. Rieseguire lo SQL è sicuro: `create table if not exists` + grant non cancellano i dati.
- Chiavi nuove: se `SUPABASE_KEY` inizia con `sb_publishable_`, viene inviata solo nell'header `apikey` e NON in `Authorization: Bearer` (non è un JWT). Con anon legacy (`eyJ...`) header attuali (`apikey` + `Authorization: Bearer`). Mai chiave secret/service_role: se `SUPABASE_KEY` inizia con `sb_secret_`, l'app la rifiuta.

## Verifica con dati finti (in questa chat, senza connessione API/Supabase)

- Partite in programma: Juventus–Monza 14/12 (passata) esclusa; partita futura ma con risultato già noto esclusa; resta solo la futura vera.
- Registro finto con 10 pick futuri (generati 24/12/2026) + Juventus–Monza registrata dopo il fischio + 1 pick legittimo registrato prima e poi giocato: esclusa solo Juventus–Monza, legittimo resta In attesa, ricaricamento 0 modifiche, dashboard validi 11 / esclusi 1 in quel test.
- Validazione quote: vuota / 0 / 1,00 / 0,95 → salvataggio bloccato; 2,10 ok; chiusura 1,00 bloccata; quota completa 1,00 bloccata.
- Header: legacy = apikey + Bearer; publishable = solo apikey; secret = rifiutata.
- Dedup: stesso record ricaricato → nessun duplicato, `app_version` v7.5 e `generated_at` originali preservati.
- Dashboard risolti finti: batte chiusura 2/3 (66.7%), breakdown per gruppo con n/d a campione vuoto.
- Modello/backtest: funzioni sopra byte-identiche alla v7.5.

Non ho connessione a football-data.org né al tuo Supabase in questa chat: backtest reali e i 10 record veri li verifichi tu online dopo il caricamento (checklist sotto). Non ho inventato numeri.

## Passi per caricare e verificare

1. Scarica lo zip. Contiene SOLO: `app.py` + `GUIDA_v7.6.md` + `supabase_live_picks.sql` + `README.md` + `requirements.txt`.
2. Su GitHub in albertodeploy32/donny: sostituisci SOLO `app.py` (e GUIDA/SQL se vuoi). Non toccare i Secrets: restano `SUPABASE_URL` + `SUPABASE_KEY` già impostati.
3. Streamlit Cloud → Manage app → Reboot. Verifica in alto: deve dire v7.6.
4. Checklist:
   - Backtest identici alla v7.5 a parità di periodo, Modalità Precisa invariata (soglie 0.045/0.090).
   - Registro Supabase intatto: i 10 pick del 2-5 gennaio 2027 ci sono ancora, nessun duplicato ricaricando, banner "Registro persistente: Supabase configurato".
   - Nessuna partita già giocata tra le partite in programma né tra i pick validi; eventuale Juventus–Monza marcata "Escluso — partita già giocata" e fuori dai conteggi.
   - Campo quota reale vuoto all'apertura; Salva con campo vuoto o ≤ 1,00 → bloccato con messaggio.
   - Dashboard con breakdown per gruppo e % che batte la chiusura con denominatore; niente "None%" a campione vuoto (ora n/d).
   - GUIDA v7.6 in app con istruzioni Supabase complete e SQL con grant.
