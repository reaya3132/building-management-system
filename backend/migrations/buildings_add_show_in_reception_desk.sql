-- Stage 2: add buildings.show_in_reception_desk (whether a building is shown at the reception desk).
--
-- What it does (one transaction — it either fully succeeds or changes nothing):
--   * adds buildings.show_in_reception_desk BOOLEAN NOT NULL;
--   * every EXISTING building gets TRUE (nothing disappears from the desk);
--   * then sets the column DEFAULT to FALSE, so every NEW building is hidden by default;
--   * adds the unique index ux_buildings_project_name_norm: a building name is unique inside its
--     project after normalization (trim, collapse whitespace, lower-case); stops first, listing
--     them, if existing buildings already collide;
--   * records the run in bld_desk_run (a fresh run_id) and every building's value in
--     bld_desk_snapshot. It also works when `buildings` is empty: the run is still recorded.
--
-- What it never does:
--   * change any id, or touch any table other than `buildings`
--     (plus creating / filling the two bookkeeping tables above);
--   * grant any permission: showing a building at the desk is NOT a permission.
--
-- Locking: the first statements lock `buildings`, then bld_desk_run, then bld_desk_snapshot
-- (each only if it already exists), all ACCESS EXCLUSIVE. The rollback locks in the SAME order, so
-- the two scripts can never deadlock each other. The locks are held until COMMIT, so nothing can
-- change between the precondition checks and the change itself.
--
-- Rollback:  backend/migrations/rollback_buildings_add_show_in_reception_desk.sql
-- Read-only checks (psql or pgAdmin): verify_buildings_add_show_in_reception_desk_pgadmin.sql
--
-- Requires PostgreSQL 13 or newer (gen_random_uuid is built in from 13; no extension is needed).
-- The script checks this itself and stops before changing anything.
--
-- BEFORE RUNNING
--   1. Stage 1 (buildings_link_to_projects.sql) must already be applied.
--   2. Take a full backup (pg_dump).
--   3. Stop the application server. Start the NEW server only after this script committed.
--
-- Usage (psql):    psql "$DATABASE_URL" -v ON_ERROR_STOP=1 -f backend/migrations/buildings_add_show_in_reception_desk.sql
-- Usage (pgAdmin): open this file in the Query Tool and run it as a whole (F5).
--   If a statement fails, the transaction stays open: run  ROLLBACK;  before anything else.
--   Nothing is changed in that case.
--
-- Note the printed run_id (last result set) — the rollback requires it.

BEGIN;

SET LOCAL lock_timeout = '5s';

-- ---------------------------------------------------------------------------
-- 0. Locks (order: buildings, run table, snapshot table) — before any check.
-- ---------------------------------------------------------------------------
LOCK TABLE public.buildings IN ACCESS EXCLUSIVE MODE;

DO $$
BEGIN
    IF to_regclass('public.bld_desk_run') IS NOT NULL THEN
        LOCK TABLE public.bld_desk_run IN ACCESS EXCLUSIVE MODE;
    END IF;
    IF to_regclass('public.bld_desk_snapshot') IS NOT NULL THEN
        LOCK TABLE public.bld_desk_snapshot IN ACCESS EXCLUSIVE MODE;
    END IF;
END $$;

-- ---------------------------------------------------------------------------
-- 1. Preconditions — stop without changing anything if one fails.
-- ---------------------------------------------------------------------------
DO $$
DECLARE
    v_fk_targets text;
    v_nullable   text;
    v_dups       text;
BEGIN
    IF current_setting('server_version_num')::integer < 130000 THEN
        RAISE EXCEPTION 'aborted: PostgreSQL 13 or newer is required (gen_random_uuid). Found %. Nothing was changed.',
            current_setting('server_version');
    END IF;

    SELECT string_agg(DISTINCT c.confrelid::regclass::text, ', ')
      INTO v_fk_targets
      FROM pg_constraint c
      JOIN pg_attribute a ON a.attrelid = c.conrelid AND a.attnum = c.conkey[1]
     WHERE c.contype = 'f'
       AND c.conrelid = 'public.buildings'::regclass
       AND a.attname = 'project_id';
    IF v_fk_targets IS DISTINCT FROM 'projects' THEN
        RAISE EXCEPTION 'aborted: stage 1 is not applied (buildings.project_id must reference projects, found: %). Nothing was changed.',
            coalesce(v_fk_targets, 'no foreign key');
    END IF;

    SELECT is_nullable INTO v_nullable
      FROM information_schema.columns
     WHERE table_schema = 'public' AND table_name = 'buildings' AND column_name = 'project_id';
    IF v_nullable IS DISTINCT FROM 'NO' THEN
        RAISE EXCEPTION 'aborted: stage 1 is not applied (buildings.project_id must be NOT NULL). Nothing was changed.';
    END IF;

    IF EXISTS (SELECT 1 FROM information_schema.columns
                WHERE table_schema = 'public' AND table_name = 'buildings'
                  AND column_name = 'show_in_reception_desk') THEN
        RAISE EXCEPTION 'aborted: buildings.show_in_reception_desk already exists (already migrated?). Nothing was changed.';
    END IF;

    IF to_regclass('public.ux_buildings_project_name_norm') IS NOT NULL THEN
        RAISE EXCEPTION 'aborted: index ux_buildings_project_name_norm already exists. Nothing was changed.';
    END IF;

    -- Existing duplicates (same project, same normalized name) would make the unique index fail:
    -- report every one of them, so they can be fixed before running again.
    SELECT string_agg(format('project %s: "%s" (buildings %s)', d.project_id, d.norm_name, d.ids),
                      '; ' ORDER BY d.project_id, d.norm_name)
      INTO v_dups
      FROM (SELECT project_id,
                   lower(btrim(regexp_replace(name, '\s+', ' ', 'g'))) AS norm_name,
                   string_agg(id::text, ', ' ORDER BY id) AS ids
              FROM public.buildings
             GROUP BY 1, 2
            HAVING count(*) > 1) d;
    IF v_dups IS NOT NULL THEN
        RAISE EXCEPTION 'aborted: duplicate building names in the same project (after normalization): %. Nothing was changed.', v_dups;
    END IF;
END $$;

-- A fresh id for this run; the rollback must be given exactly this id.
CREATE TEMP TABLE migration_run ON COMMIT DROP AS
SELECT gen_random_uuid() AS run_id;

-- ---------------------------------------------------------------------------
-- 2. Bookkeeping tables (kept for good: the rollback never drops them).
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.bld_desk_run (
    run_id         uuid        PRIMARY KEY,
    migration_name text        NOT NULL,
    created_at     timestamptz NOT NULL DEFAULT now(),
    created_by     text        NOT NULL DEFAULT current_user
);

CREATE TABLE IF NOT EXISTS public.bld_desk_snapshot (
    run_id                 uuid    NOT NULL REFERENCES public.bld_desk_run (run_id),
    building_id            integer NOT NULL,
    building_name          text    NOT NULL,
    show_in_reception_desk boolean NOT NULL,
    PRIMARY KEY (run_id, building_id)
);

COMMENT ON TABLE public.bld_desk_run IS
    'One row per run of backend/migrations/buildings_add_show_in_reception_desk.sql (stage 2). '
    'The rollback needs a run_id from here. DO NOT MODIFY.';
COMMENT ON TABLE public.bld_desk_snapshot IS
    'One row per building per run, with the value given at migration time. Read by the rollback. DO NOT MODIFY.';

REVOKE ALL ON public.bld_desk_run FROM PUBLIC;
REVOKE ALL ON public.bld_desk_snapshot FROM PUBLIC;

-- ---------------------------------------------------------------------------
-- 3. The change.
-- ---------------------------------------------------------------------------
-- Existing buildings get TRUE (they stay visible at the desk) ...
ALTER TABLE public.buildings
    ADD COLUMN show_in_reception_desk boolean NOT NULL DEFAULT TRUE;

-- ... and every building created from now on is hidden unless someone sets it.
ALTER TABLE public.buildings
    ALTER COLUMN show_in_reception_desk SET DEFAULT FALSE;

COMMENT ON COLUMN public.buildings.show_in_reception_desk IS
    'Whether the building is shown at the reception desk. Not a permission: a user still needs '
    'building_reception access to the building.';

-- A building name (an area inside the project) is unique per project after normalization:
-- whitespace runs collapsed to one space, trimmed, lower-cased. The same name in another
-- project is allowed. The server MUST normalize with exactly this expression.
CREATE UNIQUE INDEX ux_buildings_project_name_norm
    ON public.buildings (project_id, lower(btrim(regexp_replace(name, '\s+', ' ', 'g'))));

COMMENT ON INDEX public.ux_buildings_project_name_norm IS
    'Unique building name per project: lower(btrim(regexp_replace(name, ''\s+'', '' '', ''g''))). '
    'Must match the server-side normalization.';

INSERT INTO public.bld_desk_run (run_id, migration_name)
SELECT r.run_id, 'buildings_add_show_in_reception_desk' FROM migration_run r;

INSERT INTO public.bld_desk_snapshot (run_id, building_id, building_name, show_in_reception_desk)
SELECT r.run_id, b.id, b.name, b.show_in_reception_desk
  FROM public.buildings b CROSS JOIN migration_run r;

-- ---------------------------------------------------------------------------
-- 4. Post-checks — any failure rolls the whole transaction back.
-- ---------------------------------------------------------------------------
DO $$
DECLARE
    v_run     uuid;
    v_type    text;
    v_null    text;
    v_default text;
    v_problem text;
BEGIN
    SELECT run_id INTO v_run FROM migration_run;

    SELECT data_type, is_nullable, column_default INTO v_type, v_null, v_default
      FROM information_schema.columns
     WHERE table_schema = 'public' AND table_name = 'buildings'
       AND column_name = 'show_in_reception_desk';
    IF v_type IS DISTINCT FROM 'boolean' OR v_null IS DISTINCT FROM 'NO' OR v_default IS DISTINCT FROM 'false' THEN
        RAISE EXCEPTION 'aborted: column is not boolean NOT NULL DEFAULT false (type %, nullable %, default %). Rolled back.',
            v_type, v_null, v_default;
    END IF;

    IF NOT EXISTS (SELECT 1 FROM pg_index i
                    WHERE i.indexrelid = to_regclass('public.ux_buildings_project_name_norm')
                      AND i.indrelid = 'public.buildings'::regclass
                      AND i.indisunique AND i.indisvalid) THEN
        RAISE EXCEPTION 'aborted: unique index ux_buildings_project_name_norm is missing or invalid. Rolled back.';
    END IF;

    SELECT string_agg(b.id::text, ', ' ORDER BY b.id) INTO v_problem
      FROM public.buildings b WHERE b.show_in_reception_desk IS NOT TRUE;
    IF v_problem IS NOT NULL THEN
        RAISE EXCEPTION 'aborted: existing buildings not set to TRUE: %. Rolled back.', v_problem;
    END IF;

    IF (SELECT count(*) FROM public.buildings)
       <> (SELECT count(*) FROM public.bld_desk_snapshot WHERE run_id = v_run) THEN
        RAISE EXCEPTION 'aborted: building count differs from the snapshot. Rolled back.';
    END IF;

    SELECT string_agg(b.id::text, ', ' ORDER BY b.id) INTO v_problem
      FROM public.buildings b
      LEFT JOIN public.bld_desk_snapshot s ON s.run_id = v_run AND s.building_id = b.id
     WHERE s.building_id IS NULL
        OR s.building_name IS DISTINCT FROM b.name
        OR s.show_in_reception_desk IS DISTINCT FROM b.show_in_reception_desk;
    IF v_problem IS NOT NULL THEN
        RAISE EXCEPTION 'aborted: buildings differ from the snapshot: %. Rolled back.', v_problem;
    END IF;
END $$;

-- Result: KEEP the run_id — the rollback needs it.
SELECT r.run_id,
       (SELECT count(*) FROM public.buildings) AS buildings,
       (SELECT count(*) FROM public.buildings WHERE show_in_reception_desk) AS shown_at_desk
  FROM migration_run r;

COMMIT;
