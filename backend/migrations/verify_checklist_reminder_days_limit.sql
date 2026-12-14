-- Verification of checklist_reminder_days_limit.sql. Changes nothing: every test row
-- runs inside a transaction that is rolled back at the end.
--   psql "$DATABASE_URL" -v ON_ERROR_STOP=1 -f backend/migrations/verify_checklist_reminder_days_limit.sql
-- Expected: one NOTICE line "OK ..." per check and a final "ALL CHECKS PASSED".

BEGIN;

DO $v$
DECLARE
    u int := (SELECT min(id) FROM users);
BEGIN
    IF u IS NULL THEN
        RAISE EXCEPTION 'No user in users; cannot run the insert checks.';
    END IF;

    IF coalesce((SELECT obj_description(oid, 'pg_constraint') FROM pg_constraint
                  WHERE conrelid = 'public.checklist_items'::regclass
                    AND conname = 'ck_checklist_items_reminder_days_range'), '')
       <> 'owner:checklist_reminder_days_limit' THEN
        RAISE EXCEPTION 'Missing ck_checklist_items_reminder_days_range or its marker';
    END IF;
    IF EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid = 'public.checklist_items'::regclass
                  AND conname = 'ck_checklist_items_reminder_days_positive') THEN
        RAISE EXCEPTION 'The old constraint ck_checklist_items_reminder_days_positive is still there';
    END IF;
    RAISE NOTICE 'OK constraint replaced and marked';

    IF EXISTS (SELECT 1 FROM checklist_items WHERE default_reminder_days NOT BETWEEN 1 AND 180) THEN
        RAISE EXCEPTION 'FAILED: an existing row is out of range';
    END IF;
    RAISE NOTICE 'OK existing rows within 1-180';

    INSERT INTO checklist_items (checklist_type, name, default_reminder_days, created_at, created_by_user_id)
    VALUES ('report_type', '__verify reminder 1', 1, now() AT TIME ZONE 'utc', u),
           ('report_type', '__verify reminder 180', 180, now() AT TIME ZONE 'utc', u),
           ('report_type', '__verify reminder null', NULL, now() AT TIME ZONE 'utc', u);
    RAISE NOTICE 'OK 1, 180 and NULL accepted';

    BEGIN
        INSERT INTO checklist_items (checklist_type, name, default_reminder_days, created_at, created_by_user_id)
        VALUES ('report_type', '__verify reminder 181', 181, now(), u);
        RAISE EXCEPTION 'FAILED: 181 accepted';
    EXCEPTION WHEN check_violation THEN RAISE NOTICE 'OK 181 rejected';
    END;

    BEGIN
        INSERT INTO checklist_items (checklist_type, name, default_reminder_days, created_at, created_by_user_id)
        VALUES ('report_type', '__verify reminder 0', 0, now(), u);
        RAISE EXCEPTION 'FAILED: 0 accepted';
    EXCEPTION WHEN check_violation THEN RAISE NOTICE 'OK 0 rejected';
    END;

    RAISE NOTICE 'ALL CHECKS PASSED';
END
$v$;

ROLLBACK;
