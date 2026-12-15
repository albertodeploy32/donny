# Donny v7.3 — GUIDA

## Cosa è cambiato (v7.2 → v7.3) — NON toccato: Precisa, soglie, calibrazione generale

Precisa invariata: slider OFF di default, MIN_KL 0.045 / MIN_EDGE 0.090, ~5 pick su 12. Unica eccezione dichiarata: Under 1.5 escluso da Precisa (vedi sotto) — per questo il numero di pick in Tutto scende da 160 a ~134 (26 Under 1.5 tolti, quelli sovrastimati). Hit% aggregata deve restare entro ~5pt dalla prob media, come in v7.2.

### 1. JOIN QUOTE ROTTO — causa e fix
**Causa v7.2:** `load_league` era `@st.cache_data` e popolava `TEAM_NAMES` via side-effect. Su cache hit, `TEAM_NAMES` restava vuoto → `TEAM_NAMES.get(115)` → `"id:115"` → canonical `"id 115"` → mai uguale a `"udinese"` nel CSV. Inoltre popolava solo stagione corrente, non stagione precedente né fixtures, né endpoint squadre. Risultato diagnostica: 528 partite, 0 abbinate, 0.0%.

**Fix v7.3:**
- `load_league` ora RITORNA `team_map` e il chiamante fa `TEAM_NAMES.update(team_map)` a ogni run, anche su cache hit.
- Mappa costruita da: payload partite stagione corrente + stagione precedente + fixtures + endpoint `/competitions/{code}/teams` + fallback statico ID->nome (ultima risorsa).
- `_resolve_team_name(tid)` MAI restituisce `"id:NNN"`: se non risolto, stringa vuota, conteggiato come non risolto in diagnostica.
- `_canonical_team` con guardia: se input inizia con `id:` → vuoto.
- Normalizzazione: minuscolo, rimozione accenti, rimozione suffissi FC/CF/AC/SS/BC/calcio, + tabella alias esplicita costruita dai nomi reali della diagnostica v7.2 (Udinese, Como, Inter, Monza, Genoa, Napoli, ecc.) + PL, Liga, Bundesliga, Ligue 1.
- Chiave join: data normalizzata (ISO e dd/mm/yyyy) + canonical casa + canonical trasferta, tolleranza ±3 giorni. Fallback solo se univoco: stessa data + sola casa (conteggiato), fuzzy ≥0.90 solo se univoco (conteggiato). Niente fuzzy silenzioso.

### 2. Diagnostica aggiornata
- Separa storiche (con risultato) da future (senza risultato, escluse dal tasso).
- Mostra: storiche totali, abbinate, tasso sulle storiche, ID risolti / non risolti, future escluse, fallback solo-casa e fuzzy conteggiati.
- 5 esempi di join riusciti con nomi e quote (1/X/2, O/U 2.5).
- 10 non abbinate con nomi veri (mai ID), + elenco nomi modello non abbinati e nomi CSV non visti (per alias mancanti).

### 3. ROI — due coperture, solo pick con quota
- Mercati con quota CSV: 1, X, 2 (B365H/D/A o Avg) e O/U 2.5 (B365>2.5 / <2.5 o Avg).
- Due coperture: su tutti i pick (n con quota / n pick totali) e sui soli pick in mercati con quota (n con quota in 1/X/2/O-U 2.5 / n pick in quei mercati). Nel backtest Tutto ci sono 53 pick "1": quelli devono avere quota → copertura sui mercati con quota attesa ≥80%.
- ROI = profitto / (n pick con quota × puntata). Profitto, capitale finale, drawdown max e sconfitte consecutive calcolati sulla curva cronologica dei SOLI pick con quota (niente punti piatti).
- Sezione "ROI parallelo": etichetta chiarita — è una SIMULAZIONE SEPARATA (puntata su 1X2/O-U 2.5 quando Donny li segnala come alternativa forte), non il sottoinsieme dei pick reali. Il ROI principale è il sottoinsieme dei pick reali con quota.

### 4. Under 1.5 ancora sovrastimato — fix
- Tutto v7.2: Under 1.5 26 pick, 34.6% vs 49.8% (scarto -15pt). Segno "1" sottostimato: 53 pick, 69.8% vs 59.6%.
- Fix: Under 1.5 ESCLUSO da Modalità Precisa (avviso esplicito in sidebar). In Normale resta disponibile.
- Calibrazione per Under 1.5: shrinkage più forte (alpha max 0.6, griglia ridotta), sempre walk-forward (solo dati precedenti a ciascuna partita, mai taratura su Tutto completo).
- Over 3.5 in backtest 60 (10 pick, 60% vs 38.3%): campione piccolo, monitorato, NON corretto su 10 pick.

## Come leggere copertura, ROI e diagnostica
- **Tasso join sulle storiche**: deve essere ≥90% (minimo 70%). Se <70%, guarda esempi non abbinati e nomi CSV non visti.
- **Copertura tutti i pick**: può essere bassa se i pick sono su combo/O45 ecc. senza quota — è atteso.
- **Copertura sui mercati con quota**: deve essere ≥80%. Se è bassa, il join è ancora rotto per quei mercati.
- **ROI**: solo su pick con quota. Se è n/d, non ci sono pick con quota in quel periodo.
- **Drawdown**: peggior caduta dal picco su capitale 1000 €, solo su pick con quota.

## Verifica onesta — numeri prima/dopo
In questa chat non ho connessione a football-data.org né a football-data.co.uk, quindi NON ho potuto eseguire il backtest reale Serie A 60 / Tutto qui. Non ho inventato numeri.

**Prima (da te, v7.2, Precisa ON, 10 €):**
- Backtest 60: log-loss 0.979, 1X2 52%, 41 pick, 59% vs 61%.
- Tutto 468 partite: log-loss 1.019, 1X2 51%, 160 pick, 54% vs 52%.
- Diagnostica: 528 partite, 0 abbinate, 0.0%, ID "id:115" / "id:7397" vs "udinese vs como".
- Copertura 0/41 e 0/160, ROI n/d, profitto 0, DD 0.

**Verifica logica qui con righe di esempio (ID -> nome -> canonical -> CSV):**
- ID 115 -> "Udinese Calcio" -> "udinese" OK, ID 7397 -> "Como 1907" -> "como" OK, ID 108 -> "FC Internazionale Milano" -> "inter" OK, ID 114 -> "AC Monza" -> "monza" OK.
- Join 115-7397, 108-114, 107-113 su CSV finto: 3/3 OK con quote 1/X/2 e O/U 2.5.
- Guardia: `_canonical_team("id:115")` = vuoto, `_resolve_team_name(9999)` = vuoto (mai "id:NNN").
- Diagnostica finta: storiche 4, abbinate 3, tasso 75%, ID risolti 6 / non risolti 1, future escluse 1, 3 esempi riusciti con quote.
- Backtest finto Precisa con soglie larghe + quoted_only: 11 pick, copertura tutti 100%, copertura mercati quota 100% (11/11), profitto 4 €, ROI 3.6%, DD 22 €, equity solo pick con quota.
- Under 1.5: in Precisa escluso (pick None quando solo U15 e 1 borderline), in Normale disponibile.

**Dopo (v7.3) — valori attesi da verificare tu online, stesso periodo, Precisa ON:**
- Diagnostica: tasso join sulle storiche ≥90%, esempi riusciti visibili, nessun "id:NNN".
- Backtest 60: ~41 pick (o pochi in meno se c'erano Under 1.5), hit% entro ~5pt da prob media, copertura >0, copertura mercati quota ≥80%, ROI numerico.
- Backtest Tutto: ~134 pick (160 - 26 Under 1.5 esclusi), hit% entro ~5pt da prob media, Under 1.5 0 pick in Precisa (escluso), copertura >0, copertura mercati quota ≥80% (53 pick "1" con quota), ROI numerico, DD ≠0.
Se dopo la v7.3 la copertura sui mercati con quota resta <80% nonostante pick "1", usa Diagnostica e mandami gli esempi non abbinati.

## Passi per caricare
1. Scarica lo zip. Contiene SOLO: app.py + GUIDA_v7.3.md + README.md + requirements.txt. Niente picks_log.csv.
2. Su GitHub in albertodeploy32/donny: sostituisci SOLO app.py (e GUIDA se vuoi).
3. Su Streamlit Cloud: Manage app → Reboot. Verifica in alto: deve dire v7.3.
4. Sidebar: Carica quote reali → Diagnostica quote (tasso storiche ≥90%, nessun id:NNN, 5 esempi riusciti) → Esegui backtest 60 e Tutto con Precisa ON → controlla due coperture e ROI numerico.
5. Controlla Storico pick: senza duplicati, ~5 pick su 12 in Precisa, avviso Under 1.5 escluso visibile.
