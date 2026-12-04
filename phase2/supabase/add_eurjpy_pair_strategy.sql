-- DEPRECATED — DO NOT RUN.
-- EURJPY has deliberately been deferred by the project owner and is not part
-- of the active IMARA instrument universe. This historical migration previously
-- added EURJPY to account allowlists and must no longer be applied.
--
-- For an existing database that has already accepted EURJPY, run:
--   phase2/supabase/imara_fonda_gbp_jpy_upgrade.sql
-- That migration removes EURJPY from allowed symbols and policy maps while
-- adding GBP/JPY macro observation support and GB/JP calendar support.
DO $$
BEGIN
  RAISE NOTICE 'Deprecated migration skipped: EURJPY remains deferred.';
END $$;
