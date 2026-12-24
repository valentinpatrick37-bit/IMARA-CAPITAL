alter table public.strategy_lab_jobs
  drop constraint if exists strategy_lab_jobs_action_check;
alter table public.strategy_lab_jobs
  add constraint strategy_lab_jobs_action_check
  check (action in ('SCORE_WHATIF','PARAM_WHATIF','HISTORY_LOAD','HISTORY_RECALCULATE','APPLY_PARAMS','GET_PARAMS'));