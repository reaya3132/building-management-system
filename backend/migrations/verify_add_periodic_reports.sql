-- Verification of add_periodic_reports.sql. Changes nothing: every test row runs inside
-- a transaction that is rolled back at the end.
--   psql "$DATABASE_URL" -v ON_ERROR_STOP=1 -f backend/migrations/verify_add_periodic_reports.sql
-- Expected: one NOTICE line "OK ..." per check and a final "ALL CHECKS PASSED".
-- Needs one user and one parent project. The building checks use an existing building
-- of that project; without one they are reported as SKIPPED.

BEGIN;

DO $v$
DECLARE
    u int := (SELECT min(id) FROM users);
    p int;
    b int;
    ft int;
    rt int;
    rt2 int;
    f int;
    r int;
    c int;
    t text;
BEGIN
    IF u IS NULL THEN
        RAISE EXCEPTION 'No user in users; cannot run the insert checks.';
    END IF;
    SELECT project_id, id INTO p, b FROM buildings ORDER BY id LIMIT 1;
    IF p IS NULL THEN
        p := (SELECT min(id) FROM projects);
    END IF;
    IF p IS NULL THEN
        RAISE EXCEPTION 'No project in projects; cannot run the insert checks.';
    END IF;

    -- Structure -----------------------------------------------------------
    FOREACH t IN ARRAY ARRAY['periodic_reports', 'periodic_report_assignees',
                             'report_cycles', 'report_cycle_assignees'] LOOP
        IF coalesce(obj_description(to_regclass('public.' || t), 'pg_class'), '') <> 'owner:add_periodic_reports' THEN
            RAISE EXCEPTION 'Missing table % or its ownership marker', t;
        END IF;
    END LOOP;
    RAISE NOTICE 'OK markers';

    FOREACH t IN ARRAY ARRAY['ux_periodic_reports_type_no_building', 'ux_periodic_reports_type_building',
                             'ix_periodic_reports_building', 'ix_periodic_reports_primary_assignee',
                             'ix_periodic_report_assignees_user', 'ix_report_cycles_supplier',
                             'ix_report_cycles_primary_assignee', 'ix_report_cycle_assignees_user'] LOOP
        IF to_regclass('public.' || t) IS NULL THEN
            RAISE EXCEPTION 'Missing index %', t;
        END IF;
    END LOOP;
    RAISE NOTICE 'OK indexes';

    IF EXISTS (SELECT 1 FROM pg_constraint
                WHERE contype = 'f'
                  AND conrelid IN ('public.periodic_reports'::regclass, 'public.report_cycles'::regclass,
                                   'public.report_cycle_assignees'::regclass)
                  AND confdeltype <> 'r')
       OR EXISTS (SELECT 1 FROM pg_constraint
                   WHERE contype = 'f' AND conrelid = 'public.periodic_report_assignees'::regclass
                     AND confdeltype <> CASE WHEN confrelid = 'public.periodic_reports'::regclass
                                             THEN 'c' ELSE 'r' END) THEN
        RAISE EXCEPTION 'Foreign key delete rules differ from the plan (RESTRICT; report assignees CASCADE)';
    END IF;
    RAISE NOTICE 'OK foreign key delete rules';

    -- Valid rows ------------------------------------------------------------
    INSERT INTO checklist_items (checklist_type, name, created_at, created_by_user_id)
    VALUES ('folder_type', '__verify reports folder type', now() AT TIME ZONE 'utc', u) RETURNING id INTO ft;
    INSERT INTO checklist_items (checklist_type, name, created_at, created_by_user_id)
    VALUES ('report_type', '__verify reports type 1', now() AT TIME ZONE 'utc', u) RETURNING id INTO rt;
    INSERT INTO checklist_items (checklist_type, name, created_at, created_by_user_id)
    VALUES ('report_type', '__verify reports type 2', now() AT TIME ZONE 'utc', u) RETURNING id INTO rt2;
    INSERT INTO report_folders (project_id, folder_type_item_id, name, created_at, created_by_user_id)
    VALUES (p, ft, '__verify reports folder', now() AT TIME ZONE 'utc', u) RETURNING id INTO f;

    INSERT INTO periodic_reports (folder_id, report_type_item_id, name, created_at, created_by_user_id)
    VALUES (f, rt, '__verify report', now() AT TIME ZONE 'utc', u) RETURNING id INTO r;
    IF (SELECT lifecycle_state || '/' || report_kind FROM periodic_reports WHERE id = r)
       <> 'preparation/report_type' THEN
        RAISE EXCEPTION 'FAILED: defaults';
    END IF;
    RAISE NOTICE 'OK report created in preparation without a building';

    -- Duplicates ------------------------------------------------------------
    BEGIN
        INSERT INTO periodic_reports (folder_id, report_type_item_id, name, created_at, created_by_user_id)
        VALUES (f, rt, 'dup', now(), u);
        RAISE EXCEPTION 'FAILED: second report of a type without a building accepted';
    EXCEPTION WHEN unique_violation THEN RAISE NOTICE 'OK one report of a type without a building per folder';
    END;

    UPDATE periodic_reports SET archived_at = now(), archived_by_user_id = u, archive_source = 'self' WHERE id = r;
    BEGIN
        INSERT INTO periodic_reports (folder_id, report_type_item_id, name, created_at, created_by_user_id)
        VALUES (f, rt, 'dup', now(), u);
        RAISE EXCEPTION 'FAILED: archived report did not count as a duplicate';
    EXCEPTION WHEN unique_violation THEN RAISE NOTICE 'OK archived reports count';
    END;
    UPDATE periodic_reports SET archived_at = NULL, archived_by_user_id = NULL, archive_source = NULL WHERE id = r;

    INSERT INTO periodic_reports (folder_id, report_type_item_id, name, created_at, created_by_user_id)
    VALUES (f, rt2, '__verify report', now() AT TIME ZONE 'utc', u);
    RAISE NOTICE 'OK same name, other type accepted (names are not unique)';

    IF b IS NULL THEN
        RAISE NOTICE 'SKIPPED building checks: no building in buildings';
    ELSE
        UPDATE periodic_reports SET address_building_id = b WHERE id = r;  -- assigned later
        INSERT INTO periodic_reports (folder_id, report_type_item_id, name, created_at, created_by_user_id)
        VALUES (f, rt, 'again without building', now() AT TIME ZONE 'utc', u);
        RAISE NOTICE 'OK building assigned later; the indexes then allow a report of the type without one';
        BEGIN
            INSERT INTO periodic_reports (folder_id, report_type_item_id, address_building_id, name,
                                          created_at, created_by_user_id)
            VALUES (f, rt, b, 'dup building', now(), u);
            RAISE EXCEPTION 'FAILED: building twice for one type';
        EXCEPTION WHEN unique_violation THEN RAISE NOTICE 'OK building at most once per type in a folder';
        END;
    END IF;

    -- Rejected values -------------------------------------------------------
    BEGIN
        INSERT INTO periodic_reports (folder_id, report_type_item_id, name, created_at, created_by_user_id)
        VALUES (f, ft, 'wrong type', now(), u);
        RAISE EXCEPTION 'FAILED: folder type as report type accepted';
    EXCEPTION WHEN foreign_key_violation THEN RAISE NOTICE 'OK report type must be a report type';
    END;

    BEGIN
        UPDATE periodic_reports SET name = '  ' WHERE id = r;
        RAISE EXCEPTION 'FAILED: blank name accepted';
    EXCEPTION WHEN check_violation THEN RAISE NOTICE 'OK blank name rejected';
    END;

    BEGIN
        UPDATE periodic_reports SET details = repeat('x', 5001) WHERE id = r;
        RAISE EXCEPTION 'FAILED: details over 5000 accepted';
    EXCEPTION WHEN check_violation THEN RAISE NOTICE 'OK details limited to 5000';
    END;

    BEGIN
        UPDATE periodic_reports SET reminder_days = 181 WHERE id = r;
        RAISE EXCEPTION 'FAILED: 181 reminder days accepted';
    EXCEPTION WHEN check_violation THEN RAISE NOTICE 'OK reminder days limited to 180';
    END;

    BEGIN
        UPDATE periodic_reports SET periodicity_value = 31, periodicity_unit = 'day' WHERE id = r;
        RAISE EXCEPTION 'FAILED: periodicity 31 accepted';
    EXCEPTION WHEN check_violation THEN RAISE NOTICE 'OK periodicity limited to 30';
    END;

    BEGIN
        UPDATE periodic_reports SET periodicity_value = 3 WHERE id = r;
        RAISE EXCEPTION 'FAILED: periodicity value without unit accepted';
    EXCEPTION WHEN check_violation THEN RAISE NOTICE 'OK periodicity value and unit together';
    END;

    BEGIN
        UPDATE periodic_reports SET periodicity_value = 3, periodicity_unit = 'year' WHERE id = r;
        RAISE EXCEPTION 'FAILED: unknown unit accepted';
    EXCEPTION WHEN check_violation THEN RAISE NOTICE 'OK unit is day, week or month';
    END;

    BEGIN
        UPDATE periodic_reports SET lifecycle_state = 'active', activated_at = now(), activated_by_user_id = u
         WHERE id = r;
        RAISE EXCEPTION 'FAILED: active without periodicity accepted';
    EXCEPTION WHEN check_violation THEN RAISE NOTICE 'OK active needs a periodicity';
    END;

    BEGIN
        UPDATE periodic_reports SET lifecycle_state = 'active', periodicity_value = 1, periodicity_unit = 'month'
         WHERE id = r;
        RAISE EXCEPTION 'FAILED: active without activation fields accepted';
    EXCEPTION WHEN check_violation THEN RAISE NOTICE 'OK activation fields set when leaving preparation';
    END;

    BEGIN
        UPDATE periodic_reports SET archived_at = now(), archived_by_user_id = u WHERE id = r;
        RAISE EXCEPTION 'FAILED: archive without source accepted';
    EXCEPTION WHEN check_violation THEN RAISE NOTICE 'OK archive fields together';
    END;

    BEGIN
        UPDATE periodic_reports SET tracking_stopped_at = now(), tracking_stopped_by_user_id = u WHERE id = r;
        RAISE EXCEPTION 'FAILED: stop tracking on a preparation report accepted';
    EXCEPTION WHEN check_violation THEN RAISE NOTICE 'OK stop tracking only on an active report';
    END;

    UPDATE periodic_reports SET lifecycle_state = 'active', periodicity_value = 6, periodicity_unit = 'month',
                                activated_at = now(), activated_by_user_id = u, reminder_days = 180
     WHERE id = r;
    UPDATE periodic_reports SET tracking_stopped_at = now(), tracking_stopped_by_user_id = u WHERE id = r;
    RAISE NOTICE 'OK activation and stop tracking';

    BEGIN
        UPDATE periodic_reports SET lifecycle_state = 'inactive' WHERE id = r;
        RAISE EXCEPTION 'FAILED: inactive with periodicity accepted';
    EXCEPTION WHEN check_violation THEN RAISE NOTICE 'OK inactive has no periodicity';
    END;

    -- Cycles and assignees --------------------------------------------------
    INSERT INTO report_cycles (report_id, cycle_no, start_date, end_date, periodicity_value, periodicity_unit,
                               primary_assignee_id, created_at, created_by_user_id)
    VALUES (r, 1, DATE '2026-01-31', DATE '2026-02-28', 1, 'month', u, now() AT TIME ZONE 'utc', u)
    RETURNING id INTO c;
    INSERT INTO report_cycle_assignees (cycle_id, user_id, created_at, created_by_user_id)
    VALUES (c, u, now() AT TIME ZONE 'utc', u);
    INSERT INTO periodic_report_assignees (report_id, user_id, created_at, created_by_user_id)
    VALUES (r, u, now() AT TIME ZONE 'utc', u);
    RAISE NOTICE 'OK cycle and assignees';

    BEGIN
        INSERT INTO report_cycles (report_id, cycle_no, created_at, created_by_user_id) VALUES (r, 1, now(), u);
        RAISE EXCEPTION 'FAILED: duplicate cycle_no accepted';
    EXCEPTION WHEN unique_violation THEN RAISE NOTICE 'OK cycle_no unique per report';
    END;

    BEGIN
        INSERT INTO report_cycles (report_id, cycle_no, created_at, created_by_user_id) VALUES (r, 0, now(), u);
        RAISE EXCEPTION 'FAILED: cycle_no 0 accepted';
    EXCEPTION WHEN check_violation THEN RAISE NOTICE 'OK cycle_no positive';
    END;

    BEGIN
        INSERT INTO report_cycles (report_id, cycle_no, start_date, end_date, created_at, created_by_user_id)
        VALUES (r, 2, DATE '2026-03-01', DATE '2026-02-01', now(), u);
        RAISE EXCEPTION 'FAILED: end before start accepted';
    EXCEPTION WHEN check_violation THEN RAISE NOTICE 'OK end date not before start date';
    END;

    BEGIN
        INSERT INTO report_cycles (report_id, cycle_no, periodicity_value, periodicity_unit,
                                   created_at, created_by_user_id)
        VALUES (r, 2, 1, 'week', now(), u);
        RAISE EXCEPTION 'FAILED: periodic cycle without start accepted';
    EXCEPTION WHEN check_violation THEN RAISE NOTICE 'OK periodic cycle has a start date';
    END;

    BEGIN
        INSERT INTO report_cycles (report_id, cycle_no, supplier_id, created_at, created_by_user_id)
        VALUES (r, 2, -1, now(), u);
        RAISE EXCEPTION 'FAILED: unknown supplier accepted';
    EXCEPTION WHEN foreign_key_violation THEN RAISE NOTICE 'OK unknown supplier rejected';
    END;

    BEGIN
        INSERT INTO periodic_report_assignees (report_id, user_id, created_at, created_by_user_id)
        VALUES (r, u, now(), u);
        RAISE EXCEPTION 'FAILED: duplicate report assignee accepted';
    EXCEPTION WHEN unique_violation THEN RAISE NOTICE 'OK report assignee once';
    END;

    BEGIN
        DELETE FROM periodic_reports WHERE id = r;
        RAISE EXCEPTION 'FAILED: report with a cycle deleted';
    EXCEPTION WHEN foreign_key_violation OR restrict_violation THEN RAISE NOTICE 'OK RESTRICT: a report with cycles is kept';
    END;

    BEGIN
        DELETE FROM report_folders WHERE id = f;
        RAISE EXCEPTION 'FAILED: folder with reports deleted';
    EXCEPTION WHEN foreign_key_violation OR restrict_violation THEN RAISE NOTICE 'OK RESTRICT: a folder with reports is kept';
    END;

    -- A preparation report is deleted together with its assignee rows.
    INSERT INTO checklist_items (checklist_type, name, created_at, created_by_user_id)
    VALUES ('report_type', '__verify reports type 3', now() AT TIME ZONE 'utc', u) RETURNING id INTO rt;
    INSERT INTO periodic_reports (folder_id, report_type_item_id, name, created_at, created_by_user_id)
    VALUES (f, rt, 'to delete', now() AT TIME ZONE 'utc', u) RETURNING id INTO r;
    INSERT INTO periodic_report_assignees (report_id, user_id, created_at, created_by_user_id)
    VALUES (r, u, now() AT TIME ZONE 'utc', u);
    DELETE FROM periodic_reports WHERE id = r;
    IF EXISTS (SELECT 1 FROM periodic_report_assignees WHERE report_id = r) THEN
        RAISE EXCEPTION 'FAILED: report assignees left after deleting the report';
    END IF;
    RAISE NOTICE 'OK deleting a preparation report deletes its assignee rows';

    RAISE NOTICE 'ALL CHECKS PASSED';
END
$v$;

ROLLBACK;
