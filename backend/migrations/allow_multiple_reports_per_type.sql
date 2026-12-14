-- Reports module: several reports of the same type for one building (e.g. one per elevator).
-- Spec: Reports Module - Version 8, decision of 2026-12-14 (no limit on the number of
-- reports of a type; reports of one type in a building are told apart by their name).
--
-- What this does (no row is changed):
--   periodic_reports   drops the unique indexes ux_periodic_reports_type_no_building and
--                      ux_periodic_reports_type_building, and adds the plain index
--                      ix_periodic_reports_folder_type_building in their place.
--
-- Requires: add_periodic_reports.sql. Run BEFORE deploying the code of this stage (the
-- startup check asks for the new index; the previous code works with or without this).
-- Running it again is harmless. Do NOT run add_periodic_reports.sql again afterwards: it
-- would put the unique indexes back (its verify file also still expects them).
-- The new index carries the marker 'owner:allow_multiple_reports_per_type'.
--
-- Run (single transaction, stops on first error):
--   psql "$DATABASE_URL" -v ON_ERROR_STOP=1 -f backend/migrations/allow_multiple_reports_per_type.sql

BEGIN;

-- 0. Preconditions ---------------------------------------------------------------
DO $pre$
BEGIN
    IF to_regclass('public.periodic_reports') IS NULL
       OR coalesce(obj_description(to_regclass('public.periodic_reports'), 'pg_class'), '')
          <> 'owner:add_periodic_reports' THEN
        RAISE EXCEPTION 'periodic_reports is missing or was not created by add_periodic_reports.sql; run that first. Nothing was changed.';
    END IF;
    IF to_regclass('public.ix_periodic_reports_folder_type_building') IS NOT NULL
       AND coalesce(obj_description(to_regclass('public.ix_periodic_reports_folder_type_building'), 'pg_class'), '')
           <> 'owner:allow_multiple_reports_per_type' THEN
        RAISE EXCEPTION 'ix_periodic_reports_folder_type_building exists but was not created by this migration. Nothing was changed.';
    END IF;
END
$pre$;

-- 1. Replace the indexes ---------------------------------------------------------
DROP INDEX IF EXISTS public.ux_periodic_reports_type_no_building;
DROP INDEX IF EXISTS public.ux_periodic_reports_type_building;
CREATE INDEX IF NOT EXISTS ix_periodic_reports_folder_type_building
    ON public.periodic_reports (folder_id, report_type_item_id, address_building_id);

-- 2. Ownership marker ------------------------------------------------------------
COMMENT ON INDEX public.ix_periodic_reports_folder_type_building
    IS 'owner:allow_multiple_reports_per_type';

COMMIT;
