-- Verification of add_report_checklist_catalog.sql. Changes nothing: every test
-- insert runs inside a transaction that is rolled back at the end.
--   psql "$DATABASE_URL" -v ON_ERROR_STOP=1 -f backend/migrations/verify_add_report_checklist_catalog.sql
-- Expected: one NOTICE line "OK ..." per check and a final "ALL CHECKS PASSED".

BEGIN;

DO $v$
DECLARE
    u int := (SELECT min(id) FROM users);
    folder_id int;
    report_id int;
BEGIN
    IF u IS NULL THEN
        RAISE EXCEPTION 'No user in users; cannot run the insert checks.';
    END IF;

    -- Structure -----------------------------------------------------------
    IF obj_description('public.checklist_items'::regclass, 'pg_class') <> 'owner:add_report_checklist_catalog'
       OR obj_description('public.checklist_item_default_assignees'::regclass, 'pg_class') <> 'owner:add_report_checklist_catalog' THEN
        RAISE EXCEPTION 'Missing ownership marker';
    END IF;
    RAISE NOTICE 'OK markers';

    IF EXISTS (SELECT 1 FROM information_schema.columns
                WHERE table_name = 'checklist_items' AND column_name = 'process_key') THEN
        RAISE EXCEPTION 'process_key must not exist (decision 20)';
    END IF;
    RAISE NOTICE 'OK no process_key';

    -- Valid rows ------------------------------------------------------------
    INSERT INTO checklist_items (checklist_type, name, created_at, created_by_user_id)
    VALUES ('folder_type', '__verify folder', now() AT TIME ZONE 'utc', u)
    RETURNING id INTO folder_id;

    INSERT INTO checklist_items (checklist_type, name, default_primary_assignee_id,
                                 default_reminder_days, created_at, created_by_user_id)
    VALUES ('report_type', '__verify report', u, 30, now() AT TIME ZONE 'utc', u)
    RETURNING id INTO report_id;

    INSERT INTO checklist_item_default_assignees (item_id, user_id, created_at, created_by_user_id)
    VALUES (report_id, u, now() AT TIME ZONE 'utc', u);
    RAISE NOTICE 'OK valid folder type, report type with defaults, default assignee';

    -- Rejected rows (each must raise check_violation / unique_violation) ----
    BEGIN
        UPDATE checklist_items SET default_reminder_days = 10 WHERE id = folder_id;
        RAISE EXCEPTION 'FAILED: folder type accepted default_reminder_days';
    EXCEPTION WHEN check_violation THEN RAISE NOTICE 'OK folder type rejects reminder days';
    END;

    BEGIN
        UPDATE checklist_items SET default_primary_assignee_id = u WHERE id = folder_id;
        RAISE EXCEPTION 'FAILED: folder type accepted a default assignee';
    EXCEPTION WHEN check_violation THEN RAISE NOTICE 'OK folder type rejects primary assignee';
    END;

    BEGIN
        UPDATE checklist_items SET default_reminder_days = 0 WHERE id = report_id;
        RAISE EXCEPTION 'FAILED: reminder days 0 accepted';
    EXCEPTION WHEN check_violation THEN RAISE NOTICE 'OK reminder days 0 rejected';
    END;

    -- The type list lives in code: an unknown type is refused by the service, not here.
    BEGIN
        INSERT INTO checklist_items (checklist_type, name, created_at, created_by_user_id)
        VALUES ('  ', 'x', now(), u);
        RAISE EXCEPTION 'FAILED: blank checklist_type accepted';
    EXCEPTION WHEN check_violation THEN RAISE NOTICE 'OK blank type rejected';
    END;

    BEGIN
        INSERT INTO checklist_items (checklist_type, name, default_reminder_days, created_at, created_by_user_id)
        VALUES ('future_type', 'x', 5, now(), u);
        RAISE EXCEPTION 'FAILED: defaults accepted on a type other than report_type';
    EXCEPTION WHEN check_violation THEN RAISE NOTICE 'OK defaults only on report_type';
    END;

    BEGIN
        INSERT INTO checklist_items (checklist_type, name, created_at, created_by_user_id)
        VALUES ('folder_type', '   ', now(), u);
        RAISE EXCEPTION 'FAILED: blank name accepted';
    EXCEPTION WHEN check_violation THEN RAISE NOTICE 'OK blank name rejected';
    END;

    BEGIN
        UPDATE checklist_items SET archived_at = now() WHERE id = folder_id;
        RAISE EXCEPTION 'FAILED: archived_at without archived_by accepted';
    EXCEPTION WHEN check_violation THEN RAISE NOTICE 'OK archive pair enforced';
    END;

    BEGIN
        INSERT INTO checklist_items (checklist_type, name, created_at, created_by_user_id)
        VALUES ('folder_type', '  __VERIFY   folder ', now(), u);
        RAISE EXCEPTION 'FAILED: duplicate normalized name accepted';
    EXCEPTION WHEN unique_violation THEN RAISE NOTICE 'OK duplicate name per type rejected';
    END;

    BEGIN
        DELETE FROM checklist_items WHERE id = report_id;
        RAISE EXCEPTION 'FAILED: item with default assignees deleted';
    -- ON DELETE RESTRICT: PostgreSQL 16 reports foreign_key_violation (23503), newer
    -- versions restrict_violation (23001); both mean the delete was refused.
    EXCEPTION WHEN foreign_key_violation OR restrict_violation THEN RAISE NOTICE 'OK RESTRICT on item delete';
    END;

    RAISE NOTICE 'ALL CHECKS PASSED';
END
$v$;

ROLLBACK;
