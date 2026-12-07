-- Undo of buildings_add_show_in_reception_desk.sql (stage 2).
--
-- Removes ONLY the column buildings.show_in_reception_desk and the unique index
-- ux_buildings_project_name_norm (an index holds no data). It never drops the bookkeeping tables
-- (bld_desk_run and bld_desk_snapshot stay, as a record) and never touches any other table, so
-- data created after the migration (apartments, tenants, keys, tasks …) is kept.
--
-- It refuses — and changes NOTHING — unless the previous state can be restored with certainty:
--   * it needs the run_id printed by the migration; the id must exist, belong to this
--     migration and be the LATEST run;
--   * no building was added or deleted since the snapshot;
--   * no building's show_in_reception_desk value changed since the snapshot (the value would be lost).
-- It also works for a run that happened while `buildings` was empty.
--
-- Every check runs first, before any change, in one transaction; locks are taken before the
-- checks in the same order as the migration (buildings, run table, snapshot table).
--
-- Run it with the NEW server stopped, then start the stage-1 server version.
--
-- Usage (psql):
--   1. Replace the commented INSERT in section 0 with your run_id, or use a copy of this file.
--   2. psql "$DATABASE_URL" -v ON_ERROR_STOP=1 -f backend/migrations/rollback_buildings_add_show_in_reception_desk.sql
-- Usage (pgAdmin): put the run_id in section 0 and run the whole file (F5).
--   If a statement fails, the transaction stays open: run  ROLLBACK;  Nothing is changed.

BEGIN;

SET LOCAL lock_timeout = '5s';

-- ---------------------------------------------------------------------------
-- 0. The run_id printed by the migration.   *** EDIT BEFORE RUNNING ***
-- ---------------------------------------------------------------------------
CREATE TEMP TABLE rollback_params (run_id uuid NOT NULL) ON COMMIT DROP;

-- INSERT INTO rollback_params (run_id) VALUES ('<run_id>');

-- ---------------------------------------------------------------------------
-- 1. Locks (order: buildings, run table, snapshot table) — before any check.
-- ---------------------------------------------------------------------------
LOCK TABLE public.buildings IN ACCESS EXCLUSIVE MODE;

DO $$
BEGIN
    IF to_regclass('public.bld_desk_run') IS NULL OR to_regclass('public.bld_desk_snapshot') IS NULL THEN
        RAISE EXCEPTION 'rollback aborted: bookkeeping tables bld_desk_run / bld_desk_snapshot not found. Nothing was changed.';
    END IF;
    LOCK TABLE public.bld_desk_run IN ACCESS EXCLUSIVE MODE;
    LOCK TABLE public.bld_desk_snapshot IN ACCESS EXCLUSIVE MODE;
END $$;

-- ---------------------------------------------------------------------------
-- 2. All safety checks — nothing is changed before every one of them passed.
-- ---------------------------------------------------------------------------
DO $$
DECLARE
    v_params  integer;
    v_run     uuid;
    v_latest  uuid;
    v_problem text;
BEGIN
    SELECT count(*) INTO v_params FROM rollback_params;
    IF v_params <> 1 THEN
        RAISE EXCEPTION 'rollback aborted: section 0 must hold exactly one run_id (found %). Nothing was changed.', v_params;
    END IF;
    SELECT run_id INTO v_run FROM rollback_params;

    IF NOT EXISTS (SELECT 1 FROM information_schema.columns
                    WHERE table_schema = 'public' AND table_name = 'buildings'
                      AND column_name = 'show_in_reception_desk') THEN
        RAISE EXCEPTION 'rollback aborted: buildings.show_in_reception_desk does not exist (already rolled back?). Nothing was changed.';
    END IF;

    IF NOT EXISTS (SELECT 1 FROM public.bld_desk_run
                    WHERE run_id = v_run AND migration_name = 'buildings_add_show_in_reception_desk') THEN
        RAISE EXCEPTION 'rollback aborted: run_id % is not a run of buildings_add_show_in_reception_desk. Nothing was changed.', v_run;
    END IF;

    SELECT run_id INTO v_latest
      FROM public.bld_desk_run
     WHERE migration_name = 'buildings_add_show_in_reception_desk'
     ORDER BY created_at DESC, run_id DESC
     LIMIT 1;
    IF v_latest IS DISTINCT FROM v_run THEN
        RAISE EXCEPTION 'rollback aborted: run_id % is not the latest run (latest: %). Nothing was changed.', v_run, v_latest;
    END IF;

    SELECT string_agg(b.id::text, ', ' ORDER BY b.id) INTO v_problem
      FROM public.buildings b
     WHERE NOT EXISTS (SELECT 1 FROM public.bld_desk_snapshot s WHERE s.run_id = v_run AND s.building_id = b.id);
    IF v_problem IS NOT NULL THEN
        RAISE EXCEPTION 'rollback aborted: buildings added since the snapshot: %. Nothing was changed.', v_problem;
    END IF;

    SELECT string_agg(s.building_id::text, ', ' ORDER BY s.building_id) INTO v_problem
      FROM public.bld_desk_snapshot s
     WHERE s.run_id = v_run
       AND NOT EXISTS (SELECT 1 FROM public.buildings b WHERE b.id = s.building_id);
    IF v_problem IS NOT NULL THEN
        RAISE EXCEPTION 'rollback aborted: buildings deleted since the snapshot: %. Nothing was changed.', v_problem;
    END IF;

    SELECT string_agg(format('building %s: now %s, was %s', b.id, b.show_in_reception_desk, s.show_in_reception_desk),
                      '; ' ORDER BY b.id) INTO v_problem
      FROM public.buildings b
      JOIN public.bld_desk_snapshot s ON s.run_id = v_run AND s.building_id = b.id
     WHERE b.show_in_reception_desk IS DISTINCT FROM s.show_in_reception_desk;
    IF v_problem IS NOT NULL THEN
        RAISE EXCEPTION 'rollback aborted: show_in_reception_desk changed since the snapshot (the value would be lost): %. Nothing was changed.', v_problem;
    END IF;
END $$;

-- ---------------------------------------------------------------------------
-- 3. The changes: remove the unique-name index and the column. Nothing else.
--    The bookkeeping tables are kept. Dropping an index loses no data.
-- ---------------------------------------------------------------------------
DROP INDEX IF EXISTS public.ux_buildings_project_name_norm;

ALTER TABLE public.buildings DROP COLUMN show_in_reception_desk;

-- ---------------------------------------------------------------------------
-- 4. Final check.
-- ---------------------------------------------------------------------------
DO $$
DECLARE
    v_run uuid;
BEGIN
    SELECT run_id INTO v_run FROM rollback_params;
    IF EXISTS (SELECT 1 FROM information_schema.columns
                WHERE table_schema = 'public' AND table_name = 'buildings'
                  AND column_name = 'show_in_reception_desk') THEN
        RAISE EXCEPTION 'rollback aborted: the column is still there. Rolled back.';
    END IF;
    IF to_regclass('public.ux_buildings_project_name_norm') IS NOT NULL THEN
        RAISE EXCEPTION 'rollback aborted: the unique-name index is still there. Rolled back.';
    END IF;
    IF (SELECT count(*) FROM public.buildings)
       <> (SELECT count(*) FROM public.bld_desk_snapshot WHERE run_id = v_run) THEN
        RAISE EXCEPTION 'rollback aborted: building count differs from the snapshot. Rolled back.';
    END IF;
END $$;

SELECT b.id AS building_id, b.name, b.project_id
  FROM public.buildings b
 ORDER BY b.id;

COMMIT;
