# Donny v7.5 — GUIDA — TEST DAL VIVO

## Decisione e modello congelato

v7.4 verificata: join quote 528/528, Precisa 5 pick su 12, filtro valore che NON migliora il ROI fuori campione (simulazione parallela senza filtro: -3,0% su 43 pick in "Tutto", -12,7% su 31 a 60 partite). Modello circa al livello del mercato meno l'aggio, senza vantaggio dimostrato contro quote 1X2 e Over/Under 2.5. Unico segnale da verificare: combo (in "Tutto": 2+Over1.5 hit 53,3% vs 41,6% stimato, 1+Over1.5 56,2% vs 46,5%), per cui non esistono quote storiche.

Decisione: smettiamo di ritoccare il backtest, facciamo TEST DAL VIVO (forward test). Questa versione aggiunge solo l'infrastruttura per registrarlo bene.

**CONGELATO durante il test:** modello, selezione mercati, soglie Precisa (0.045 / 0.090), calibrazione, esclusione Under 1.5. Se in futuro cambierà il modello, dovrà partire una nuova coorte di test separata (nuova tabella o nuovo valore app_version / coorte).

Verifica attesa (stessi numeri v7.4): Precisa 5 pick su 12, soglie 0.045/0.090, override spento, backtest 60 = 39 pick hit 56% vs 59%; "Tutto" = 91 pick hit 57% vs 46%.

## 1. Registro pick dal vivo

Ogni pick Precisa mostrato viene registrato con: chiave univoca (id partita + mercato), data/ora partita, campionato, squadre, mercato, probabilità grezza e calibrata, edge KL, quota minima di pareggio (1/p) e con margine (1.05/p), timestamp di generazione, versione app (v7.5) e impostazioni (Precisa, soglie). Ricaricare l'app o rivedere la stessa partita NON crea duplicati: stessa chiave = stesso record, aggiornato (preserva quote, giocato, risultato, storia quote e generated_at originale).

Registra TUTTI i pick Precisa, senza eccezioni: niente selezione a posteriori. Solo con Precisa ON (se passi a Normale, quei pick non entrano nella coorte test). Campo "giocato sì/no" con motivo facoltativo. Analisi principale = tutti i pick con quota inserita prima del calcio d'inizio; quella sui soli giocati è secondaria e mostrata a parte.

## 2. Inserimento quote reali a mano

Per ogni pick registrato, campi editabili: nome bookmaker, quota reale trovata (anche per le combo), timestamp di inserimento automatico, quota di chiusura (da inserire prima del calcio d'inizio o subito dopo, stesso bookmaker se possibile). Campi facoltativi per le quote complete del mercato (1/X/2 oppure Over/Under 2.5) per calcolare la probabilità implicita de-vig; per le combo, dove il de-vig non è possibile, mostra probabilità implicita 1/quota dichiarando che include l'aggio.

Calcolato e mostrato per pick: edge vs mercato (p calibrata − probabilità implicita), EV = p × quota − 1, e se la quota supera la quota minima con margine (quota ≥ 1.05/p).

Quote inserite dopo il calcio d'inizio = marcate "tardive" (odds_late = True) ed escluse dall'analisi principale (restano visibili nel registro). Modifiche a una quota già inserita: conservata traccia in odds_history (valore precedente + timestamp). Dopo il calcio d'inizio la modifica è comunque tracciata; non viene cancellata la storia.

## 3. Persistenza vera — soluzione scelta: Supabase (gratuita)

Scelta: **Supabase** (Postgres + REST, piano Free). Perché: nessuna firma JWT da implementare (a differenza di Google Sheets con service account), solo URL + anon key in Secrets, upsert per chiave con una chiamata REST, RLS attivabile. Alternative scartata: Google Sheets con service account richiederebbe firma JWT in app e sarebbe più fragile.

L'app legge SOLO da `st.secrets`: `SUPABASE_URL` e `SUPABASE_KEY`. Mai nel codice, mai su GitHub, mai in chat.

Se la persistenza non è configurata, l'app mostra in alto, ben visibile: "⚠️ REGISTRO NON PERSISTENTE: persistenza non configurata — i dati andranno persi al riavvio / ricaricamento." e non finge di salvare. Se configurata: "✅ Registro persistente: Supabase configurato."

Export CSV completo del registro + import CSV sempre disponibili, come rete di sicurezza e per verifiche esterne. Import: duplicati per chiave ignorati, tipi normalizzati, storia quote da JSON se presente.

### Istruzioni passo passo per te (senza incollare credenziali in chat)

1. Vai su https://supabase.com → "Start your project" → crea account gratuito (email / GitHub).
2. Dashboard → "New project".
   - Name: `donny` (o come vuoi).
   - Database password: sceglila e salvala in un password manager (serve solo per il database, NON va nei Secrets dell'app).
   - Region: scegli la regione EU più vicina (es. Frankfurt / EU Central).
   - Pricing plan: Free.
   - Clicca "Create new project" e attendi che diventi verde / attivo.
3. Nel progetto: menu a sinistra → "SQL Editor" → "New query".
4. Incolla TUTTO lo SQL qui sotto (file `supabase_live_picks.sql` incluso nello zip) → clicca "Run". Deve dare successo senza errori. Questo crea la tabella `live_picks`, la chiave primaria `key`, gli indici e abilita RLS con policy che permette lettura/scrittura via anon key (necessaria perché l'app Streamlit usa la anon key). Se vuoi restringere di più in futuro, puoi modificare le policy da Dashboard → Authentication → Policies, ma per il test questa è la configurazione minima funzionante.
5. Menu a sinistra → "Settings" (icona ingranaggio in basso) → "API".
   - Copia "Project URL" → è `https://TUO-PROGETTO.supabase.co`
   - Copia "anon public" key (quella lunga che inizia con `eyJ...`). È la chiave pensata per il client con RLS. NON copiare la `service_role` key: quella bypassa RLS e non va mai nell'app né su GitHub.
6. Vai su Streamlit Cloud → la tua app Donny → in alto a destra "⋮" / "Manage app" → "Settings" → "Secrets".
7. Aggiungi esattamente queste due righe (sostituisci con i TUOI valori copiati, senza virgolette extra se usi formato TOML semplice):
   ```
   SUPABASE_URL = "https://TUO-PROGETTO.supabase.co"
   SUPABASE_KEY = "la-tua-anon-public-key"
   ```
   Salva i Secrets.
8. Streamlit Cloud → "Manage app" → "Reboot".
9. Verifica: apri l'app, vai a "Test dal vivo". Devi vedere "✅ Registro persistente: Supabase configurato." Se vedi ancora l'avviso rosso, i Secrets non sono stati salvati / il reboot non è avvenuto / URL o chiave hanno un refuso: ricontrolla passo 5-7.
10. Verifica persistenza vera: registra un pick (apri l'app con Precisa ON, il pick si registra da solo), inserisci una quota di prova, poi fai Reboot su Streamlit Cloud e ricarica: il pick e la quota devono essere ancora lì. Se scompaiono, la persistenza non è attiva: controlla che la tabella esista (Table Editor → live_picks) e che i Secrets siano corretti.
11. Backup: dopo ogni sessione, usa "Esporta registro test dal vivo (CSV completo)" e tieni il CSV. Se Supabase dovesse avere problemi, reimporti il CSV.

### SQL Supabase (incolla in SQL Editor)

Vedi file `supabase_live_picks.sql` nello zip. Contenuto:

```sql
create table if not exists public.live_picks (
  key text primary key,
  match_id bigint,
  match_datetime text,
  league text,
  home text,
  away text,
  market_key text,
  market_label text,
  market_group text,
  prob_raw double precision,
  prob_cal double precision,
  edge_kl double precision,
  fair_odds double precision,
  fair_odds_margin double precision,
  generated_at text,
  app_version text,
  settings jsonb default '{}'::jsonb,
  played boolean,
  played_reason text,
  bookmaker text,
  odds_real double precision,
  odds_inserted_at text,
  odds_late boolean default false,
  odds_history jsonb default '[]'::jsonb,
  closing_odds double precision,
  closing_inserted_at text,
  closing_late boolean default false,
  full_odds_1 double precision,
  full_odds_X double precision,
  full_odds_2 double precision,
  full_odds_O25 double precision,
  full_odds_U25 double precision,
  implied_prob double precision,
  implied_devig boolean,
  edge_market double precision,
  ev double precision,
  beats_margin boolean,
  result text default 'In attesa',
  score text,
  resolved_at text,
  manual_correction boolean default false,
  manual_note text
);
create index if not exists live_picks_match_datetime_idx on public.live_picks (match_datetime);
create index if not exists live_picks_market_group_idx on public.live_picks (market_group);
alter table public.live_picks enable row level security;
-- Policy minima per test con anon key (l'app usa anon key + RLS)
drop policy if exists "anon read live_picks" on public.live_picks;
drop policy if exists "anon write live_picks" on public.live_picks;
create policy "anon read live_picks" on public.live_picks for select using (true);
create policy "anon write live_picks" on public.live_picks for all using (true) with check (true);
```

## 4. Risoluzione risultati e dashboard test

Quando una partita finisce, premi "Risolvi pick conclusi dai risultati API": risolve vinto/perso + punteggio dai risultati API. Correzione manuale possibile, marcata come tale (manual_correction = True + nota). Puntata simulata fissa 10 €.

Sezione "Test dal vivo": data di inizio test (prima generazione), n pick registrati, n con quota inserita in tempo, n risolti, hit % vs probabilità media calibrata, profitto, ROI, drawdown massimo, sconfitte consecutive; stessi numeri per gruppo di mercato (1X2, Over/Under, GG/NG, Combo) e per singolo mercato con almeno 5 pick risolti.

CLV (closing line value): per pick con quota di chiusura, CLV% = quota inserita / quota chiusura − 1; mostra CLV medio e % di pick che hanno battuto la chiusura. CLV è la misura più rapida per capire se c'è vantaggio anche con pochi pick.

Avvisi campione piccolo: sotto 30 pick risolti con quota "nessuna conclusione possibile", sotto 100 "indicazioni preliminari". Obiettivo dichiarato: almeno 100 pick con quota inserita prima di trarre conclusioni sul ROI.

## 5. Rifiniture

- Card dal vivo: etichetta "valore non verificabile finché non inserisci la quota reale" + quota minima con margine (1.05/p) accanto a quella di pareggio (1/p), come già nella tabella backtest.
- Bug intestazione backtest: ora l'intestazione dichiara a quali risultati si riferiscono i numeri (finestra, Precisa ON/OFF, campionato, n). Se cambi selezione in sidebar senza rieseguire, i numeri NON sono aggiornati: premi Esegui backtest. Non mescola più selettore corrente e risultati precedenti.

## Verifica onesta — numeri prima/dopo

In questa chat non ho connessione a football-data.org né a football-data.co.uk, quindi NON ho potuto eseguire il backtest reale Serie A qui. Non ho inventato numeri.

**Prima (da te, v7.4 verificata online):** join 528/528, Precisa 5 pick su 12, backtest 60 = 39 pick hit 56% vs 59%; "Tutto" = 91 pick hit 57% vs 46%; filtro valore fuori campione: senza filtro -3,0% su 43 pick in "Tutto", -12,7% su 31 a 60 partite.

**Verifica logica qui con righe di esempio:**
- Registro: pick Inter-Milan "1" p_cal 0.55 → key 123_1, gruppo 1X2, quota pareggio 1.82, margine 1.91. Reinserimento stessa chiave: nessun duplicato, generated_at originale preservato.
- Quote in tempo con de-vig: bookmaker Bet365, quota 2.10, chiusura 1.95, complete 2.10/3.40/3.60 → tardiva False, implicita de-vig 45.4%, edge +14.6pt, EV +26.0%, supera margine SÌ.
- Quote tardive: quota inserita dopo calcio d'inizio → tardiva True, implicita 1/quota 52.6%, de-vig False (include aggio), esclusa dall'analisi principale ma visibile.
- Dashboard finta (2 risolti in tempo + 1 tardivo escluso): n=2, hit 50.0% vs prob 50.0%, profitto +1.00 €, ROI +5.0%, drawdown 10.00 €, sconfitte consec. 1, CLV medio +8.01%, batte chiusura 100% (n CLV 2). Tardivo non conta nel principale.
- CSV: export/import con 3 righe, chiavi 123_1, 123_O25, 124_2, duplicati ignorati.
- Supabase senza Secrets: supabase_configured() = False → avviso rosso "REGISTRO NON PERSISTENTE" (corretto, non finge di salvare).
- Modello invariato: choose_pick, fit_temperatures, apply_temperatures, calibrate, predict, fit_ratings identiche a v7.4 a meno del numero di versione nei commenti.

**Dopo (v7.5) — da verificare tu online, stesso periodo, Precisa ON:**
- Backtest 60 e "Tutto" con gli stessi numeri v7.4 (39 pick hit 56% vs 59%; 91 pick hit 57% vs 46%).
- Precisa 5 pick su 12, soglie 0.045/0.090, override spento.
- Registro senza duplicati al ricaricamento, con tutti i campi del punto 1.
- Inserimento quota reale + chiusura con timestamp, marcatura tardiva dopo calcio d'inizio, edge/EV calcolati.
- Persistenza Supabase funzionante (banner verde) oppure avviso esplicito se non configurata; export/import CSV funzionanti.
- Dashboard con ROI, CLV, hit vs probabilità, breakdown per gruppo e avvisi campione piccolo.
- Istruzioni Supabase sopra seguite passo passo, senza incollare credenziali in chat.

## Passi per caricare
1. Scarica lo zip. Contiene SOLO: app.py + GUIDA_v7.5.md + supabase_live_picks.sql + README.md + requirements.txt. Niente picks_log.csv.
2. Su GitHub in albertodeploy32/donny: sostituisci SOLO app.py (e GUIDA / SQL se vuoi).
3. Crea progetto Supabase + tabella con lo SQL sopra (vedi istruzioni passo passo).
4. Su Streamlit Cloud: Secrets → SUPABASE_URL + SUPABASE_KEY → Reboot. Verifica in alto: deve dire v7.5 e banner "Registro persistente".
5. Sidebar: Precisa ON, controlla 5 pick su 12, card con "valore non verificabile finché non inserisci la quota reale" + quota minima con margine.
6. Sezione Test dal vivo: registra pick, inserisci quota + chiusura su un pick, verifica edge/EV/tardiva, risolvi dopo la partita, controlla dashboard + CLV + avviso campione piccolo, esporta/importa CSV.
