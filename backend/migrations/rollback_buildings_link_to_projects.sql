-- Undo of buildings_link_to_projects.sql (stage 1).
--
-- Restores buildings.project_id -> building_projects(id) from the backup column
-- buildings.legacy_building_project_id, then drops the backup column.
--
-- It touches ONLY the `buildings` table (project_id, its foreign key and the backup
-- column). No other table is read for writing, so data added after the migration
-- (tenants, keys, deliveries, visits, documents, tasks, new apartments …) is kept.
--
-- It refuses — and changes nothing — whenever the previous state cannot be restored
-- with certainty. In that case there is no automatic fallback: inspect the reported
-- reason and decide on a controlled manual fix (or fix forward).
--
-- Run it with the NEW server stopped, then start the OLD server version.
--
--   psql "$DATABASE_URL" -v ON_ERROR_STOP=1 -f backend/migrations/rollback_buildings_link_to_projects.sql

BEGIN;

SET LOCAL lock_timeout = '5s';

-- ---------------------------------------------------------------------------
-- 1. Safety checks.
-- ---------------------------------------------------------------------------
DO $$
DECLARE
    v_fk_targets text;
    v_problem    text;
BEGIN
    IF to_regclass('public.bld_link_snapshot_20261203') IS NULL THEN
        RAISE EXCEPTION 'rollback aborted: snapshot table bld_link_snapshot_20261203 not found. Nothing was changed.';
    END IF;

    SELECT string_agg(DISTINCT c.confrelid::regclass::text, ', ')
      INTO v_fk_targets
      FROM pg_constraint c
      JOIN pg_attribute a ON a.attrelid = c.conrelid AND a.attnum = c.conkey[1]
     WHERE c.contype = 'f'
       AND c.conrelid = 'public.buildings'::regclass
       AND a.attname = 'project_id';
    IF v_fk_targets IS DISTINCT FROM 'projects' THEN
        RAISE EXCEPTION 'rollback aborted: buildings.project_id must reference projects (found: %). Nothing was changed.',
            coalesce(v_fk_targets, 'no foreign key');
    END IF;

    IF NOT EXISTS (SELECT 1 FROM information_schema.columns
                    WHERE table_schema = 'public' AND table_name = 'buildings'
                      AND column_name = 'legacy_building_project_id') THEN
        RAISE EXCEPTION 'rollback aborted: backup column buildings.legacy_building_project_id is missing (cleanup already run?). Restore from backup only. Nothing was changed.';
    END IF;

    -- Stage 2 must be undone first.
    IF EXISTS (SELECT 1 FROM information_schema.columns
                WHERE table_schema = 'public' AND table_name = 'buildings'
                  AND column_name = 'show_in_reception_desk') THEN
        RAISE EXCEPTION 'rollback aborted: stage 2 (show_in_reception_desk) is applied. Roll back stage 2 first. Nothing was changed.';
    END IF;

    -- Stage 1 offers no way to create or delete a building, so the set must be identical.
    SELECT string_agg(b.id::text, ', ' ORDER BY b.id) INTO v_problem
      FROM public.buildings b
     WHERE NOT EXISTS (SELECT 1 FROM public.bld_link_snapshot_20261203 s WHERE s.building_id = b.id);
    IF v_problem IS NOT NULL THEN
        RAISE EXCEPTION 'rollback aborted: buildings created after the migration (no previous link exists): %. Nothing was changed.', v_problem;
    END IF;

    SELECT string_agg(s.building_id::text, ', ' ORDER BY s.building_id) INTO v_problem
      FROM public.bld_link_snapshot_20261203 s
     WHERE NOT EXISTS (SELECT 1 FROM public.buildings b WHERE b.id = s.building_id);
    IF v_problem IS NOT NULL THEN
        RAISE EXCEPTION 'rollback aborted: buildings deleted after the migration: %. Nothing was changed.', v_problem;
    END IF;

    -- A building's project is immutable; a change means a direct database write.
    SELECT string_agg(format('building %s: project %s, expected %s', b.id, b.project_id, s.target_project_id), '; ' ORDER BY b.id)
      INTO v_problem
      FROM public.buildings b
      JOIN public.bld_link_snapshot_20261203 s ON s.building_id = b.id
     WHERE b.project_id IS DISTINCT FROM s.target_project_id;
    IF v_problem IS NOT NULL THEN
        RAISE EXCEPTION 'rollback aborted: building project changed after the migration: %. Nothing was changed.', v_problem;
    END IF;

    SELECT string_agg(b.id::text, ', ' ORDER BY b.id) INTO v_problem
      FROM public.buildings b
      JOIN public.bld_link_snapshot_20261203 s ON s.building_id = b.id
     WHERE b.legacy_building_project_id IS DISTINCT FROM s.legacy_building_project_id;
    IF v_problem IS NOT NULL THEN
        RAISE EXCEPTION 'rollback aborted: backup column changed for buildings: %. Nothing was changed.', v_problem;
    END IF;

    SELECT string_agg(DISTINCT s.legacy_building_project_id::text, ', ') INTO v_problem
      FROM public.bld_link_snapshot_20261203 s
     WHERE s.legacy_building_project_id IS NOT NULL
       AND NOT EXISTS (SELECT 1 FROM public.building_projects bp WHERE bp.id = s.legacy_building_project_id);
    IF v_problem IS NOT NULL THEN
        RAISE EXCEPTION 'rollback aborted: building_projects rows no longer exist: %. Nothing was changed.', v_problem;
    END IF;

    -- Apartments that were in a building must not have moved to another building.
    -- (New apartments are fine; the rollback does not touch apartments.)
    SELECT string_agg(format('apartment %s (was building %s, now %s)', a.id, s.building_id, a.building_id), '; ' ORDER BY a.id)
      INTO v_problem
      FROM public.bld_link_snapshot_20261203 s
      JOIN public.apartments a ON a.id = ANY (s.apartment_ids)
     WHERE a.building_id <> s.building_id;
    IF v_problem IS NOT NULL THEN
        RAISE EXCEPTION 'rollback aborted: apartments moved between buildings: %. Nothing was changed.', v_problem;
    END IF;
END $$;

-- ---------------------------------------------------------------------------
-- 2. Restore the previous link.
-- ---------------------------------------------------------------------------
ALTER TABLE public.buildings ALTER COLUMN project_id DROP NOT NULL;

DO $$
DECLARE
    r record;
BEGIN
    FOR r IN
        SELECT c.conname
          FROM pg_constraint c
          JOIN pg_attribute a ON a.attrelid = c.conrelid AND a.attnum = c.conkey[1]
         WHERE c.contype = 'f'
           AND c.conrelid = 'public.buildings'::regclass
           AND a.attname = 'project_id'
    LOOP
        EXECUTE format('ALTER TABLE public.buildings DROP CONSTRAINT %I', r.conname);
    END LOOP;
END $$;

DO $$
DECLARE
    v_updated  integer;
    v_expected integer;
BEGIN
    UPDATE public.buildings SET project_id = legacy_building_project_id;
    GET DIAGNOSTICS v_updated = ROW_COUNT;
    SELECT count(*) INTO v_expected FROM public.bld_link_snapshot_20261203;
    IF v_updated <> v_expected THEN
        RAISE EXCEPTION 'rollback aborted: restored % building(s), expected %. Rolled back.', v_updated, v_expected;
    END IF;
END $$;

ALTER TABLE public.buildings
    ADD CONSTRAINT buildings_project_id_fkey
    FOREIGN KEY (project_id) REFERENCES public.building_projects(id);

ALTER TABLE public.buildings DROP COLUMN legacy_building_project_id;

-- ---------------------------------------------------------------------------
-- 3. Final check, then keep the snapshot for the record under a new name
--    (so the migration can be run again).
-- ---------------------------------------------------------------------------
DO $$
DECLARE
    v_problem text;
BEGIN
    SELECT string_agg(s.building_id::text, ', ' ORDER BY s.building_id) INTO v_problem
      FROM public.bld_link_snapshot_20261203 s
      JOIN public.buildings b ON b.id = s.building_id
     WHERE b.project_id IS DISTINCT FROM s.legacy_building_project_id;
    IF v_problem IS NOT NULL THEN
        RAISE EXCEPTION 'rollback aborted: buildings not restored to their previous project: %. Rolled back.', v_problem;
    END IF;

    EXECUTE format('ALTER TABLE public.bld_link_snapshot_20261203 RENAME TO %I',
                   'bld_link_snapshot_rb_' || to_char(now(), 'YYYYMMDDHH24MISS'));
END $$;

SELECT b.id AS building_id, b.name, b.project_id AS desk_project_id, bp.name AS desk_project_name
  FROM public.buildings b
  LEFT JOIN public.building_projects bp ON bp.id = b.project_id
 ORDER BY b.id;

COMMIT;
