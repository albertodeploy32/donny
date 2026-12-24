# Donny v7.7.1 — GUIDA — fix persistenza quote automatiche

Solo correzione bug dalla v7.7. Modello Dixon-Coles, selezione, soglie Precisa (MIN_KL 0,045 / MIN_EDGE 0,090), calibrazione e backtest congelati: funzioni modello byte-identiche alla v7.7 (verificato). Backtest attesi invariati (60: 34 pick, hit 47% vs 61%, log-loss 1,030; Tutto 480: 95 pick, hit 57% vs 46%, log-loss 1,030).

## Bug 24/12/2026 e diagnosi

Premendo "Aggiorna quote automatiche" l'app dichiarava 5 compilati pinnacle, ma dopo ricaricamento le quote erano sparite (10 pick, nessun duplicato, nessun errore). Nel codice v7.7 c'erano tre difetti che rendevano possibile un successo falso silenzioso:

1. L'eventuale errore di salvataggio Supabase veniva mostrato con un avviso subito prima del ricaricamento automatico della pagina: l'avviso spariva e restava solo il report "compilati 5" calcolato in sessione, senza rilettura.
2. La scrittura era un upsert completo senza richiesta della riga restituita: se la policy UPDATE RLS per `anon` manca (o la riga non viene aggiornata), la risposta puo non contenere nessuna riga aggiornata e l'app la contava comunque come successo.
3. L'auto-registrazione al caricamento poteva riscrivere righe esistenti con upsert completo: se la sessione partiva da una copia vuota/non aggiornata, rischiava di azzerare quota/bookmaker/provenienza salvati.

Non posso vedere il tuo Supabase da questa chat, quindi non affermo quale dei tre ha colpito nel tuo caso: la v7.7.1 li chiude tutti e, se la scrittura fallisce ancora, mostra status/motivo invece di dichiarare successo.

## Correzioni v7.7.1

- **Scrittura quote con PATCH** solo dei campi quota (reale o chiusura) sulla riga esistente, con `return=representation`: risposta senza riga = errore esplicito, mai successo.
- **Verifica dopo scrittura**: rilettura da Supabase e confronto quota/bookmaker/fonte (e timestamp). "Compilati N" conta solo le righe confermate dalla rilettura. Stessa regola per chiusura automatica, salvataggio manuale quota, correzione manuale e risoluzione pick. Registro e dashboard riletti da Supabase dopo ogni scrittura.
- **Niente crediti a vuoto**: prima delle chiamate The Odds API, controllo colonne provenienza e controllo scrivibilita (PATCH no-op di prova su una riga esistente). Se Supabase non e scrivibile, stop: nessuna chiamata API, nessun credito consumato, SQL policy mostrato. Se nonostante tutto una scrittura fallisce dopo le chiamate, l'app dichiara esplicitamente crediti consumati senza salvare.
- **Auto-registrazione insert-only**: al caricamento inserisce solo chiavi nuove (`ignore-duplicates`); una riga esistente non viene mai riscritta, quindi quota reale, chiusura, bookmaker, fonte, timestamp, giocato e risoluzione non possono essere azzerati da li. Se la riga esisteva in Supabase ma non in sessione, il registro viene riletto da Supabase.
- **Fallback bookmaker per esito**: per ogni pick prova pinnacle, poi bet365, poi betfair_ex_eu finche uno offre l'esito cercato; registra chi ha fornito la quota. "Non abbinato" solo se nessuno dei tre offre l'esito, con elenco dei bookmaker provati e motivo per ciascuno. Mai quota migliore tra tutti: resta la priorita fissa.
- Combo sempre vuote e segnalate manuali; nessun campo gia compilato sovrascritto.

## SQL da eseguire una volta in Supabase

Se le quote non restavano salvate, esegui in SQL Editor (idempotente, non cancella dati). Serve la policy **update** per `anon` (chiave anon public, mai service_role/secret):

```sql
grant usage on schema public to anon, authenticated;
grant select, insert, update on table public.live_picks to anon, authenticated;
alter table public.live_picks enable row level security;
drop policy if exists "anon read live_picks" on public.live_picks;
drop policy if exists "anon write live_picks" on public.live_picks;
drop policy if exists "live_picks select anon authenticated" on public.live_picks;
drop policy if exists "live_picks insert anon authenticated" on public.live_picks;
drop policy if exists "live_picks update anon authenticated" on public.live_picks;
create policy "live_picks select anon authenticated" on public.live_picks for select to anon, authenticated using (true);
create policy "live_picks insert anon authenticated" on public.live_picks for insert to anon, authenticated with check (true);
create policy "live_picks update anon authenticated" on public.live_picks for update to anon, authenticated using (true) with check (true);
```

Le 6 colonne provenienza v7.7 restano quelle gia presenti; se mancassero, l'app mostra il loro SQL e si ferma prima delle chiamate API.

## Verifica con dati finti (in questa chat)

Supabase e The Odds API simulati, nessun credito reale consumato:

- Cagliari-Genoa Under 2.5: pinnacle senza esito Under, compilato da **bet365 1.85** e confermato in rilettura.
- Genoa-Monza Over 3.5: pinnacle e bet365 senza esito, compilato da **betfair_ex_eu 3.10** e confermato.
- Nessuno offre l'esito: non abbinato con elenco provati (pinnacle/bet365/betfair_ex_eu e motivo).
- Combo vuota e segnalata manuale.
- Errore scrittura simulato (PATCH senza riga, come policy UPDATE mancante): preflight fallisce prima dell'API; scrittura non confermata, errore mostrato, nessun successo dichiarato, dato in DB invariato.
- Insert-only: rigenerare un pick esistente con quota vuota non tocca la riga salvata (quota/bookmaker restano); merge di sessione preserva i campi compilati.
- Modello/backtest byte-identici alla v7.7.

La persistenza reale dopo ricaricamento/reboot la verifichi tu online: premi "Aggiorna quote automatiche", controlla "compilati e confermati da rilettura Supabase", ricarica la pagina e verifica quota/bookmaker/fonte/orario nel registro.

## Passi

1. GitHub albertodeploy32/donny: sostituisci SOLO `app.py` (GUIDA/SQL se vuoi). Non toccare secrets esistenti.
2. Supabase SQL Editor: esegui lo SQL policy qui sopra (una volta).
3. Reboot: in alto v7.7.1, backtest identici, 10 pick 2-5 gennaio 2027 senza duplicati.
4. Premi "Aggiorna quote automatiche": attesi i 5 pinnacle gia visti piu, se offerti, Cagliari-Genoa Under 2.5 e Genoa-Monza Over 3.5 dal primo bookmaker che offre l'esito; 3 combo manuali. Poi ricarica pagina: le quote devono restare.
