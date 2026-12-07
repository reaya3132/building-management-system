-- Read-only verification: buildings.show_in_reception_desk (stage 2).
-- pgAdmin-compatible (no psql meta-commands). Changes nothing.
--
-- EVERY query in this file is safe to run at ANY time: before the migration, after it, and after a
-- rollback. None of them fails because a table or column does not exist yet. Run the file at each
-- of those moments, save the output and compare.
--
--   PART A  (result grids)   - state of the column and of the stage-1 link; building and linked-data
--                              counts. Must be identical before / after / after rollback, except for
--                              the column and the index themselves (A1, A2, A6).
--   PART B  (Messages tab)   - report on the bookkeeping tables of the latest migration run. It is
--                              printed as NOTICE messages: in pgAdmin open the "Messages" tab (in
--                              psql they appear inline). Before the migration it only says that
--                              nothing has been recorded yet.

-- ============================================================
-- PART A
-- ============================================================

-- A1. Where are we?  APPLIED / NOT APPLIED (or rolled back)
SELECT CASE WHEN EXISTS (SELECT 1 FROM information_schema.columns
                          WHERE table_schema = 'public' AND table_name = 'buildings'
                            AND column_name = 'show_in_reception_desk')
            THEN 'APPLIED: the column exists'
            ELSE 'NOT APPLIED (or rolled back): the column does not exist' END AS stage_2_state;

-- A2. The column. Expected after migration: boolean, NO, false (no row before / after a rollback)
SELECT column_name, data_type, is_nullable, column_default
FROM information_schema.columns
WHERE table_schema = 'public'
  AND table_name = 'buildings'
  AND column_name = 'show_in_reception_desk';

-- A3. Stage 1 is still intact. Expected: projects, RESTRICT
SELECT
    c.conname,
    c.confrelid::regclass AS references_table,
    CASE c.confdeltype
        WHEN 'r' THEN 'RESTRICT'
        WHEN 'a' THEN 'NO ACTION'
        WHEN 'c' THEN 'CASCADE'
        WHEN 'n' THEN 'SET NULL'
        ELSE c.confdeltype::text
    END AS on_delete
FROM pg_constraint c
JOIN pg_attribute a
    ON a.attrelid = c.conrelid
   AND a.attnum = c.conkey[1]
WHERE c.contype = 'f'
  AND c.conrelid = 'public.buildings'::regclass
  AND a.attname = 'project_id';

-- A4. All buildings (ids, names and projects must never change).
--     The flag is read from the row as text, so this works before and after the migration.
SELECT
    b.id,
    b.name,
    b.project_id,
    to_jsonb(b) ->> 'show_in_reception_desk' AS show_in_reception_desk
FROM public.buildings b
ORDER BY b.id;

-- A5. Linked data per building. Must be identical before / after / after rollback
SELECT
    b.id,
    (SELECT count(*) FROM public.apartments a WHERE a.building_id = b.id) AS apartments,
    (SELECT count(*)
     FROM public.tenants t
     JOIN public.apartments a ON a.id = t.apartment_id
     WHERE a.building_id = b.id) AS tenants,
    (SELECT count(*)
     FROM public.apartment_keys k
     JOIN public.apartments a ON a.id = k.apartment_id
     WHERE a.building_id = b.id) AS keys,
    (SELECT count(*) FROM public.tasks k WHERE k.building_id = b.id) AS tasks_by_building,
    (SELECT count(*)
     FROM public.iam_resource_policies r
     WHERE r.resource_type = 'building_reception'
       AND r.resource_id = b.id::text) AS desk_permissions
FROM public.buildings b
ORDER BY b.id;

-- A6. Unique-name index. Expected after migration: one row, is_unique = true, is_valid = true
--     (no row before the migration or after a rollback)
SELECT i.indexrelid::regclass AS index_name,
       i.indisunique AS is_unique,
       i.indisvalid AS is_valid,
       pg_get_indexdef(i.indexrelid) AS definition
FROM pg_index i
WHERE i.indrelid = 'public.buildings'::regclass
  AND i.indexrelid = to_regclass('public.ux_buildings_project_name_norm');

-- A7. Duplicate names inside a project, normalized exactly like the index.
--     Expected: 0 rows at ANY time. Rows here BEFORE the migration make it stop; fix them first.
SELECT b.project_id,
       lower(btrim(regexp_replace(b.name, '\s+', ' ', 'g'))) AS normalized_name,
       string_agg(b.id::text || ':' || b.name, ' | ' ORDER BY b.id) AS buildings
FROM public.buildings b
GROUP BY 1, 2
HAVING count(*) > 1
ORDER BY 1, 2;

-- ============================================================
-- PART B  - open the Messages tab to read it.
--   The bookkeeping tables are only touched when they exist.
--   Right after the migration expect:  every building  ok=true  and  all ok = true.
--   ok=false means the flag changed, or a building was added or deleted since the snapshot:
--   a rollback would refuse (and say why).
-- ============================================================
DO $$
DECLARE
    v_run     uuid;
    v_has_col boolean;
    v_snap    integer;
    v_added   integer;
    v_bad     integer := 0;
    v_ok      boolean;
    r         record;
BEGIN
    SELECT EXISTS (SELECT 1 FROM information_schema.columns
                    WHERE table_schema = 'public' AND table_name = 'buildings'
                      AND column_name = 'show_in_reception_desk')
      INTO v_has_col;

    IF to_regclass('public.bld_desk_run') IS NULL OR to_regclass('public.bld_desk_snapshot') IS NULL THEN
        RAISE NOTICE 'SNAPSHOT: not present - the stage 2 migration has not run on this database yet. Nothing to compare.';
        RETURN;
    END IF;

    SELECT run_id INTO v_run FROM public.bld_desk_run ORDER BY created_at DESC, run_id DESC LIMIT 1;
    IF v_run IS NULL THEN
        RAISE NOTICE 'SNAPSHOT: the tables exist but no run is recorded.';
        RETURN;
    END IF;

    SELECT count(*) INTO v_snap FROM public.bld_desk_snapshot WHERE run_id = v_run;
    RAISE NOTICE 'LATEST RUN: % (% buildings in its snapshot)', v_run, v_snap;

    IF NOT v_has_col THEN
        RAISE NOTICE 'COLUMN: absent (not applied or rolled back). The snapshot is kept for the record.';
        RETURN;
    END IF;

    FOR r IN
        SELECT s.building_id, s.building_name, s.show_in_reception_desk AS snapshot_value,
               b.id AS found_id,
               (to_jsonb(b) ->> 'show_in_reception_desk')::boolean AS current_value
          FROM public.bld_desk_snapshot s
          LEFT JOIN public.buildings b ON b.id = s.building_id
         WHERE s.run_id = v_run
         ORDER BY s.building_id
    LOOP
        v_ok := r.found_id IS NOT NULL AND r.current_value IS NOT DISTINCT FROM r.snapshot_value;
        IF NOT v_ok THEN
            v_bad := v_bad + 1;
        END IF;
        RAISE NOTICE 'building % (%): snapshot=% current=% ok=%',
            r.building_id, r.building_name, r.snapshot_value::text, r.current_value::text, v_ok::text;
    END LOOP;

    SELECT count(*) INTO v_added
      FROM public.buildings b
     WHERE NOT EXISTS (SELECT 1 FROM public.bld_desk_snapshot s WHERE s.run_id = v_run AND s.building_id = b.id);
    RAISE NOTICE 'SUMMARY: % building(s) differ from the snapshot, % building(s) added since; all ok = %',
        v_bad, v_added, (v_bad = 0 AND v_added = 0)::text;
END $$;
