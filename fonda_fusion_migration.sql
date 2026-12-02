-- IMARA FONDA HYBRID 60/40 — migration idempotente
-- A executer une seule fois dans Supabase > SQL Editor.
-- Le bot Python local ecrit avec sa cle privee; l'app Flutter lit via RLS.

create table if not exists public.fonda_scores (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references auth.users(id) on delete cascade,
  account_id uuid null references public.accounts(id) on delete cascade,
  source_bot text,
  symbol text not null check (symbol in ('XAUUSD', 'EURUSD')),
  macro_score numeric null check (macro_score is null or macro_score between -1 and 1),
  technical_score numeric null check (technical_score is null or technical_score between -1 and 1),
  final_score numeric null check (final_score is null or final_score between -1 and 1),
  bias text not null check (bias in ('BULL', 'BEAR', 'NEUTRAL')),
  macro_quality text,
  fusion_quality text,
  macro_coverage_pct numeric null check (macro_coverage_pct is null or macro_coverage_pct between 0 and 100),
  components jsonb not null default '{}'::jsonb,
  engine_version text not null,
  created_at timestamptz not null default now()
);

-- Compatibilite si une version precedente de la table existe deja.
alter table public.fonda_scores add column if not exists account_id uuid null references public.accounts(id) on delete cascade;
alter table public.fonda_scores add column if not exists source_bot text;
alter table public.fonda_scores add column if not exists fusion_quality text;
alter table public.fonda_scores add column if not exists components jsonb not null default '{}'::jsonb;

create index if not exists fonda_scores_user_symbol_time_idx
  on public.fonda_scores(user_id, symbol, created_at desc);
create index if not exists fonda_scores_account_time_idx
  on public.fonda_scores(account_id, created_at desc);

alter table public.fonda_scores enable row level security;
drop policy if exists "own fonda scores" on public.fonda_scores;
create policy "own fonda scores" on public.fonda_scores
  for select to authenticated using (user_id = auth.uid());

comment on table public.fonda_scores is
  'FONDA hybrid: final = 0.60 * macro + 0.40 * technical, normalized to [-1,+1]. Missing component uses the available component alone and marks fusion_quality PARTIAL.';
