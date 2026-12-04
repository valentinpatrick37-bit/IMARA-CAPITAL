-- Permissions pour live sync : lecture par l'app authentifiee, ecriture serveur uniquement.
revoke all privileges on table public.live_positions, public.trade_events from anon, authenticated;
grant select on table public.live_positions, public.trade_events to authenticated;
grant all privileges on table public.live_positions, public.trade_events to service_role;
revoke all privileges on sequence public.trade_events_id_seq from anon, authenticated;
grant usage, select on sequence public.trade_events_id_seq to service_role;