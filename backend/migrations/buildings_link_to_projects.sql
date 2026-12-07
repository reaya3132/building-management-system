-- Stage 1: link buildings directly to their parent project (פרויקט על) in `projects`.
--
-- What it does (one transaction — it either fully succeeds or changes nothing):
--   * keeps buildings.project_id (same column name, same index ix_buildings_project_id);
--   * copies the current value (a building_projects.id) into a new backup column
--     buildings.legacy_building_project_id (no foreign key);
--   * replaces the foreign key: buildings.project_id -> projects(id) ON DELETE RESTRICT;
--   * moves every building to the ONE parent project given in section 0;
--   * makes buildings.project_id NOT NULL;
--   * stores a snapshot (bld_link_snapshot_20261203) used to verify the
--     result and to make a safe rollback possible.
--
-- What it never does:
--   * change any id (buildings, apartments, tasks, permissions …);
--   * touch any table other than `buildings` (plus creating the snapshot table);
--   * drop building_projects or the backup column (that is a separate, later cleanup).
--
-- Rollback: backend/migrations/rollback_buildings_link_to_projects.sql
-- Read-only checks (before / after / after rollback): verify_buildings_link_to_projects.sql
--
-- BEFORE RUNNING
--   1. Take a full backup (pg_dump).
--   2. Put the target parent project id in section 0 (one row). The script stops unless
--      it is an existing, active parent project AND every building currently belongs to
--      one and the same existing desk project.
--   3. Stop the application server. Start the NEW server only after this script
--      committed successfully (the new server refuses to start without it).
--
-- Usage (PostgreSQL):
--   psql "$DATABASE_URL" -v ON_ERROR_STOP=1 -f backend/migrations/buildings_link_to_projects.sql
--
-- Snapshot access: the snapshot table is created by (and owned by) the role that runs
-- this file, and PUBLIC gets no rights on it. If the application logs in with a
-- DIFFERENT role, it has no access. If the application logs in with the SAME role
-- (the table owner), REVOKE cannot restrict it — prefer running this file with a
-- separate admin role.

BEGIN;

SET LOCAL lock_timeout = '5s';

-- ---------------------------------------------------------------------------
-- 0. Target parent project.   *** EDIT BEFORE RUNNING: exactly one projects.id ***
--    All buildings move to this one parent project. The script refuses unless every
--    building currently belongs to the same single desk project (verified below).
-- ---------------------------------------------------------------------------
CREATE TEMP TABLE migration_target (project_id integer NOT NULL) ON COMMIT DROP;

-- INSERT INTO migration_target (project_id) VALUES (<projects.id>);
-- ---------------------------------------------------------------------------
-- 1. Preconditions — stop without changing anything if one fails.
-- ---------------------------------------------------------------------------
DO $$
DECLARE
    v_fk_targets text;
    v_targets    integer;
    v_buildings  integer;
    v_unlinked   text;
    v_desk_count integer;
    v_bad        text;
BEGIN
    SELECT count(*) INTO v_targets FROM migration_target;
    IF v_targets <> 1 THEN
        RAISE EXCEPTION 'aborted: section 0 must hold exactly one target project (found %). Nothing was changed.', v_targets;
    END IF;

    SELECT count(*) INTO v_buildings FROM public.buildings;
    IF v_buildings = 0 THEN
        RAISE EXCEPTION 'aborted: no buildings to migrate. Nothing was changed.';
    END IF;

    SELECT string_agg(b.id::text, ', ' ORDER BY b.id) INTO v_unlinked
      FROM public.buildings b
      LEFT JOIN public.building_projects bp ON bp.id = b.project_id
     WHERE bp.id IS NULL;
    IF v_unlinked IS NOT NULL THEN
        RAISE EXCEPTION 'aborted: buildings without an existing desk project: %. Nothing was changed.', v_unlinked;
    END IF;

    SELECT count(DISTINCT project_id) INTO v_desk_count FROM public.buildings;
    IF v_desk_count <> 1 THEN
        RAISE EXCEPTION 'aborted: buildings belong to % different desk projects; this migration moves one desk project only. Nothing was changed.', v_desk_count;
    END IF;
    SELECT string_agg(DISTINCT c.confrelid::regclass::text, ', ')
      INTO v_fk_targets
      FROM pg_constraint c
      JOIN pg_attribute a ON a.attrelid = c.conrelid AND a.attnum = c.conkey[1]
     WHERE c.contype = 'f'
       AND c.conrelid = 'public.buildings'::regclass
       AND a.attname = 'project_id';
    IF v_fk_targets IS DISTINCT FROM 'building_projects' THEN
        RAISE EXCEPTION 'aborted: buildings.project_id must reference building_projects (found: %). Already migrated? Nothing was changed.',
            coalesce(v_fk_targets, 'no foreign key');
    END IF;

    IF EXISTS (SELECT 1 FROM information_schema.columns
                WHERE table_schema = 'public' AND table_name = 'buildings'
                  AND column_name = 'legacy_building_project_id') THEN
        RAISE EXCEPTION 'aborted: buildings.legacy_building_project_id already exists. Nothing was changed.';
    END IF;

    IF to_regclass('public.bld_link_snapshot_20261203') IS NOT NULL THEN
        RAISE EXCEPTION 'aborted: snapshot table bld_link_snapshot_20261203 already exists. Nothing was changed.';
    END IF;

    SELECT t.project_id::text INTO v_bad
      FROM migration_target t
      LEFT JOIN public.projects p ON p.id = t.project_id
     WHERE p.id IS NULL OR p.is_parent_project IS NOT TRUE OR p.is_active IS NOT TRUE;
    IF v_bad IS NOT NULL THEN
        RAISE EXCEPTION 'aborted: target project % must be an existing, active parent project. Nothing was changed.', v_bad;
    END IF;
END $$;

-- Every building -> the single target project.
CREATE TEMP TABLE building_target ON COMMIT DROP AS
SELECT b.id AS building_id, t.project_id
  FROM public.buildings b CROSS JOIN migration_target t;

-- ---------------------------------------------------------------------------
-- 2. Snapshot — the state before the change, used by the checks and the rollback.
--    Apartments carry tenants, keys, vehicles, deliveries, visits, documents and
--    activity, so an unchanged apartment-id list per building covers all of them.
-- ---------------------------------------------------------------------------
CREATE TABLE public.bld_link_snapshot_20261203 AS
SELECT b.id                       AS building_id,
       b.name                     AS name,
       b.project_id               AS legacy_building_project_id,
       t.project_id               AS target_project_id,
       coalesce((SELECT array_agg(a.id ORDER BY a.id)
                   FROM public.apartments a WHERE a.building_id = b.id), '{}')     AS apartment_ids,
       coalesce((SELECT array_agg(k.id ORDER BY k.id)
                   FROM public.tasks k WHERE k.building_id = b.id), '{}')          AS task_ids,
       coalesce((SELECT array_agg(r.id ORDER BY r.id)
                   FROM public.iam_resource_policies r
                  WHERE r.resource_type = 'building_reception'
                    AND r.resource_id = b.id::text), '{}')                         AS reception_policy_ids,
       now()                      AS migrated_at,
       current_user::text         AS migrated_by
  FROM public.buildings b
  JOIN building_target t ON t.building_id = b.id;

ALTER TABLE public.bld_link_snapshot_20261203 ADD PRIMARY KEY (building_id);

COMMENT ON TABLE public.bld_link_snapshot_20261203 IS
    'Snapshot written by backend/migrations/buildings_link_to_projects.sql (stage 1). '
    'Read by rollback_buildings_link_to_projects.sql. DO NOT MODIFY. '
    'Drop only in the approved cleanup step, together with buildings.legacy_building_project_id.';

REVOKE ALL ON public.bld_link_snapshot_20261203 FROM PUBLIC;

-- ---------------------------------------------------------------------------
-- 3. Change the link.
-- ---------------------------------------------------------------------------
ALTER TABLE public.buildings ADD COLUMN legacy_building_project_id integer;
UPDATE public.buildings SET legacy_building_project_id = project_id;

COMMENT ON COLUMN public.buildings.legacy_building_project_id IS
    'Backup of the former building_projects.id (stage 1 migration). Not used by the app. '
    'Removed in the approved cleanup step.';

-- Drop the old foreign key (its name is looked up, not assumed).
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
    UPDATE public.buildings b
       SET project_id = t.project_id
      FROM building_target t
     WHERE t.building_id = b.id;
    GET DIAGNOSTICS v_updated = ROW_COUNT;
    SELECT count(*) INTO v_expected FROM public.buildings;
    IF v_updated <> v_expected THEN
        RAISE EXCEPTION 'aborted: updated % building(s), expected %. Rolled back.', v_updated, v_expected;
    END IF;
END $$;

ALTER TABLE public.buildings
    ADD CONSTRAINT buildings_project_id_fkey
    FOREIGN KEY (project_id) REFERENCES public.projects(id) ON DELETE RESTRICT;

ALTER TABLE public.buildings ALTER COLUMN project_id SET NOT NULL;

-- Normally already present (unchanged column); kept for databases that lack it.
CREATE INDEX IF NOT EXISTS ix_buildings_project_id ON public.buildings (project_id);

-- ---------------------------------------------------------------------------
-- 4. Post-checks — any failure rolls the whole transaction back.
-- ---------------------------------------------------------------------------
DO $$
DECLARE
    v_problem text;
BEGIN
    IF (SELECT count(*) FROM public.buildings)
       <> (SELECT count(*) FROM public.bld_link_snapshot_20261203) THEN
        RAISE EXCEPTION 'aborted: building count differs from the snapshot. Rolled back.';
    END IF;

    SELECT string_agg(s.building_id::text, ', ' ORDER BY s.building_id) INTO v_problem
      FROM public.bld_link_snapshot_20261203 s
      LEFT JOIN public.buildings b ON b.id = s.building_id
     WHERE b.id IS NULL
        OR b.name IS DISTINCT FROM s.name
        OR b.project_id IS DISTINCT FROM s.target_project_id
        OR b.legacy_building_project_id IS DISTINCT FROM s.legacy_building_project_id;
    IF v_problem IS NOT NULL THEN
        RAISE EXCEPTION 'aborted: buildings not in the expected state: %. Rolled back.', v_problem;
    END IF;

    SELECT string_agg(b.id::text, ', ' ORDER BY b.id) INTO v_problem
      FROM public.buildings b
      JOIN public.projects p ON p.id = b.project_id
     WHERE p.is_parent_project IS NOT TRUE;
    IF v_problem IS NOT NULL THEN
        RAISE EXCEPTION 'aborted: buildings linked to a non-parent project: %. Rolled back.', v_problem;
    END IF;

    SELECT string_agg(s.building_id::text, ', ' ORDER BY s.building_id) INTO v_problem
      FROM public.bld_link_snapshot_20261203 s
     WHERE s.apartment_ids IS DISTINCT FROM coalesce((SELECT array_agg(a.id ORDER BY a.id)
                                FROM public.apartments a WHERE a.building_id = s.building_id), '{}')
        OR s.task_ids IS DISTINCT FROM coalesce((SELECT array_agg(k.id ORDER BY k.id)
                                FROM public.tasks k WHERE k.building_id = s.building_id), '{}')
        OR s.reception_policy_ids IS DISTINCT FROM coalesce((SELECT array_agg(r.id ORDER BY r.id)
                                FROM public.iam_resource_policies r
                               WHERE r.resource_type = 'building_reception'
                                 AND r.resource_id = s.building_id::text), '{}');
    IF v_problem IS NOT NULL THEN
        RAISE EXCEPTION 'aborted: linked apartments/tasks/permissions changed for buildings: %. Rolled back.', v_problem;
    END IF;
END $$;

-- Summary of the result.
SELECT b.id AS building_id, b.name, b.legacy_building_project_id AS old_desk_project,
       b.project_id AS parent_project_id, p.name AS parent_project_name,
       cardinality(s.apartment_ids) AS apartments, cardinality(s.task_ids) AS tasks,
       cardinality(s.reception_policy_ids) AS desk_permissions
  FROM public.buildings b
  JOIN public.projects p ON p.id = b.project_id
  JOIN public.bld_link_snapshot_20261203 s ON s.building_id = b.id
 ORDER BY b.id;

COMMIT;
