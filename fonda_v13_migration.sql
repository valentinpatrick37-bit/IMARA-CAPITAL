-- FONDA v1.3 — à exécuter une fois dans Supabase > SQL Editor (après schema.sql). Rejouable.
-- Le moteur (PC) écrit avec la clé service_role ; l'app lit avec l'utilisateur connecté.

create table if not exists public.fonda_auto (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references auth.users(id) on delete cascade,
  report_date date not null,
  slot text not null check (slot in ('morning','midday','evening')),
  slot_idx smallint not null default 0,
  quality text,                                   -- FULL / PARTIAL / MINIMAL / NONE
  auto_pillars jsonb not null default '{}'::jsonb, -- ex. {"gold":{"real":1,"usd":2}, ...} (-2..+2, piliers absents = donnée indisponible)
  details jsonb not null default '{}'::jsonb,      -- base de calcul + événements utilisés
  partial_scores jsonb not null default '{}'::jsonb,
  engine_version text,
  created_at timestamptz not null default now(),
  unique (user_id, report_date, slot)
);

alter table public.fonda_auto enable row level security;
drop policy if exists "read own auto" on public.fonda_auto;
create policy "read own auto" on public.fonda_auto for select to authenticated using (user_id = auth.uid());
-- Pas de policy d'écriture : seul le moteur (service_role, qui contourne la RLS) écrit.
