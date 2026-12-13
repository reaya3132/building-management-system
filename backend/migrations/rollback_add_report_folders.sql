-- Rollback of add_report_folders.sql.
--
-- Drops ONLY the two tables carrying the 'owner:add_report_folders' marker:
-- report_folder_addresses and report_folders. projects, buildings, the checklist
-- catalog and audit_logs history are kept.
--
-- It STOPS without changing anything when:
--   * either table holds rows (folders are business data - export them first);
--   * either table exists without the marker;
--   * another table has a foreign key onto report_folders (a later stage, e.g.
--     periodic_reports - roll that stage back first).
--
-- Deploy order: roll the CODE back first, then run:
--   psql "$DATABASE_URL" -v ON_ERROR_STOP=1 -f backend/migrations/rollback_add_report_folders.sql

BEGIN;

DO $chk$
DECLARE
    marker CONSTANT text := 'owner:add_report_folders';
    t text;
    n bigint;
    deps text;
BEGIN
    FOREACH t IN ARRAY ARRAY['report_folder_addresses', 'report_folders'] LOOP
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

    IF to_regclass('public.report_folders') IS NOT NULL THEN
        SELECT string_agg(conrelid::regclass::text || '.' || conname, ', ')
          INTO deps
          FROM pg_constraint
         WHERE contype = 'f'
           AND confrelid = 'public.report_folders'::regclass
           AND conrelid IS DISTINCT FROM to_regclass('public.report_folder_addresses');
        IF deps IS NOT NULL THEN
            RAISE EXCEPTION 'Other tables reference report_folders (%); roll back those stages first.', deps;
        END IF;
    END IF;
END
$chk$;

DROP TABLE IF EXISTS report_folder_addresses;
DROP TABLE IF EXISTS report_folders;

COMMIT;
