-- Reports module: reminder days in the checklist catalog are limited to 1-180.
-- Spec: Reports Module - Version 8, decision of 2026-12-10 (reminder days 1-180 in the
-- catalog and in reports, in the server and the database).
--
-- What this does (no row is changed):
--   checklist_items   CHECK ck_checklist_items_reminder_days_positive (> 0) is replaced
--                     by ck_checklist_items_reminder_days_range (NULL or 1-180).
--
-- It STOPS without changing anything when a catalog item already holds more than 180
-- reminder days: it lists those items, so they can be corrected first. To check in
-- advance (read only):
--   SELECT id, name, default_reminder_days FROM checklist_items WHERE default_reminder_days > 180;
--
-- Requires: add_report_checklist_catalog.sql. Independent of the folders and reports
-- migrations. Run BEFORE deploying the code that contains the new constraint.
-- The new constraint carries the marker 'owner:checklist_reminder_days_limit'.
--
-- Run (single transaction, stops on first error):
--   psql "$DATABASE_URL" -v ON_ERROR_STOP=1 -f backend/migrations/checklist_reminder_days_limit.sql

BEGIN;

-- 0. Preconditions ---------------------------------------------------------------
DO $pre$
DECLARE
    bad text;
BEGIN
    IF to_regclass('public.checklist_items') IS NULL
       OR coalesce(obj_description(to_regclass('public.checklist_items'), 'pg_class'), '')
          <> 'owner:add_report_checklist_catalog' THEN
        RAISE EXCEPTION 'checklist_items is missing or was not created by add_report_checklist_catalog.sql; run that first. Nothing was changed.';
    END IF;
    SELECT string_agg(format('%s (id %s): %s', name, id, default_reminder_days), '; ' ORDER BY id)
      INTO bad
      FROM checklist_items
     WHERE default_reminder_days > 180;
    IF bad IS NOT NULL THEN
        RAISE EXCEPTION 'Catalog items with more than 180 reminder days: %. Correct them first. Nothing was changed.', bad;
    END IF;
END
$pre$;

-- 1. Replace the constraint ------------------------------------------------------
ALTER TABLE checklist_items DROP CONSTRAINT IF EXISTS ck_checklist_items_reminder_days_positive;
DO $ck$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_constraint
                    WHERE conrelid = 'public.checklist_items'::regclass
                      AND conname = 'ck_checklist_items_reminder_days_range') THEN
        ALTER TABLE checklist_items ADD CONSTRAINT ck_checklist_items_reminder_days_range
            CHECK (default_reminder_days IS NULL OR default_reminder_days BETWEEN 1 AND 180);
    END IF;
END
$ck$;

-- 2. Ownership marker ------------------------------------------------------------
COMMENT ON CONSTRAINT ck_checklist_items_reminder_days_range ON checklist_items
    IS 'owner:checklist_reminder_days_limit';

COMMIT;
