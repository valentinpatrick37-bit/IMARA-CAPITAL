-- Add explicit completion events for Optimizer runs, including runs with no robust proposal.
begin;
alter table public.strategy_events
  drop constraint if exists strategy_events_event_type_check;
alter table public.strategy_events
  add constraint strategy_events_event_type_check
  check (event_type in (
    'WATCH','OFF','PROBATION','ACTIVE',
    'OPTIMIZER_PROPOSAL','OPTIMIZER_COMPLETED','OPTIMIZER_APPROVAL_CONFLICT',
    'OPTIMIZER_APPLIED','OPTIMIZER_REJECTED',
    'BROKER_COST_WARNING'
  ));
commit;
