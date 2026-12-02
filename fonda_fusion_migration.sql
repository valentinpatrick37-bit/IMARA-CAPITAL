-- IMARA FONDA fusion 60/40
-- Scores are appended by the local Python bot; the mobile app reads them through authenticated RLS.
create table if not exists public.fonda_scores (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references auth.users(id) on delete cascade,
  symbol text not null check (symbol in ('XAUUSD','EURUSD')),
  macro_score numeric,
  technical_score numeric,
  final_score numeric,
  bias text not null check (bias in ('BULL','BEAR','NEUTRAL')),
  macro_quality text,
  macro_coverage_pct numeric check (macro_coverage_pct is null or (macro_coverage_pct >= 0 and macro_coverage_pct <= 100)),
  components jsonb not null default '{}'::jsonb,
  engine_version text not null,
  created_at timestamptz not null default now(),
  check (macro_score is null or (macro_score >= -1 and macro_score <= 1)),
  check (technical_score is null or (technical_score >= -1 and technical_score <= 1)),
  check (final_score is null or (final_score >= -1 and final_score <= 1))
);
create index if not exists fonda_scores_user_symbol_time_idx
  on public.fonda_scores(user_id, symbol, created_at desc);
alter table public.fonda_scores enable row level security;
drop policy if exists "own fonda scores" on public.fonda_scores;
create policy "own fonda scores" on public.fonda_scores
  for select to authenticated using (user_id = auth.uid());
comment on table public.fonda_scores is
  'FONDA hybrid score: final = 0.60 * macro + 0.40 * technical; both inputs normalized to [-1,+1].';
