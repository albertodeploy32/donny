# Donny v7.8 — GUIDA — quote automatiche 5 campionati

Dalla v7.7.1 verificata online. Modello Dixon-Coles, selezione, soglie Precisa (MIN_KL 0,045 / MIN_EDGE 0,090), calibrazione e backtest congelati: funzioni modello byte-identiche alla v7.7.1 (verificato). Backtest Serie A attesi identici (60: 34 pick, hit 47% vs 61%, log-loss 1,030; Tutto 480: 95 pick, hit 57% vs 46%, log-loss 1,030).

## Mappatura campionato -> sport key The Odds API

- Serie A -> `soccer_italy_serie_a`
- Premier League -> `soccer_epl`
- La Liga -> `soccer_spain_la_liga`
- Bundesliga -> `soccer_germany_bundesliga`
- Ligue 1 -> `soccer_france_ligue_one`

Dichiarata in interfaccia (caption sezione quote automatiche) e qui. Campionato senza mappatura: pick segnalato non abbinato con motivo esplicito, mai saltato in silenzio, nessuna chiamata per quel pick.

## Regole (invariate dalla v7.7.1, ora per tutti i campionati)

- Chiave solo da `st.secrets` `ODDS_API_KEY`, mai mostrata. Nessuna chiamata al caricamento: solo pulsante **Aggiorna quote automatiche** / **Registra quote di chiusura**.
- Regioni `eu`, quote decimali. Priorita bookmaker fissa pinnacle -> bet365 -> betfair_ex_eu, fallback per esito, mai quota migliore a posteriori.
- Compila solo campi vuoti di pick futuri non-combo prima del calcio d'inizio; mai sovrascrivere quote manuali. Chiusure solo entro 6 ore dal calcio d'inizio, tutti i campionati.
- Combo sempre a mano (11 senza quota nel registro espanso a 43 pick), mai stimate moltiplicando quote singole.
- Provenienza salvata (fonte, bookmaker, timestamp). Verifica dopo scrittura con rilettura da Supabase: successo dichiarato solo per righe confermate. Controllo scrivibilita prima delle chiamate API: nessun credito consumato se lo schema non e scrivibile.
- Crediti usati/rimasti dagli header `x-requests-remaining` / `x-requests-used` mostrati a fine operazione.
- Alias squadre per i 4 nuovi campionati (es. Brighton Hove / Brighton and Hove Albion, Borussia M'gladbach / Borussia Monchengladbach, Atletico Madrid, Paris Saint Germain, 1. FC Koln, FSV Mainz 05). Non abbinati elencati con campionato, partita, mercato e motivo, distinguendo "partita non trovata" da "esito non offerto dai bookmaker provati (elenco)".
- Efficienza crediti: una chiamata bulk per campionato con pick da compilare, solo mercati h2h/totals effettivamente necessari (se servono solo mercati aggiuntivi, elenco eventi); chiamate per-evento solo dove servono alternate_totals/double_chance/btts; tetto dichiarato 30 chiamate per-evento per clic (globale, 5 campionati). Campionati senza pick vuoti non vengono chiamati.
- Dashboard: breakdown per campionato (registrati validi, con quota in tempo, risolti con quota in tempo, hit%, ROI, CLV medio per lega) accanto al breakdown per gruppo mercato, denominatori espliciti, avviso campione piccolo per lega (<10).
- Supabase: chiave anon public, mai service_role/secret. **Nessuna colonna nuova per la v7.8: nessuno SQL da eseguire.** Lo SQL nello zip e quello gia in uso (v7.7.1), incluso solo per riferimento.
- Obiettivo misurare onestamente: nessuna promessa di ROI positivo.

## Esito atteso con il registro attuale (43 pick)

Premendo una volta **Aggiorna quote automatiche**: candidati non-combo futuri senza quota = Premier League 8, La Liga 9, Bundesliga 5, Ligue 1 3, Serie A 2 (gia non abbinati in precedenza, riprovati con fallback per esito) = 27. Le 5 quote Serie A pinnacle gia salvate non vengono toccate; le 11 combo restano vuote e segnalate manuali.

Chiamate previste: 1 bulk per ciascuno dei 5 campionati con candidati (mercati h2h/totals solo se necessari in quel campionato; Serie A con soli Under 2.5/Over 3.5 chiederebbe solo totals in bulk) + chiamate per-evento solo per gli eventi con mercati aggiuntivi (alternate_totals/double_chance/btts), tetto 30 per clic. Crediti stimati: bulk = 1 credito per mercato richiesto x 1 regione (quindi 1-2 per campionato, massimo 10 se tutti chiedono h2h+totals); per-evento = 1 credito per mercato richiesto. Il totale esatto dipende dai mercati dei 27 pick; a fine operazione l'app mostra crediti usati/rimasti dagli header.

## Verifica con dati finti (in questa chat)

Registro sintetico 43 pick (5 Serie A gia quotati, 27 candidati con la distribuzione sopra, 11 combo), The Odds API simulata, nessun credito reale:

- Alias verificati: Brighton Hove, Atletico Madrid, Borussia M'gladbach, Paris Saint Germain, 1. FC Koln, FSV Mainz 05 abbinati ai nomi API.
- Bulk chiamata una volta per campionato con candidati, mercati solo necessari; per-evento solo mercati aggiuntivi.
- Combo vuote e segnalate; 5 quote esistenti intatte.
- Non abbinati distinti: partita non trovata vs esito non offerto (elenco provati) vs campionato senza mappatura.
- Chiusura entro 6 ore verificata su Premier League e Ligue 1.
- Dashboard per campionato popolata con denominatori.
- Modello/backtest byte-identici alla v7.7.1.

La persistenza reale e l'abbinamento con i nomi veri The Odds API li verifichi tu online al primo clic: controlla "compilati e confermati da rilettura Supabase", ricarica la pagina e verifica che le quote restino.

## Passi

1. GitHub albertodeploy32/donny: sostituisci SOLO `app.py` (GUIDA se vuoi). Non toccare secrets. Nessuno SQL da eseguire.
2. Reboot: in alto v7.8, backtest identici, 43 pick senza duplicati, 5 quote Serie A presenti.
3. Premi **Aggiorna quote automatiche** una volta: attesi compilati tra i 27 candidati (Premier 8, La Liga 9, Bundesliga 5, Ligue 1 3, Serie A 2 riprovati), 11 combo manuali. Poi ricarica pagina e dimmi compilati/non abbinati/crediti rimasti.
