-- Verification of add_checklist_folder_report_links.sql. Changes nothing: every test
-- insert runs inside a transaction that is rolled back at the end.
--   psql "$DATABASE_URL" -v ON_ERROR_STOP=1 -f backend/migrations/verify_add_checklist_folder_report_links.sql
-- Expected: one NOTICE line "OK ..." per check and a final "ALL CHECKS PASSED".

BEGIN;

DO $v$
DECLARE
    u int := (SELECT min(id) FROM users);
    folder_a int;
    folder_b int;
    report_id int;
BEGIN
    IF u IS NULL THEN
        RAISE EXCEPTION 'No user in users; cannot run the insert checks.';
    END IF;

    -- Structure -----------------------------------------------------------
    IF coalesce(obj_description('public.checklist_folder_type_report_types'::regclass, 'pg_class'), '')
       <> 'owner:add_checklist_folder_report_links' THEN
        RAISE EXCEPTION 'Missing table ownership marker';
    END IF;
    IF coalesce((SELECT obj_description(oid, 'pg_constraint') FROM pg_constraint
                  WHERE conrelid = 'public.checklist_items'::regclass
                    AND conname = 'uq_checklist_items_id_type'), '')
       <> 'owner:add_checklist_folder_report_links' THEN
        RAISE EXCEPTION 'Missing uq_checklist_items_id_type or its marker';
    END IF;
    RAISE NOTICE 'OK markers';

    IF to_regclass('public.ix_cftrt_report_type') IS NULL THEN
        RAISE EXCEPTION 'Missing index ix_cftrt_report_type';
    END IF;
    RAISE NOTICE 'OK index';

    IF to_regclass('public.report_folder_templates') IS NOT NULL THEN
        RAISE EXCEPTION 'report_folder_templates must not exist (replaced by catalog links)';
    END IF;
    RAISE NOTICE 'OK no report_folder_templates';

    -- Existing data: no link with a wrong side (cannot happen with the FKs; checked anyway)
    IF EXISTS (SELECT 1 FROM checklist_folder_type_report_types l
                 JOIN checklist_items f ON f.id = l.folder_type_item_id
                 JOIN checklist_items r ON r.id = l.report_type_item_id
                WHERE f.checklist_type <> 'folder_type' OR r.checklist_type <> 'report_type') THEN
        RAISE EXCEPTION 'A link has a side of the wrong type';
    END IF;
    RAISE NOTICE 'OK existing links have the right types';

    -- Valid rows ------------------------------------------------------------
    INSERT INTO checklist_items (checklist_type, name, created_at, created_by_user_id)
    VALUES ('folder_type', '__verify links folder a', now() AT TIME ZONE 'utc', u) RETURNING id INTO folder_a;
    INSERT INTO checklist_items (checklist_type, name, created_at, created_by_user_id)
    VALUES ('folder_type', '__verify links folder b', now() AT TIME ZONE 'utc', u) RETURNING id INTO folder_b;
    INSERT INTO checklist_items (checklist_type, name, created_at, created_by_user_id)
    VALUES ('report_type', '__verify links report', now() AT TIME ZONE 'utc', u) RETURNING id INTO report_id;

    INSERT INTO checklist_folder_type_report_types (folder_type_item_id, report_type_item_id, created_at, created_by_user_id)
    VALUES (folder_a, report_id, now() AT TIME ZONE 'utc', u),
           (folder_b, report_id, now() AT TIME ZONE 'utc', u);
    RAISE NOTICE 'OK one report type linked to two folder types';

    -- Rejected rows ---------------------------------------------------------
    BEGIN
        INSERT INTO checklist_folder_type_report_types (folder_type_item_id, report_type_item_id, created_at, created_by_user_id)
        VALUES (folder_a, report_id, now(), u);
        RAISE EXCEPTION 'FAILED: duplicate link accepted';
    EXCEPTION WHEN unique_violation THEN RAISE NOTICE 'OK duplicate link rejected';
    END;

    BEGIN
        INSERT INTO checklist_folder_type_report_types (folder_type_item_id, report_type_item_id, created_at, created_by_user_id)
        VALUES (report_id, folder_a, now(), u);
        RAISE EXCEPTION 'FAILED: link with swapped sides accepted';
    EXCEPTION WHEN foreign_key_violation THEN RAISE NOTICE 'OK sides must be folder type and report type';
    END;

    BEGIN
        INSERT INTO checklist_folder_type_report_types (folder_type_item_id, report_type_item_id, created_at, created_by_user_id)
        VALUES (folder_a, folder_b, now(), u);
        RAISE EXCEPTION 'FAILED: folder type linked to a folder type';
    EXCEPTION WHEN foreign_key_violation THEN RAISE NOTICE 'OK folder-to-folder link rejected';
    END;

    BEGIN
        INSERT INTO checklist_folder_type_report_types (folder_type_item_id, report_type_item_id, folder_kind,
                                                        created_at, created_by_user_id)
        VALUES (report_id, report_id, 'report_type', now(), u);
        RAISE EXCEPTION 'FAILED: folder_kind other than folder_type accepted';
    EXCEPTION WHEN check_violation THEN RAISE NOTICE 'OK folder_kind fixed';
    END;

    BEGIN
        UPDATE checklist_items SET checklist_type = 'folder_type' WHERE id = report_id;
        RAISE EXCEPTION 'FAILED: type of a linked item changed';
    EXCEPTION WHEN foreign_key_violation THEN RAISE NOTICE 'OK linked item keeps its type';
    END;

    BEGIN
        DELETE FROM checklist_items WHERE id = folder_a;
        RAISE EXCEPTION 'FAILED: linked folder type deleted';
    -- ON DELETE RESTRICT: PostgreSQL 16 reports foreign_key_violation (23503), newer
    -- versions restrict_violation (23001); both mean the delete was refused.
    EXCEPTION WHEN foreign_key_violation OR restrict_violation THEN RAISE NOTICE 'OK RESTRICT on linked item delete';
    END;

    UPDATE checklist_items SET archived_at = now(), archived_by_user_id = u WHERE id = report_id;
    IF (SELECT count(*) FROM checklist_folder_type_report_types WHERE report_type_item_id = report_id) <> 2 THEN
        RAISE EXCEPTION 'FAILED: links lost on archive';
    END IF;
    RAISE NOTICE 'OK links kept when the report type is archived';

    RAISE NOTICE 'ALL CHECKS PASSED';
END
$v$;

ROLLBACK;
