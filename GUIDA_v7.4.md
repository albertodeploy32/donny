# Donny v7.4 — GUIDA

## Cosa è cambiato (v7.3 → v7.4) — Precisa invariata

Precisa invariata: 5 pick su 12, soglie 0.045 / 0.090, override slider spento. Under 1.5 escluso da Precisa (v7.3) conservato. Il filtro valore dal vivo si applica solo se l'utente inserisce quote reali complete: non cambia i pick Precisa di default.

### 1. Alias Parma e join quasi totale
- Canonical: rimozione suffissi numerici di anno (1913, 1907, 1909, ecc.) da entrambi i lati del join: "Parma Calcio 1913" → "parma", "Como 1907" → "como", "AC Pisa 1909" → "pisa".
- Alias espliciti: "parma calcio 1913" → "parma", "parma 1913" → "parma", "como 1907" → "como".
- Fallback solo-casa stretto (v7.4): vale solo se anche la trasferta NON ha partite nel CSV in ±1 giorno, altrimenti Parma-Inter del 14/12 verrebbe abbinata a Parma-Como del 13/12 solo per la casa.
- Tabella non abbinate: dichiara "Prime 10 di N" (es. "Prime 10 di 27"), non elenca 10 in silenzio. Campo `unmatched_total`.
- Obiettivo: join storiche ≥98%, Parma abbinato. In v7.3 verificato online: 501/528 (94,9%), 27 non abbinate tutte Parma. Con alias Parma atteso ~528/528 se le altre sono solo Parma; se restano altre squadre, la diagnostica le elenca con totale.

### 2. Riconciliazione v7.2 → v7.3 (documentata in app, expander dopo Hero)
Numeri da riconciliare (Serie A, Precisa ON, calibrazione ON, 10 €):
- v7.2 Tutto: 160 pick, hit 54% vs 52%, 53 pick "1", 26 Under 1.5.
- v7.3 Tutto: 91 pick, hit 57% vs 46%, 3 pick "1", combo dominanti (2+Over 1.5: 45, 1+Over 1.5: 32). Backtest 60 v7.3: 14 pick "2" (assenti in v7.2).

Cosa è cambiato esattamente:
1. Esclusione Under 1.5 da Precisa (intenzionale, v7.3): spiega solo -26 (160 → 134 attesi). Non spiega il resto.
2. Calibrazione base 0.5 → base reale (intenzionale come fix, effetto collaterale non previsto in ampiezza, v7.3): in v7.2 `fit_temperatures` prevedeva già la calibrazione verso la base, ma i chiamanti in `run_backtest` e confronto calibrazione passavano campioni a 3 elementi (m, gh, ga) senza base → la funzione usava b=0.5 per tutti i mercati. In v7.3 i chiamanti passano (m, gh, ga, base_reale). Le temperature stimate cambiano per ogni mercato, quindi ogni probabilità calibrata cambia, quindi KL/edge cambiano, quindi il mercato vincente per ogni partita cambia. È questo che spiega 134 → 91, crollo "1" 53 → 3, aumento combo, comparsa 14 pick "2" nel backtest 60. NON ripristinato il comportamento v7.2 perché il comportamento v7.2 era il bug (calibrazione verso 0.5 invece che verso la base vera).
3. Finestra "Tutto": INVARIATA. In v7.2 e v7.3 "Tutto" = max(60, len(results)-60) partite analizzate, stesso walk-forward (per ogni partita solo dati precedenti). Non è la finestra.
4. Chiave squadra nei rating: INVARIATA. Sempre ID football-data.org (hid/aid), mai nome. Il fix ID→nome in v7.3 tocca solo il join quote, non i rating, non la selezione.
5. Altre modifiche v7.3 che NON cambiano la selezione: curva equity solo su pick con quota (cambia ROI/DD visualizzati, non i pick), diagnostica separata storiche/future.
6. v7.4: correzione "2" con shrinkage più forte (alpha max 0.7), alias Parma + rimozione anni (solo join), filtro valore de-vig (solo se inserisci quote reali).

Probabilità mostrata: in tabella "Prob. media % (calibrata)" è la probabilità CALIBRATA (stessa usata per KL/edge e selezione). La grezza è visibile solo nelle card future ("grezza X%"). Se hit 57% vs prob 46% in Tutto v7.3, significa che su quei 91 pick la calibrata media era 46% ma hanno vinto il 57%: sottostima media su quel campione, non un'altra probabilità mostrata.

Backtest: mostra sempre numero partite analizzate e intervallo date, anche per "Tutto". Esempio: "Partite analizzate: 468 · Intervallo date: ... → ... · Finestra: Tutto (Tutto = N partite: tutte meno le ultime 60 usate per calibrazione walk-forward)".

### 3. Filtro valore contro quote reali (modifica principale)
Per mercati con quota reale (1/X/2, Over/Under 2.5):
- Probabilità implicita de-vig: per 1X2 normalizza 1/quota dei tre segni a somma 1; per Over/Under 2.5 normalizza la coppia.
- Edge valore = probabilità calibrata − probabilità implicita de-vig. EV = p × quota − 1. Mostra entrambi per i pick con quota.
- Simulazione parallela 1X2+O/U 2.5: tabella sensibilità fianco a fianco: senza filtro, edge ≥ 0.03 / 0.05 / 0.08, con n pick, hit %, ROI, profitto e drawdown per ciascuna soglia. n pick sempre visibile accanto a ogni ROI.
- Onestà statistica: scegliere la soglia migliore sullo stesso backtest è in-sample. Split-half: taratura/scelta soglia sulla prima metà cronologica (miglior ROI con n≥5 tra 0.03/0.05/0.08), valutazione sulla seconda metà mai usata per scegliere. Riporta separatamente in-sample e out-of-sample. Default proposto edge ≥ 0.05, dichiarato come ipotesi da validare, non come ottimo dimostrato. Se in-sample insufficiente (n<5), default 0.05.
- Dal vivo: filtro valore solo se inserisci quote reali complete (3 quote per 1X2, coppia per O/U 2.5). VALORE solo se edge ≥ 0.03 e calibrata ≥ 0.40. Mostra implicita de-vig, edge, EV.
- Combo senza quota: etichetta "Valore non verificabile (nessuna quota CSV)" e quota minima con margine: quota ≥ 1.05 / p, invece della sola quota di pareggio 1/p. Mai presentare l'edge KL come edge contro il bookmaker.

### 4. Calibrazione segno "2" e avvisi campione piccolo
- Segno "2" backtest 60 v7.3: 14 pick, hit 35.7% vs 60.5% probabilità stimata: fortemente sovrastimato.
- Correzione v7.4: shrinkage più forte per "2" (alpha max 0.7 in `fit_temperatures`, come U15 max 0.6). Calibrazione resta walk-forward (solo dati precedenti a ogni partita). NON escluso da Precisa in v7.4: la correzione è già applicata e va verificata. Se dopo la correzione lo scarto resta < -10pt su 240/Tutto, in v7.5 escluderemo "2" da Precisa con avviso come Under 1.5.
- Statistiche "2" per dimensione: bottone "Calcola statistiche 2 per 60 / 120 / 240 / Tutto" — 4 backtest walk-forward separati, tabella con n pick, hit %, prob media calibrata, scarto Hit-Prob per ciascuna dimensione. Se la sovrastima si conferma su campioni più grandi, la correzione resta; se si conferma < -10pt su 240/Tutto dopo correzione, si passa a esclusione in v7.5.
- Avviso campione piccolo: ROI calcolato su <30 pick con quota → "Campione piccolo: ROI non significativo" + evidenza alla simulazione parallela invece del ROI principale.

## Come leggere copertura, ROI e diagnostica
- Tasso join sulle storiche: atteso ≥98% (v7.4). Se <98%, guarda "Prime 10 di N" e nomi CSV non visti.
- Copertura tutti i pick: può essere bassa se i pick sono combo senza quota — atteso.
- Copertura sui mercati con quota: deve essere ≥80%.
- ROI: solo su pick con quota. Se n<30, non significativo.
- Drawdown: peggior caduta dal picco su capitale 1000 €, solo su pick con quota.
- Filtro valore: il numero che conta è ROI OOS split-half, non miglior ROI in-sample.

## Verifica onesta — numeri prima/dopo
In questa chat non ho connessione a football-data.org né a football-data.co.uk, quindi NON ho potuto eseguire il backtest reale Serie A qui. Non ho inventato numeri.

**Prima (da te, v7.3 verificato online, Serie A, Precisa ON, calibrazione ON, 10 €):**
- Join: 501/528 (94,9%), nessun "id:NNN", ID risolti 23/23. 27 non abbinate tutte Parma.
- Backtest 60: log-loss 0.979, 1X2 52%, 39 pick, hit 56% vs 59%; copertura 17/39 (81% sui mercati con quota); ROI -27,8% su 17 pick, profitto -47,20 €, drawdown 52,90 €. Parallela ROI -14,8% su 25 pick.
- Backtest Tutto: 91 pick, hit 57% vs 46%; ROI +44,7% ma su soli 3 pick con quota (88/91 combo senza quota), quindi senza significato; parallela ROI -4,8% su 40 pick.
- Segno "2" backtest 60: 14 pick, hit 35,7% vs 60,5%.

**Verifica logica qui con righe di esempio:**
- Canonical: "Parma Calcio 1913" → "parma" OK, "Parma 1913" → "parma" OK, "Como 1907" → "como" OK, "AC Pisa 1909" → "pisa" OK, "FC Internazionale Milano" → "inter" OK.
- De-vig: quote 2.20/3.20/3.10 → implicite de-vig 41.7%/28.7%/29.6% somma 1.0. p_cal 0.50 vs imp 0.417 → edge +8.3pt, EV +10.0%. O/U: quote 1.90/1.90 → imp 50%, p 0.55 → edge +5.0pt, EV +4.5%. Quota minima margine p=0.50 → 2.10.
- Diagnostica finta: Parma-Como + Inter-Monza abbinati, Parma-Inter del giorno dopo NON abbinato (fallback solo-casa stretto non scatta perché Inter ha partita in CSV in ±1 giorno) → storiche 3, abbinate 2, tasso 66.7%, unmatched_total 1.
- Fit temps: con "2" sovrastimato, alpha "2" = 0.4 (≤0.7), alpha U15 = 0.4 (≤0.6).
- Backtest finto con quote fisse: sensibilità e split-half calcolati, n sempre visibile. Con quote fisse artificiali le 4 soglie coincidono (edge sempre >0.08): in dati reali le soglie separano. Filtro edge basso verificato: p=0.35, quota 2.20 → edge -6.7pt → filtrato a 0.03/0.05/0.08.
- By-market: colonna "Prob. media % (calibrata)" + "Quota minima con margine (1.05/p)" per combo.

**Dopo (v7.4) — valori attesi da verificare tu online, stesso periodo, Precisa ON:**
- Join storiche ≥98%, Parma abbinato, totale non abbinate dichiarato ("Prime 10 di N", N atteso ≤10 se solo Parma era mancante, altrimenti N = resto).
- Backtest dettagliato: numero partite analizzate + intervallo date visibili, probabilità etichettata calibrata.
- Precisa invariata: 5 pick su 12, soglie 0.045/0.090, override spento.
- Tabella sensibilità filtro valore (senza filtro, 0.03/0.05/0.08) + split-half OOS, n pick sempre visibile accanto a ogni ROI. Default 0.05 come ipotesi, non ottimo.
- Statistiche "2" per 60/120/240/Tutto: se dopo correzione v7.4 lo scarto "2" su 240/Tutto resta < -10pt, in v7.5 si esclude "2" da Precisa.
- Avviso campione piccolo se ROI su <30 pick con quota; combo con "Valore non verificabile" + quota minima con margine.
- Non promettere ROI positivo: obiettivo è misurare onestamente se il filtro valore migliora le cose fuori campione.

## Passi per caricare
1. Scarica lo zip. Contiene SOLO: app.py + GUIDA_v7.4.md + README.md + requirements.txt. Niente picks_log.csv.
2. Su GitHub in albertodeploy32/donny: sostituisci SOLO app.py (e GUIDA se vuoi).
3. Su Streamlit Cloud: Manage app → Reboot. Verifica in alto: deve dire v7.4.
4. Sidebar: Carica quote reali → Diagnostica quote (tasso ≥98%, Parma abbinato, "Prime 10 di N") → Esegui backtest 60 e Tutto con Precisa ON → controlla due coperture, tabella sensibilità, split-half OOS, avviso campione piccolo.
5. Bottone "Statistiche 2 per 60/120/240/Tutto" → verifica se la correzione ha ridotto lo scarto "2".
6. Controlla Storico pick: senza duplicati, ~5 pick su 12 in Precisa, avviso Under 1.5 escluso visibile, filtro valore dal vivo solo se inserisci quote reali.
