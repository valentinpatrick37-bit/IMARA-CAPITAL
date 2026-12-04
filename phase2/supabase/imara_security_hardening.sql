-- Retire les droits RPC inutiles sur le trigger event et fixe le search_path du validateur MT5.
revoke execute on function public.rls_auto_enable() from public, anon, authenticated;
alter function public.imara_validate_execution_command() set search_path = pg_catalog;