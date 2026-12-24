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
  manual_note text,
  odds_source text,
  odds_bookmaker text,
  odds_fetched_at text,
  closing_source text,
  closing_bookmaker text,
  closing_fetched_at text
);
create index if not exists live_picks_match_datetime_idx on public.live_picks (match_datetime);
create index if not exists live_picks_market_group_idx on public.live_picks (market_group);
-- v7.6: grant API (nei progetti nuovi le tabelle non sono esposte all'API di default).
-- Rieseguire questo SQL e' sicuro: non cancella i dati esistenti.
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

-- v7.7: colonne provenienza quote automatiche/manuali.
-- Da eseguire UNA VOLTA in Supabase SQL Editor se la tabella esiste gia' (idempotente, non cancella dati).
alter table public.live_picks add column if not exists odds_source text;
alter table public.live_picks add column if not exists odds_bookmaker text;
alter table public.live_picks add column if not exists odds_fetched_at text;
alter table public.live_picks add column if not exists closing_source text;
alter table public.live_picks add column if not exists closing_bookmaker text;
alter table public.live_picks add column if not exists closing_fetched_at text;

-- v7.7.1: policy RLS esplicite select/insert/update per anon e authenticated.
-- Da eseguire UNA VOLTA in Supabase SQL Editor se le quote automatiche non restano salvate
-- (idempotente, non cancella dati). La policy UPDATE serve perche' le quote si scrivono
-- con PATCH sulla riga esistente usando la chiave anon public.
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
