# Donny v7.2 — GUIDA

## Cosa è cambiato (v7.1 → v7.2)

### 1. BUG QUOTE / COPERTURA 0% — diagnostica + ROI parallelo + solo mercati con quota
**Causa v7.1:** anche con join fixato, i pick erano quasi tutti su mercati senza quota (Over 4.5 119 pick, Under 1.5 58 pick, combo). Quindi copertura 0% anche se il join funzionava. Il ROI era calcolato solo sul pick principale, che era quasi sempre senza quota.

**Fix v7.2:**
- **Diagnostica quote** (pulsante in sidebar): mostra partite modello totali, abbinate nel CSV, tasso abbinamento %, 10 non abbinate con nomi esatti da entrambe le fonti (API vs CSV canonical) + esempi CSV stessa data. Se tasso >=95% → join OK, problema è selezione mercati. Se <70% → join rotto, controllare alias/date.
- **ROI parallelo**: per ogni partita, anche se il pick è combo/O45, calcola in parallelo cosa succede puntando sui mercati con quota (1X2, O/U 2.5) quando Donny li segnala come pick/alternativa forte. Mostrato in Backtest dettagliato con curva e ROI separati.
- **Toggle "Solo mercati con quota reale (1X2 + O/U 2.5)"**: se ON, i pick sono solo 1X2 e O/U 2.5, così ROI è sempre calcolabile e confrontabile. Se OFF (default), Donny sceglie tra 18 mercati + ROI parallelo.
- Tabella per mercato ora dice sempre "Quota non disponibile..." per mercati senza quota, e "Disponibile" per 1X2/O/U 2.5.

### 2. REGRESSIONE CALIBRAZIONE / SELEZIONE — causa e fix
**Causa v7.1 (trovata):**
- **Calibrazione invertita:** `p_cal = sigmoid(logit(p)/T)` spinge verso 0.5, non verso la base. Per Over 4.5 base 0.20, p=0.27, T=2 → 0.38 (gonfia invece di ridurre). Per Under 1.5 base 0.30, p=0.50 → resta 0.50 (nessuna correzione). Quindi i mercati estremi venivano gonfiati, non corretti.
- **Selezione KL sbilanciata:** KL premia i mercati rari (base bassa) anche con prob bassa. Un Over 4.5 al 27% batteva un "1" al 58% solo per KL più alto, anche se la prob era bassa e storicamente sovrastimata.

**Fix v7.2:**
- **Calibrazione verso la base:** `logit(p_cal) = logit(base) + alpha*(logit(p)-logit(base))`, alpha in [0.4,0.6,0.8,1.0,1.2] stimato per mercato su 120 partite prima del test. Alpha<1 → verso base (corregge overconfidence), alpha>1 → lontano da base (corregge sottostima). Esempio: O45 0.27 base 0.20 alpha 0.6 → 0.24 (non 0.38). U15 0.50 base 0.30 alpha 0.6 → 0.41.
- **Filtro prob minima Precisa:** in Precisa niente pick sotto 35%. Un Over 4.5 al 27% ora è bloccato, anche se KL è alto.
- **Penalità mercati estremi:** in Precisa, Over 4.5 e Under 1.5 hanno -0.015 di score KL, servono più evidenza.
- **Confronto calibrazione ON vs OFF** (pulsante in sidebar): stesso periodo, stesse soglie, mostra log-loss, pick, Hit% vs Prob%, scarto. La calibrazione è buona se scarto → 0 e log-loss non peggiora.

### 3. Pulizie
- Metriche e avvisi ROI **solo in Backtest dettagliato**, non duplicati in sidebar. In sidebar solo "Backtest pronto: N pick. Vedi Backtest dettagliato".
- Versione v7.2 in titolo, sidebar, footer.
- Modalità Precisa NON toccata: slider spenti di default, soglie 0.045/0.090, ~5 pick su 12.

## Come leggere copertura, ROI e diagnostica
- **Copertura (pick principale)** = pick con quota / pick totali. Se è 0% ma i pick sono tutti combo/O45/U15, è atteso: quei mercati non hanno quota CSV. Guarda il ROI parallelo o attiva "Solo mercati con quota".
- **ROI parallelo** = profitto se avessi puntato sui mercati con quota quando Donny li segnalava. È il ROI confrontabile, anche se il pick principale è senza quota.
- **Diagnostica**: se tasso abbinamento >=95% → join OK. Se <70% → join rotto, guarda esempi non abbinati (nomi esatti).
- **Drawdown** = peggior caduta dal picco su capitale 1000 €. In € e %.
- **CLV** = ancora n/d con football-data.co.uk.

## Verifica onesta — numeri prima/dopo
In questa chat non ho connessione a football-data.org né a football-data.co.uk, quindi NON ho potuto eseguire il backtest reale Serie A 60 / Tutto qui. Non ho inventato numeri.

Ho verificato la logica con dati realistici:
- Calibrazione: O45 0.27 base 0.20 alpha 0.6 → 0.24 (vecchio bug 0.38). U15 0.50 base 0.30 → 0.41. Alpha O45 su campioni sovrastimati → 0.4 (<1, verso base).
- Diagnostica: con nomi API vs CSV corretti, match 50% su 2 partite fittizie con 1 mancante per data (esempio mostrato con nomi esatti).
- Backtest finto con soglie larghe: copertura 50%, profitto -1 €, ROI -5% (v7.1 avrebbe dato 0% per join).
- Backtest finto Precisa su dati casuali: calibrazione ON/OFF confrontabile, ma su dati casuali la calibrazione non può aiutare (nessun segnale). I numeri veri Serie A vanno verificati online.

**Numeri veri da verificare tu dopo la v7.2 (stesso periodo, Precisa ON, 10 €):**
- Prima v7.1 Tutto: 297 pick, hit 32% vs prob 39%, Over 4.5 119 pick 15.1% vs 27.3%, Under 1.5 58 pick 24.1% vs 49.8%, copertura 0%, ROI n/d.
- Dopo v7.2 Tutto atteso: Over 4.5 drasticamente ridotto (bloccato sotto 35%), nessun mercato >40 pick con scarto >10pt, hit% vicina a prob% entro ~5pt, copertura >0 (con Solo mercati con quota o ROI parallelo), profitto/ROI numerici, curva non piatta, DD !=0.
Se dopo la v7.2 la copertura resta 0 nonostante pick 1X2/O25 in tabella, usa Diagnostica quote e mandami gli esempi non abbinati.

## Passi per caricare
1. Scarica lo zip. Contiene SOLO: app.py + GUIDA_v7.2.md + README.md + requirements.txt. Niente picks_log.csv.
2. Su GitHub in albertodeploy32/donny: sostituisci SOLO app.py (e GUIDA se vuoi).
3. Su Streamlit Cloud: Manage app → Reboot. Verifica in alto: deve dire v7.2.
4. Sidebar: Carica quote reali → Diagnostica quote (tasso deve essere >95% se join OK) → Esegui backtest Tutto con Precisa ON → Confronta calibrazione ON vs OFF → prova Solo mercati con quota per ROI confrontabile.
5. Controlla Storico pick: senza duplicati, ~5 pick su 12 in Precisa.
