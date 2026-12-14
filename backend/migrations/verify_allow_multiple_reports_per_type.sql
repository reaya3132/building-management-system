-- Verification of allow_multiple_reports_per_type.sql. Read only: changes nothing.
--   psql "$DATABASE_URL" -v ON_ERROR_STOP=1 -f backend/migrations/verify_allow_multiple_reports_per_type.sql
-- Expected: one NOTICE line "OK ..." per check and a final "ALL CHECKS PASSED".

BEGIN;

DO $v$
DECLARE
    i regclass := to_regclass('public.ix_periodic_reports_folder_type_building');
BEGIN
    IF i IS NULL OR coalesce(obj_description(i, 'pg_class'), '') <> 'owner:allow_multiple_reports_per_type' THEN
        RAISE EXCEPTION 'Missing ix_periodic_reports_folder_type_building or its marker';
    END IF;
    RAISE NOTICE 'OK new index exists and is marked';

    -- No unique index other than the primary key: nothing limits the number of reports.
    IF EXISTS (SELECT 1 FROM pg_index
                WHERE indrelid = 'public.periodic_reports'::regclass AND indisunique AND NOT indisprimary) THEN
        RAISE EXCEPTION 'A unique index is still defined on periodic_reports';
    END IF;
    RAISE NOTICE 'OK no unique index limits the reports';

    RAISE NOTICE 'ALL CHECKS PASSED';
END
$v$;

ROLLBACK;
