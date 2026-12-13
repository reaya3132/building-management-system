-- Rollback of checklist_reminder_days_limit.sql: restores the previous constraint
-- (reminder days > 0, no upper limit). No row is changed.
--
-- It STOPS without changing anything when ck_checklist_items_reminder_days_range exists
-- without the migration marker.
--
-- Deploy order: roll the CODE back first, then run:
--   psql "$DATABASE_URL" -v ON_ERROR_STOP=1 -f backend/migrations/rollback_checklist_reminder_days_limit.sql

BEGIN;

DO $chk$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_constraint
                WHERE conrelid = to_regclass('public.checklist_items')
                  AND conname = 'ck_checklist_items_reminder_days_range')
       AND coalesce((SELECT obj_description(oid, 'pg_constraint') FROM pg_constraint
                      WHERE conrelid = 'public.checklist_items'::regclass
                        AND conname = 'ck_checklist_items_reminder_days_range'), '')
           <> 'owner:checklist_reminder_days_limit' THEN
        RAISE EXCEPTION 'ck_checklist_items_reminder_days_range has no migration marker; not changing anything.';
    END IF;
END
$chk$;

ALTER TABLE checklist_items DROP CONSTRAINT IF EXISTS ck_checklist_items_reminder_days_range;
DO $ck$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_constraint
                    WHERE conrelid = 'public.checklist_items'::regclass
                      AND conname = 'ck_checklist_items_reminder_days_positive') THEN
        ALTER TABLE checklist_items ADD CONSTRAINT ck_checklist_items_reminder_days_positive
            CHECK (default_reminder_days IS NULL OR default_reminder_days > 0);
    END IF;
END
$ck$;

COMMIT;
