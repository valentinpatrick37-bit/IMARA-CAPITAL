-- Allow EURJPY in the shared FONDA score table, matching the engine and app.
-- No existing rows are changed; this only aligns the database constraint with
-- the five supported instruments.
alter table public.fonda_scores
  drop constraint if exists fonda_scores_symbol_check;

alter table public.fonda_scores
  add constraint fonda_scores_symbol_check
  check (symbol = any (array['XAUUSD','EURUSD','GBPUSD','USDJPY','EURJPY']::text[]));
