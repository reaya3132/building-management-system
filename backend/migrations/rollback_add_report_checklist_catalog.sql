-- Rollback of add_report_checklist_catalog.sql.
--
-- Drops ONLY the two tables carrying the 'owner:add_report_checklist_catalog'
-- marker, and removes the IAM rows of the new resource type
-- (iam_resource_policies.resource_type = 'checklists_reports'). audit_logs history is kept.
--
-- It STOPS without changing anything when:
--   * either table holds rows (the catalog is business data - export it first);
--   * a table exists without the marker (not created by the migration);
--   * any object outside these two tables depends on them (a later stage, e.g.
--     report_folders or periodic_reports, references checklist_items: roll that
--     stage back first).
--
-- Deploy order: roll the CODE back first, then run:
--   psql "$DATABASE_URL" -v ON_ERROR_STOP=1 -f backend/migrations/rollback_add_report_checklist_catalog.sql

BEGIN;

DO $chk$
DECLARE
    marker CONSTANT text := 'owner:add_report_checklist_catalog';
    t text;
    n bigint;
    deps text;
BEGIN
    FOREACH t IN ARRAY ARRAY['checklist_items', 'checklist_item_default_assignees'] LOOP
        IF to_regclass('public.' || t) IS NULL THEN
            CONTINUE;
        END IF;
        IF coalesce(obj_description(('public.' || t)::regclass, 'pg_class'), '') <> marker THEN
            RAISE EXCEPTION 'public.% has no migration marker; not dropping anything.', t;
        END IF;
        EXECUTE format('SELECT count(*) FROM public.%I', t) INTO n;
        IF n > 0 THEN
            RAISE EXCEPTION 'public.% holds % row(s); export or delete them first. Nothing was changed.', t, n;
        END IF;
    END LOOP;

    -- Foreign keys from other tables into checklist_items (a later stage).
    IF to_regclass('public.checklist_items') IS NOT NULL THEN
        SELECT string_agg(conrelid::regclass::text || '.' || conname, ', ')
          INTO deps
          FROM pg_constraint
         WHERE contype = 'f'
           AND confrelid = 'public.checklist_items'::regclass
           AND conrelid <> 'public.checklist_item_default_assignees'::regclass;
        IF deps IS NOT NULL THEN
            RAISE EXCEPTION 'Other tables reference checklist_items (%); roll back those stages first.', deps;
        END IF;
    END IF;
END
$chk$;

DROP TABLE IF EXISTS checklist_item_default_assignees;
DROP TABLE IF EXISTS checklist_items;

DELETE FROM iam_resource_policies WHERE resource_type = 'checklists_reports';

COMMIT;
