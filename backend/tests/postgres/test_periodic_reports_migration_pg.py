"""add_periodic_reports.sql, its rollback and verify file on a real PostgreSQL
(TEST_POSTGRES_URL only; every test uses its own throw-away database).

- after the folders stage, this one builds exactly the schema the models declare,
  marked for the rollback; it creates only the four reports tables and changes no
  existing table; it refuses a table it did not create and needs the folders first;
- the verify file passes (with and without a building) and leaves no rows;
- the duplicate rules (one report of a type without a building per folder, a building
  once per type, archived rows included) and the possibility to assign a building later;
- lifecycle, periodicity, reminder, archive, stop-tracking and cycle rules;
- deleting a preparation report deletes its assignee rows; a report with cycles and a
  folder with reports are kept (RESTRICT);
- the rollback refuses with rows or without the marker and drops only its tables; the
  folders rollback waits for this stage.
"""
from __future__ import annotations

import pytest
import pytest_asyncio

from backend.tests.postgres import pg_utils as pg
from backend.tests.postgres.pg_utils import MIGRATIONS
from backend.tests.postgres.test_report_folders_migration_pg import DROP_OWNED, _exists, _ok, _schema_sql

pytestmark = pytest.mark.asyncio

STAGES = [MIGRATIONS / f"{n}.sql" for n in
          ("add_report_checklist_catalog", "add_checklist_folder_report_links", "add_report_folders")]
MIGRATION = MIGRATIONS / "add_periodic_reports.sql"
ROLLBACK = MIGRATIONS / "rollback_add_periodic_reports.sql"
VERIFY = MIGRATIONS / "verify_add_periodic_reports.sql"
TABLES = ("periodic_reports", "periodic_report_assignees", "report_cycles", "report_cycle_assignees")
MARKER = "owner:add_periodic_reports"
OWN_SCHEMA = _schema_sql(TABLES)
UNTOUCHED_SCHEMA = _schema_sql(("report_folders", "report_folder_addresses", "buildings", "suppliers",
                                "checklist_items", "checklist_folder_type_report_types"))


async def _before_this_stage(name: str, *, stages: int = 3, building: bool = True) -> str:
    await pg.create_db(name)
    await pg.create_all(name, include_legal=True)
    await pg.execute(name, DROP_OWNED)
    await pg.execute(name, "INSERT INTO users (email, password_hash, full_name, role, is_active, email_verified,"
                           " requires_password_change, created_at)"
                           " VALUES ('u@test', 'x', 'U', 'Admin', true, true, false, now())")
    await pg.execute(name, "INSERT INTO projects (name, show_in_quotes_tab, budget_monthly, budget_annual,"
                           " is_parent_project, is_active, created_at)"
                           " VALUES ('P1', false, 0, 0, true, true, now())")
    if building:
        await pg.execute(name, "INSERT INTO buildings (name, project_id, floors_count, units_per_floor,"
                               " has_common_areas, show_in_reception_desk, created_at)"
                               " SELECT 'B1', min(id), 0, 0, false, false, now() FROM projects")
    for path in STAGES[:stages]:
        await _ok(name, path)
    return name


@pytest_asyncio.fixture
async def dbs():
    created: list[str] = []

    async def make(suffix: str, **kwargs) -> str:
        name = pg.DB_PREFIX + "preports_" + suffix
        created.append(name)
        await pg.drop_db(name)
        return await _before_this_stage(name, **kwargs)

    yield make
    for name in created:
        await pg.drop_db(name)


async def _rows(db: str):
    """A user, a folder (with its building, if any) and two report types."""
    u = await pg.query(db, "SELECT min(id) FROM users")
    p = await pg.query(db, "SELECT min(id) FROM projects")
    b = await pg.query(db, "SELECT min(id) FROM buildings")
    ft = await pg.query(db, "INSERT INTO checklist_items (checklist_type, name, created_at, created_by_user_id)"
                            f" VALUES ('folder_type', 'F', now(), {u}) RETURNING id")
    rt1, rt2 = [await pg.query(db, "INSERT INTO checklist_items (checklist_type, name, created_at,"
                                   f" created_by_user_id) VALUES ('report_type', '{n}', now(), {u}) RETURNING id")
                for n in ("R1", "R2")]
    f = await pg.query(db, "INSERT INTO report_folders (project_id, folder_type_item_id, name, created_at,"
                           f" created_by_user_id) VALUES ({p}, {ft}, 'Folder', now(), {u}) RETURNING id")
    return u, b, ft, rt1, rt2, f


async def _report(db: str, f: int, rt: int, u: int, *, building: int | None = None, extra: str = "") -> int:
    cols, vals = ("", "") if not extra else extra.split("|")
    bcol, bval = (", address_building_id", f", {building}") if building else ("", "")
    return await pg.query(db, f"INSERT INTO periodic_reports (folder_id, report_type_item_id, name, created_at,"
                              f" created_by_user_id{bcol}{cols}) VALUES ({f}, {rt}, 'Report', now(), {u}{bval}{vals})"
                              " RETURNING id")


async def test_migration_matches_models_and_is_marked(dbs):
    migrated = await dbs("migrated")
    await _ok(migrated, MIGRATION)
    for table in TABLES:
        assert await pg.query(migrated, f"SELECT obj_description('public.{table}'::regclass, 'pg_class')") == MARKER
    modelled = pg.DB_PREFIX + "preports_modelled"
    await pg.drop_db(modelled)
    await pg.create_db(modelled)
    try:
        await pg.create_all(modelled, include_legal=True)
        # the models are one stage ahead: the next migration replaces this stage's unique indexes
        await _ok(migrated, MIGRATIONS / "allow_multiple_reports_per_type.sql")
        assert await pg.query(migrated, OWN_SCHEMA) == await pg.query(modelled, OWN_SCHEMA)
    finally:
        await pg.drop_db(modelled)


async def test_creates_only_its_tables_and_changes_nothing_else(dbs):
    db = await dbs("only")
    tables_sql = "SELECT string_agg(tablename, ',' ORDER BY tablename) FROM pg_tables WHERE schemaname = 'public'"
    before = set((await pg.query(db, tables_sql)).split(","))
    untouched = await pg.query(db, UNTOUCHED_SCHEMA)
    await _ok(db, MIGRATION)
    after = set((await pg.query(db, tables_sql)).split(","))
    assert after - before == set(TABLES) and before <= after
    assert await pg.query(db, UNTOUCHED_SCHEMA) == untouched


async def test_needs_the_folders_stage_first(dbs):
    db = await dbs("nofolders", stages=2)
    run = await pg.run_sql_file(db, MIGRATION)
    assert not run.ok and "add_report_folders.sql" in run.error
    for table in TABLES:
        assert not await _exists(db, table)


@pytest.mark.parametrize("table", TABLES)
async def test_migration_refuses_unmarked_table(dbs, table):
    db = await dbs("unmarked_" + table)
    await pg.execute(db, f"CREATE TABLE {table} (id int)")
    run = await pg.run_sql_file(db, MIGRATION)
    assert not run.ok and "was not created by this migration" in run.error


async def test_migration_rerun_is_harmless(dbs):
    db = await dbs("rerun")
    await _ok(db, MIGRATION)
    schema = await pg.query(db, OWN_SCHEMA)
    await _ok(db, MIGRATION)
    assert await pg.query(db, OWN_SCHEMA) == schema


@pytest.mark.parametrize("building", [True, False])
async def test_verify_file_passes_and_leaves_nothing(dbs, building):
    db = await dbs("verify_" + ("b" if building else "nob"), building=building)
    await _ok(db, MIGRATION)
    run = await _ok(db, VERIFY)
    assert any("ALL CHECKS PASSED" in n for n in run.notices), run.notices
    assert any("SKIPPED" in n for n in run.notices) is (not building)
    for table in (*TABLES, "report_folders", "checklist_items"):
        assert await pg.query(db, f"SELECT count(*) FROM {table}") == 0


async def test_duplicates_and_building_assigned_later(dbs):
    db = await dbs("dups")
    await _ok(db, MIGRATION)
    u, b, _ft, rt1, rt2, f = await _rows(db)
    r = await _report(db, f, rt1, u)                     # created without a building
    with pytest.raises(Exception, match="ux_periodic_reports_type_no_building"):
        await _report(db, f, rt1, u)                     # one per type without a building
    await _report(db, f, rt2, u)                         # another type is fine (same name too)
    await pg.execute(db, f"UPDATE periodic_reports SET archived_at = now(), archived_by_user_id = {u},"
                         f" archive_source = 'self' WHERE id = {r}")
    with pytest.raises(Exception, match="ux_periodic_reports_type_no_building"):
        await _report(db, f, rt1, u)                     # archived rows count
    await pg.execute(db, f"UPDATE periodic_reports SET archived_at = NULL, archived_by_user_id = NULL,"
                         f" archive_source = NULL, address_building_id = {b} WHERE id = {r}")  # assigned later
    with pytest.raises(Exception, match="ux_periodic_reports_type_building"):
        await _report(db, f, rt1, u, building=b)         # a building once per type
    await _report(db, f, rt1, u)                         # the indexes allow a new one without a building


async def test_value_rules(dbs):
    db = await dbs("values")
    await _ok(db, MIGRATION)
    u, _b, ft, rt1, _rt2, f = await _rows(db)
    r = await _report(db, f, rt1, u)
    upd = f"UPDATE periodic_reports SET {{}} WHERE id = {r}"
    for sets, constraint in (
        ("name = ' '", "name_not_blank"),
        ("details = repeat('x', 5001)", "details_length"),
        ("description = repeat('x', 5001)", "description_length"),
        ("reminder_days = 181", "reminder_days_range"),
        ("reminder_days = 0", "reminder_days_range"),
        ("periodicity_value = 31, periodicity_unit = 'day'", "periodicity_value"),
        ("periodicity_value = 3", "periodicity_pair"),
        ("periodicity_value = 3, periodicity_unit = 'year'", "periodicity_unit"),
        (f"lifecycle_state = 'done', activated_at = now(), activated_by_user_id = {u}", "lifecycle_state"),
        (f"lifecycle_state = 'active', activated_at = now(), activated_by_user_id = {u}", "active_has_periodicity"),
        ("lifecycle_state = 'active', periodicity_value = 1, periodicity_unit = 'month'", "activation_state"),
        (f"activated_at = now(), activated_by_user_id = {u}", "activation_state"),
        (f"archived_at = now(), archived_by_user_id = {u}", "archive_fields"),
        (f"archived_at = now(), archived_by_user_id = {u}, archive_source = 'x'", "archive_source"),
        (f"tracking_stopped_at = now(), tracking_stopped_by_user_id = {u}", "tracking_stopped_active"),
        ("report_kind = 'folder_type'", "report_kind"),
    ):
        with pytest.raises(Exception, match=f"ck_periodic_reports_{constraint}"):
            await pg.execute(db, upd.format(sets))
    with pytest.raises(Exception, match="fk_periodic_reports_type"):
        await _report(db, f, ft, u)                      # a folder type is not a report type
    for value, unit in ((1, "day"), (30, "week"), (30, "month")):
        await pg.execute(db, upd.format(f"lifecycle_state = 'active', periodicity_value = {value},"
                                        f" periodicity_unit = '{unit}', activated_at = now(),"
                                        f" activated_by_user_id = {u}, reminder_days = 180"))
    await pg.execute(db, upd.format(f"tracking_stopped_at = now(), tracking_stopped_by_user_id = {u}"))
    with pytest.raises(Exception, match="ck_periodic_reports_inactive_no_periodicity"):
        await pg.execute(db, upd.format("lifecycle_state = 'inactive', tracking_stopped_at = NULL,"
                                        " tracking_stopped_by_user_id = NULL"))
    await pg.execute(db, upd.format("lifecycle_state = 'inactive', periodicity_value = NULL, periodicity_unit = NULL,"
                                    " tracking_stopped_at = NULL, tracking_stopped_by_user_id = NULL"))


async def test_cycle_rules_and_delete_behaviour(dbs):
    db = await dbs("cycles")
    await _ok(db, MIGRATION)
    u, _b, _ft, rt1, rt2, f = await _rows(db)
    r = await _report(db, f, rt1, u)
    ins = ("INSERT INTO report_cycles (report_id, cycle_no, start_date, end_date, periodicity_value,"
           " periodicity_unit, supplier_id, created_at, created_by_user_id) VALUES ({}, now(), %d)" % u)
    c = await pg.query(db, ins.format(f"{r}, 1, '2026-01-31', '2026-02-28', 1, 'month', NULL") + " RETURNING id")
    await pg.execute(db, "INSERT INTO report_cycle_assignees (cycle_id, user_id, created_at, created_by_user_id)"
                         f" VALUES ({c}, {u}, now(), {u})")
    for values, constraint in (
        (f"{r}, 1, NULL, NULL, NULL, NULL, NULL", "uq_report_cycles_report_no"),
        (f"{r}, 0, NULL, NULL, NULL, NULL, NULL", "ck_report_cycles_cycle_no_positive"),
        (f"{r}, 2, '2026-03-01', '2026-02-01', NULL, NULL, NULL", "ck_report_cycles_dates_order"),
        (f"{r}, 2, NULL, NULL, 1, 'week', NULL", "ck_report_cycles_periodic_has_start"),
        (f"{r}, 2, '2026-01-01', NULL, 31, 'day', NULL", "ck_report_cycles_periodicity_value"),
        (f"{r}, 2, '2026-01-01', NULL, 1, NULL, NULL", "ck_report_cycles_periodicity_pair"),
        (f"{r}, 2, NULL, NULL, NULL, NULL, -1", "report_cycles_supplier_id_fkey"),
    ):
        with pytest.raises(Exception, match=constraint):
            await pg.execute(db, ins.format(values))
    for sql in (f"DELETE FROM periodic_reports WHERE id = {r}", f"DELETE FROM report_folders WHERE id = {f}"):
        with pytest.raises(Exception, match="foreign key"):
            await pg.execute(db, sql)
    # A preparation report (no cycles) is deleted with its assignee rows.
    r2 = await _report(db, f, rt2, u)
    await pg.execute(db, "INSERT INTO periodic_report_assignees (report_id, user_id, created_at, created_by_user_id)"
                         f" VALUES ({r2}, {u}, now(), {u})")
    await pg.execute(db, f"DELETE FROM periodic_reports WHERE id = {r2}")
    assert await pg.query(db, f"SELECT count(*) FROM periodic_report_assignees WHERE report_id = {r2}") == 0
    await _report(db, f, rt2, u)                         # and can be created again


async def test_rollback_drops_only_its_tables(dbs):
    db = await dbs("rollback")
    untouched = await pg.query(db, UNTOUCHED_SCHEMA)
    await _ok(db, MIGRATION)
    await _ok(db, ROLLBACK)
    for table in TABLES:
        assert not await _exists(db, table)
    assert await pg.query(db, UNTOUCHED_SCHEMA) == untouched
    await _ok(db, MIGRATION)


async def test_rollback_refuses_with_rows(dbs):
    db = await dbs("rb_rows")
    await _ok(db, MIGRATION)
    u, _b, _ft, rt1, _rt2, f = await _rows(db)
    await _report(db, f, rt1, u)
    run = await pg.run_sql_file(db, ROLLBACK)
    assert not run.ok and "holds 1 row" in run.error
    for table in TABLES:
        assert await _exists(db, table)


async def test_rollback_refuses_unmarked_table(dbs):
    db = await dbs("rb_unmarked")
    await _ok(db, MIGRATION)
    await pg.execute(db, "COMMENT ON TABLE report_cycles IS NULL")
    run = await pg.run_sql_file(db, ROLLBACK)
    assert not run.ok and "has no migration marker" in run.error


async def test_folders_rollback_waits_for_this_stage(dbs):
    db = await dbs("order")
    await _ok(db, MIGRATION)
    run = await pg.run_sql_file(db, MIGRATIONS / "rollback_add_report_folders.sql")
    assert not run.ok and "roll back those stages first" in run.error
