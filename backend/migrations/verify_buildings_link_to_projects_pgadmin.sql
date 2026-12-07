
-- Read-only verification: buildings -> projects migration (stage 1)
-- pgAdmin-compatible version.
-- Changes nothing.

-- ============================================================
-- 1. Foreign key(s) on buildings.project_id
-- Expected: projects, ON DELETE RESTRICT
-- ============================================================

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


-- ============================================================
-- 2. buildings.project_id nullability and indexes
-- ============================================================

SELECT
    column_name,
    data_type,
    is_nullable
FROM information_schema.columns
WHERE table_schema = 'public'
  AND table_name = 'buildings'
  AND column_name IN ('project_id', 'legacy_building_project_id');

SELECT
    indexname,
    indexdef
FROM pg_indexes
WHERE schemaname = 'public'
  AND tablename = 'buildings';


-- ============================================================
-- 3. All buildings, with the project they reference
-- ============================================================

SELECT
    b.id,
    b.name,
    b.project_id,
    p.name AS in_projects,
    p.is_parent_project,
    p.is_active,
    bp.name AS in_building_projects
FROM public.buildings b
LEFT JOIN public.projects p
    ON p.id = b.project_id
LEFT JOIN public.building_projects bp
    ON bp.id = b.project_id
ORDER BY b.id;


-- ============================================================
-- 4. Problems
-- Expected: 0 rows after migration
-- ============================================================

SELECT
    b.id,
    b.name,
    b.project_id
FROM public.buildings b
LEFT JOIN public.projects p
    ON p.id = b.project_id
WHERE p.id IS NULL
   OR p.is_parent_project IS NOT TRUE;


-- ============================================================
-- 5. Linked data per building
-- Counts must be identical before / after / after rollback
-- ============================================================

SELECT
    b.id,
    (SELECT count(*)
     FROM public.apartments a
     WHERE a.building_id = b.id) AS apartments,

    (SELECT count(*)
     FROM public.tenants t
     JOIN public.apartments a ON a.id = t.apartment_id
     WHERE a.building_id = b.id) AS tenants,

    (SELECT count(*)
     FROM public.apartment_keys k
     JOIN public.apartments a ON a.id = k.apartment_id
     WHERE a.building_id = b.id) AS keys,

    (SELECT count(*)
     FROM public.tasks k
     WHERE k.building_id = b.id) AS tasks_by_building,

    (SELECT count(*)
     FROM public.tasks k
     JOIN public.apartments a ON a.id = k.apartment_id
     WHERE a.building_id = b.id) AS tasks_by_apartment,

    (SELECT count(*)
     FROM public.iam_resource_policies r
     WHERE r.resource_type = 'building_reception'
       AND r.resource_id = b.id::text) AS desk_permissions

FROM public.buildings b
ORDER BY b.id;


-- ============================================================
-- 6. Backup column vs snapshot
-- Expected: snapshot exists and all rows have ok = TRUE
-- ============================================================

SELECT
    s.building_id,
    s.name,
    s.legacy_building_project_id,
    s.target_project_id,
    b.project_id AS current_project_id,
    b.legacy_building_project_id AS current_backup,

    (
        b.project_id = s.target_project_id
        AND b.legacy_building_project_id
            IS NOT DISTINCT FROM s.legacy_building_project_id
    ) AS ok,

    s.migrated_at,
    s.migrated_by

FROM public.bld_link_snapshot_20261203 s
LEFT JOIN public.buildings b
    ON b.id = s.building_id
ORDER BY s.building_id;
