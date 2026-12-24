-- Bidirectional command queue for mobile Strategy Lab and Python MT5 engine.
create table if not exists public.strategy_lab_jobs (
  id uuid primary key default gen_random_uuid(),
  account_id uuid not null references public.accounts(id) on delete cascade,
  user_id uuid not null references auth.users(id) on delete cascade,
  action text not null check (action in ('SCORE_WHATIF','PARAM_WHATIF','HISTORY_LOAD','HISTORY_RECALCULATE','APPLY_PARAMS')),
  symbol text not null default '',
  strategy text not null default '',
  payload jsonb not null default '{}'::jsonb,
  status text not null default 'queued' check (status in ('queued','running','completed','failed','cancelled')),
  progress integer not null default 0 check (progress between 0 and 100),
  result jsonb not null default '{}'::jsonb,
  error text,
  requested_at timestamptz not null default now(),
  started_at timestamptz,
  finished_at timestamptz
);
create index if not exists strategy_lab_jobs_account_recent_idx
  on public.strategy_lab_jobs(account_id, requested_at desc);
create index if not exists strategy_lab_jobs_queue_idx
  on public.strategy_lab_jobs(account_id, status, requested_at)
  where status = 'queued';
alter table public.strategy_lab_jobs enable row level security;
revoke all on public.strategy_lab_jobs from anon, authenticated;
grant select, insert on public.strategy_lab_jobs to authenticated;
create policy strategy_lab_jobs_select_own on public.strategy_lab_jobs
  for select to authenticated using (
    user_id = (select auth.uid()) and exists (
      select 1 from public.accounts a where a.id = account_id and a.user_id = (select auth.uid())
    )
  );
create policy strategy_lab_jobs_insert_own on public.strategy_lab_jobs
  for insert to authenticated with check (
    user_id = (select auth.uid()) and exists (
      select 1 from public.accounts a where a.id = account_id and a.user_id = (select auth.uid())
    )
  );
do $$ begin
  if not exists (
    select 1 from pg_publication_tables
    where pubname='supabase_realtime' and schemaname='public' and tablename='strategy_lab_jobs'
  ) then
    alter publication supabase_realtime add table public.strategy_lab_jobs;
  end if;
end $$;
