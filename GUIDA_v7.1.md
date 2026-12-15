# Donny v7.1 — GUIDA

## Cosa è cambiato (v7.0 → v7.1)

### 1. BUG QUOTE / ROI — causa e fix
**Causa v7.0:** join esatto sui nomi squadre. football-data.org dice "FC Internazionale Milano", "AC Milan", "SSC Napoli", "AS Roma", "Atalanta BC". football-data.co.uk dice "Inter", "Milan", "Napoli", "Roma", "Atalanta". Il join con lower() non matchava mai → copertura 0%, ROI n/d, profitto 0, curva piatta.

**Fix v7.1:**
- Tabella di normalizzazione `_canonical_team`: ogni variante → stesso token (es. "FC Internazionale Milano" → "inter", "AC Milan" → "milan", "Hellas Verona" → "verona", "Man City" → "man city", "PSG" → "psg"). Copre Serie A, PL, Liga, Bundesliga, Ligue 1.
- Date in formato unico (YYYY-MM-DD) + tolleranza ±3 giorni (fuso orario / rinvii) + fallback stessa coppia squadre entro 10 giorni.
- Colonne quote: B365 prima, poi Avg, poi BWH. Se B365 manca ma Avg c'è, usa Avg (mai inventare quota).
- Mercati con quota nel CSV: solo 1, X, 2, Over 2.5, Under 2.5. Altri mercati (combo, Over/Under 1.5/3.5/4.5, GG/NG) mostrano in tabella "Quota non disponibile per questo mercato (CSV ha solo 1X2 e O/U 2.5)" invece di azzerare tutto.
- Copertura mostrata sempre: "ROI calcolato su X pick su Y totali (Z% copertura)".

### 2. Drawdown massimo
- Tra le metriche backtest: Drawdown massimo in € e in % su capitale simulato 1000 €, calcolato sulla curva del capitale a puntata fissa.
- Anche: sconfitte consecutive più lunga, capitale simulato finale (partenza 1000 €).
- Esempio lettura: DD max 45 € (4.5%) = peggior caduta dal picco. Se è alto, la strategia è volatile anche se ROI positivo.

### 3. Modalità Precisa di fatto disattivata — fix
- v7.0: toggle "Usa questi slider" era ON di default con 0.028/0.06, quindi Precisa ON veniva ignorata → 8 pick su 12 invece di 5, 46 pick nel backtest 60 invece di 42, log-loss peggiore.
- v7.1: toggle slider OFF di default. Con Precisa ON valgono 0.045/0.09. Se accendi slider, valgono gli slider.
- Soglie attive mostrate sempre: "Soglie attive: MIN_KL 0.045, MIN_EDGE 0.09 (Modalità Precisa)" in sidebar e sopra le card.

### 4. Calibrazione — verifica che funzioni
- v7.0: calibrazione solo se premevi "Calibra" in sidebar, e il backtest NON la usava. Quindi il backtest Tutto mostrava ancora sovrastime (Under 1.5 36.7% vs 52.4%, Over 3.5 30% vs 45.4%).
- v7.1: nel backtest la calibrazione è **attiva di default** (toggle "Calibrazione per mercato attiva (backtest)" ON). Stima temperature su 120 partite prima del test, applica al test. Mai sugli stessi dati.
- Per le card future, premi "Calibra per mercato" in sidebar (testo fuorviante corretto: prima diceva "è nella sezione Backtest dettagliato", ora dice chiaro che è in sidebar).
- Dopo calibrazione, Hit% deve avvicinarsi a Prob% per mercato. Se un mercato resta molto distante, è un segnale che quel mercato va evitato o con soglie più alte.
- Nelle card vedi Prob grezza e Prob calibrata.

### 5. Pulizie
- Messaggio "530 partite con quote caricate..." mostrato una sola volta (prima due volte: st.info + caption).
- Versione v7.1 in titolo, sidebar e footer.

## Come leggere ROI, copertura e drawdown
- **ROI%** = profitto / stake totale, solo sui pick con quota reale. Se copertura è bassa (es. 20%), il ROI è su pochi pick: prendilo con cautela.
- **Copertura** = pick con quota / pick totali. Se è 0% ma i pick sono tutti su combo/O35/U15, è onesto: quei mercati non hanno quota nel CSV. Non è un bug di join se i pick 1X2/O25 ci sono e vengono matchati.
- **Drawdown max** = peggior caduta dal picco. In € e in % su 1000 €.
- **CLV** = ancora n/d con football-data.co.uk (serve apertura + chiusura Pinnacle).

## Verifica onesta — numeri prima/dopo
In questa chat non ho connessione a football-data.org né a football-data.co.uk, quindi NON ho potuto eseguire il backtest reale Serie A 60 / Tutto qui. Non ho inventato numeri.

Ho verificato il join con dati realistici (nomi API vs CSV, date, colonne):
- Canonical: 13/13 OK (Inter, Milan, Juventus, Napoli, Roma, Atalanta, Verona, Cagliari, Man City, Tottenham, PSG, ecc.)
- Join: 3/3 OK + fuso +1 giorno OK.
- Calibrazione: T Over 3.5 = 2.0 (sovrastima corretta, appiattisce), T 1+Over 1.5 = 0.5 (sottostima corretta, rende più netta).
- Backtest finto con soglie larghe: 4 pick, copertura 50%, profitto -1 €, ROI -5%, drawdown 10 € (0.99%), streak 3, curva non piatta.
- Backtest finto con Precisa su dati casuali: pick tutti Over 3.5/Under 1.5 → copertura 0% onesta, perché quei mercati non hanno quota CSV.

**I numeri veri Serie A 60 e Tutto con Precisa li devi verificare tu dopo aver caricato la v7.1**, sullo stesso periodo:
- Prima (v7.0): copertura 0%, ROI n/d, profitto 0, DD mancante, 46 pick a 60, log-loss 0.997, hit 48%.
- Dopo (v7.1): copertura deve essere >0 se ci sono pick 1X2/O25 (in Serie A ci sono), profitto e ROI numerici, DD visibile, 42 pick attesi circa a 60 con soglie Precisa, log-loss e hit da confrontare.
Se dopo la v7.1 la copertura resta 0 nonostante pick 1X2/O25 in tabella, è un bug di join residuo: controlla che TEAM_NAMES si popoli (devi vedere nomi completi in console) e che il CSV abbia B365H.

## Passi per caricare
1. Scarica lo zip. Contiene SOLO: app.py + GUIDA_v7.1.md + README.md + requirements.txt. Niente picks_log.csv.
2. Su GitHub in albertodeploy32/donny: sostituisci SOLO app.py (e GUIDA se vuoi). Non caricare picks_log.csv.
3. Su Streamlit Cloud: Manage app → Reboot. Verifica in alto: deve dire v7.1.
4. Sidebar: Carica quote reali (deve dire 1 volta "530 partite..."), Esegui backtest 60 con Precisa ON, poi Tutto. Controlla: copertura >0, ROI numerico, DD visibile, soglie attive 0.045/0.09.
5. Controlla Storico pick: senza duplicati.
