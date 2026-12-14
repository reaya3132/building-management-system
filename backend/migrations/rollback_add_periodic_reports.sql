-- Rollback of add_periodic_reports.sql.
--
-- Drops ONLY the four tables carrying the 'owner:add_periodic_reports' marker:
-- report_cycle_assignees, report_cycles, periodic_report_assignees, periodic_reports.
-- Folders, buildings, suppliers, the catalog and audit_logs history are kept.
--
-- It STOPS without changing anything when:
--   * any of the four tables holds rows (reports are business data - export first);
--   * any of them exists without the marker;
--   * another table has a foreign key onto periodic_reports or report_cycles (a later
--     stage, e.g. report_notes - roll that stage back first).
--
-- Deploy order: roll the CODE back first, then run:
--   psql "$DATABASE_URL" -v ON_ERROR_STOP=1 -f backend/migrations/rollback_add_periodic_reports.sql

BEGIN;

DO $chk$
DECLARE
    marker CONSTANT text := 'owner:add_periodic_reports';
    own CONSTANT text[] := ARRAY['report_cycle_assignees', 'report_cycles',
                                 'periodic_report_assignees', 'periodic_reports'];
    t text;
    n bigint;
    deps text;
BEGIN
    FOREACH t IN ARRAY own LOOP
        IF to_regclass('public.' || t) IS NOT NULL THEN
            IF coalesce(obj_description(to_regclass('public.' || t), 'pg_class'), '') <> marker THEN
                RAISE EXCEPTION 'public.% has no migration marker; not dropping anything.', t;
            END IF;
            EXECUTE format('SELECT count(*) FROM public.%I', t) INTO n;
            IF n > 0 THEN
                RAISE EXCEPTION 'public.% holds % row(s); export or delete them first. Nothing was changed.', t, n;
            END IF;
        END IF;
    END LOOP;

    SELECT string_agg(conrelid::regclass::text || '.' || conname, ', ')
      INTO deps
      FROM pg_constraint
     WHERE contype = 'f'
       AND confrelid IN (SELECT to_regclass('public.' || x) FROM unnest(ARRAY['periodic_reports', 'report_cycles']) x)
       AND conrelid NOT IN (SELECT r FROM (SELECT to_regclass('public.' || x) AS r FROM unnest(own) x) s
                             WHERE r IS NOT NULL);
    IF deps IS NOT NULL THEN
        RAISE EXCEPTION 'Other tables reference the reports tables (%); roll back those stages first.', deps;
    END IF;
END
$chk$;

DROP TABLE IF EXISTS report_cycle_assignees;
DROP TABLE IF EXISTS report_cycles;
DROP TABLE IF EXISTS periodic_report_assignees;
DROP TABLE IF EXISTS periodic_reports;

COMMIT;
