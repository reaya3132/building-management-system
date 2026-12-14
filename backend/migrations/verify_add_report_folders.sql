-- Verification of add_report_folders.sql. Changes nothing: every test insert runs
-- inside a transaction that is rolled back at the end.
--   psql "$DATABASE_URL" -v ON_ERROR_STOP=1 -f backend/migrations/verify_add_report_folders.sql
-- Expected: one NOTICE line "OK ..." per check and a final "ALL CHECKS PASSED".
-- It needs one user and one project. The building checks use an existing building
-- (and its project); without any building they are reported as SKIPPED.

BEGIN;

DO $v$
DECLARE
    u int := (SELECT min(id) FROM users);
    p int;
    b int;
    folder_type int;
    report_type int;
    f int;
    t text;
BEGIN
    IF u IS NULL THEN
        RAISE EXCEPTION 'No user in users; cannot run the insert checks.';
    END IF;
    SELECT project_id, id INTO p, b FROM buildings ORDER BY id LIMIT 1;
    IF p IS NULL THEN
        p := (SELECT min(id) FROM projects);
    END IF;
    IF p IS NULL THEN
        RAISE EXCEPTION 'No project in projects; cannot run the insert checks.';
    END IF;

    -- Structure -----------------------------------------------------------
    FOREACH t IN ARRAY ARRAY['report_folders', 'report_folder_addresses'] LOOP
        IF coalesce(obj_description(to_regclass('public.' || t), 'pg_class'), '') <> 'owner:add_report_folders' THEN
            RAISE EXCEPTION 'Missing table % or its ownership marker', t;
        END IF;
    END LOOP;
    RAISE NOTICE 'OK markers';

    IF to_regclass('public.ix_report_folders_project') IS NULL
       OR to_regclass('public.ix_report_folder_addresses_building') IS NULL THEN
        RAISE EXCEPTION 'Missing index ix_report_folders_project or ix_report_folder_addresses_building';
    END IF;
    RAISE NOTICE 'OK indexes';

    IF EXISTS (SELECT 1 FROM information_schema.columns
                WHERE table_schema = 'public'
                  AND table_name IN ('report_folders', 'report_folder_addresses')
                  AND column_name = 'sort_order') THEN
        RAISE EXCEPTION 'sort_order must not exist on folders or folder buildings';
    END IF;
    RAISE NOTICE 'OK no sort_order';

    IF EXISTS (SELECT 1 FROM pg_constraint
                WHERE contype = 'f'
                  AND conrelid IN ('public.report_folders'::regclass, 'public.report_folder_addresses'::regclass)
                  AND confdeltype <> 'r') THEN
        RAISE EXCEPTION 'Every foreign key must be ON DELETE RESTRICT';
    END IF;
    RAISE NOTICE 'OK all foreign keys RESTRICT';

    -- Valid rows ------------------------------------------------------------
    INSERT INTO checklist_items (checklist_type, name, created_at, created_by_user_id)
    VALUES ('folder_type', '__verify folders folder type', now() AT TIME ZONE 'utc', u) RETURNING id INTO folder_type;
    INSERT INTO checklist_items (checklist_type, name, created_at, created_by_user_id)
    VALUES ('report_type', '__verify folders report type', now() AT TIME ZONE 'utc', u) RETURNING id INTO report_type;

    INSERT INTO report_folders (project_id, folder_type_item_id, name, created_at, created_by_user_id)
    VALUES (p, folder_type, '__verify folder', now() AT TIME ZONE 'utc', u) RETURNING id INTO f;
    IF (SELECT type_kind FROM report_folders WHERE id = f) <> 'folder_type' THEN
        RAISE EXCEPTION 'FAILED: type_kind default';
    END IF;
    RAISE NOTICE 'OK folder created (type_kind defaults to folder_type)';

    UPDATE report_folders SET archived_at = now(), archived_by_user_id = u WHERE id = f;
    UPDATE report_folders SET archived_at = NULL, archived_by_user_id = NULL WHERE id = f;
    RAISE NOTICE 'OK archive and restore';

    -- Rejected rows ---------------------------------------------------------
    BEGIN
        INSERT INTO report_folders (project_id, folder_type_item_id, name, created_at, created_by_user_id)
        VALUES (p, folder_type, '   ', now(), u);
        RAISE EXCEPTION 'FAILED: blank name accepted';
    EXCEPTION WHEN check_violation THEN RAISE NOTICE 'OK blank name rejected';
    END;

    BEGIN
        UPDATE report_folders SET archived_at = now() WHERE id = f;
        RAISE EXCEPTION 'FAILED: half archive pair accepted';
    EXCEPTION WHEN check_violation THEN RAISE NOTICE 'OK archive pair together';
    END;

    BEGIN
        INSERT INTO report_folders (project_id, folder_type_item_id, name, created_at, created_by_user_id)
        VALUES (p, report_type, '__verify wrong type', now(), u);
        RAISE EXCEPTION 'FAILED: folder with a report type accepted';
    EXCEPTION WHEN foreign_key_violation THEN RAISE NOTICE 'OK folder type must be a folder type';
    END;

    BEGIN
        INSERT INTO report_folders (project_id, folder_type_item_id, type_kind, name, created_at, created_by_user_id)
        VALUES (p, report_type, 'report_type', '__verify wrong kind', now(), u);
        RAISE EXCEPTION 'FAILED: type_kind other than folder_type accepted';
    EXCEPTION WHEN check_violation THEN RAISE NOTICE 'OK type_kind fixed';
    END;

    BEGIN
        INSERT INTO report_folders (project_id, folder_type_item_id, name, created_at, created_by_user_id)
        VALUES (-1, folder_type, '__verify no project', now(), u);
        RAISE EXCEPTION 'FAILED: unknown project accepted';
    EXCEPTION WHEN foreign_key_violation THEN RAISE NOTICE 'OK unknown project rejected';
    END;

    BEGIN
        UPDATE checklist_items SET checklist_type = 'report_type' WHERE id = folder_type;
        RAISE EXCEPTION 'FAILED: type of a used folder type changed';
    EXCEPTION WHEN foreign_key_violation THEN RAISE NOTICE 'OK used folder type keeps its type';
    END;

    BEGIN
        DELETE FROM checklist_items WHERE id = folder_type;
        RAISE EXCEPTION 'FAILED: used folder type deleted';
    -- ON DELETE RESTRICT: PostgreSQL 16 reports foreign_key_violation (23503), newer
    -- versions restrict_violation (23001); both mean the delete was refused.
    EXCEPTION WHEN foreign_key_violation OR restrict_violation THEN RAISE NOTICE 'OK RESTRICT on used folder type delete';
    END;

    BEGIN
        INSERT INTO report_folder_addresses (folder_id, building_id, created_at, created_by_user_id)
        VALUES (f, -1, now(), u);
        RAISE EXCEPTION 'FAILED: unknown building accepted';
    EXCEPTION WHEN foreign_key_violation THEN RAISE NOTICE 'OK unknown building rejected';
    END;

    -- Building links (need an existing building) ------------------------------
    IF b IS NULL THEN
        RAISE NOTICE 'SKIPPED building link checks: no building in buildings';
    ELSE
        INSERT INTO report_folder_addresses (folder_id, building_id, created_at, created_by_user_id)
        VALUES (f, b, now() AT TIME ZONE 'utc', u);
        RAISE NOTICE 'OK building linked';

        BEGIN
            INSERT INTO report_folder_addresses (folder_id, building_id, created_at, created_by_user_id)
            VALUES (f, b, now(), u);
            RAISE EXCEPTION 'FAILED: duplicate building link accepted';
        EXCEPTION WHEN unique_violation THEN RAISE NOTICE 'OK duplicate building link rejected';
        END;

        BEGIN
            DELETE FROM report_folders WHERE id = f;
            RAISE EXCEPTION 'FAILED: folder with buildings deleted';
        EXCEPTION WHEN foreign_key_violation OR restrict_violation THEN RAISE NOTICE 'OK RESTRICT on folder delete';
        END;

        DELETE FROM report_folder_addresses WHERE folder_id = f AND building_id = b;
        IF NOT EXISTS (SELECT 1 FROM report_folders WHERE id = f)
           OR NOT EXISTS (SELECT 1 FROM buildings WHERE id = b) THEN
            RAISE EXCEPTION 'FAILED: removing a link touched the folder or the building';
        END IF;
        RAISE NOTICE 'OK removing a building link deletes only the link';
    END IF;

    RAISE NOTICE 'ALL CHECKS PASSED';
END
$v$;

ROLLBACK;
