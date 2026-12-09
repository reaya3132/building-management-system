-- Rollback of add_checklist_folder_report_links.sql.
--
-- Drops ONLY the objects carrying the 'owner:add_checklist_folder_report_links'
-- marker: the table checklist_folder_type_report_types and the constraint
-- uq_checklist_items_id_type. checklist_items and audit_logs history are kept.
--
-- It STOPS without changing anything when:
--   * the link table holds rows (the links are business data - export them first);
--   * the table or the constraint exists without the marker;
--   * any other foreign key uses uq_checklist_items_id_type (a later stage).
--
-- Deploy order: roll the CODE back first, then run:
--   psql "$DATABASE_URL" -v ON_ERROR_STOP=1 -f backend/migrations/rollback_add_checklist_folder_report_links.sql

BEGIN;

DO $chk$
DECLARE
    marker CONSTANT text := 'owner:add_checklist_folder_report_links';
    n bigint;
    deps text;
BEGIN
    IF to_regclass('public.checklist_folder_type_report_types') IS NOT NULL THEN
        IF coalesce(obj_description(to_regclass('public.checklist_folder_type_report_types'), 'pg_class'), '') <> marker THEN
            RAISE EXCEPTION 'public.checklist_folder_type_report_types has no migration marker; not dropping anything.';
        END IF;
        SELECT count(*) INTO n FROM public.checklist_folder_type_report_types;
        IF n > 0 THEN
            RAISE EXCEPTION 'public.checklist_folder_type_report_types holds % row(s); export or delete them first. Nothing was changed.', n;
        END IF;
    END IF;

    IF EXISTS (SELECT 1 FROM pg_constraint
                WHERE conrelid = to_regclass('public.checklist_items') AND conname = 'uq_checklist_items_id_type') THEN
        IF coalesce((SELECT obj_description(oid, 'pg_constraint') FROM pg_constraint
                      WHERE conrelid = 'public.checklist_items'::regclass
                        AND conname = 'uq_checklist_items_id_type'), '') <> marker THEN
            RAISE EXCEPTION 'uq_checklist_items_id_type has no migration marker; not dropping anything.';
        END IF;
        -- Foreign keys onto (id, checklist_type) other than this migration's own two.
        SELECT string_agg(conrelid::regclass::text || '.' || conname, ', ')
          INTO deps
          FROM pg_constraint
         WHERE contype = 'f'
           AND confrelid = 'public.checklist_items'::regclass
           AND array_length(confkey, 1) = 2
           AND conname NOT IN ('fk_cftrt_folder_type', 'fk_cftrt_report_type');
        IF deps IS NOT NULL THEN
            RAISE EXCEPTION 'Other foreign keys use (id, checklist_type) of checklist_items (%); roll back those stages first.', deps;
        END IF;
    END IF;
END
$chk$;

DROP TABLE IF EXISTS checklist_folder_type_report_types;
ALTER TABLE checklist_items DROP CONSTRAINT IF EXISTS uq_checklist_items_id_type;

COMMIT;
