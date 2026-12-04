-- Evite la reevaluation de auth.uid() pour chaque ligne en lecture RLS.
drop policy if exists "own live positions" on public.live_positions;
create policy "own live positions" on public.live_positions
for select to authenticated
using ((select auth.uid()) = user_id);

drop policy if exists "own trade events" on public.trade_events;
create policy "own trade events" on public.trade_events
for select to authenticated
using ((select auth.uid()) = user_id);