"""add_report_folders.sql, its rollback and verify file on a real PostgreSQL
(TEST_POSTGRES_URL only; every test uses its own throw-away database).

- after the two checklist migrations, this one builds exactly the schema the models
  declare, marked for the rollback; it creates only report_folders and
  report_folder_addresses and leaves buildings and the catalog tables unchanged;
- it refuses a table it did not create and needs the catalog stages first;
- the verify file passes (with and without a building) and leaves no rows;
- the database refuses a blank name, a half archive pair, a folder whose type is not
  a folder type, a duplicate building link, unknown projects / buildings, deletes of
  used rows, and a type change of a used folder type; there is no sort_order;
- the rollback refuses with rows and drops only its own tables; the stage-2 rollback
  waits for this one.
"""
from __future__ import annotations

import pytest
import pytest_asyncio

from backend.tests.postgres import pg_utils as pg
from backend.tests.postgres.pg_utils import MIGRATIONS

pytestmark = pytest.mark.asyncio

CATALOG = MIGRATIONS / "add_report_checklist_catalog.sql"
LINKS = MIGRATIONS / "add_checklist_folder_report_links.sql"
MIGRATION = MIGRATIONS / "add_report_folders.sql"
ROLLBACK = MIGRATIONS / "rollback_add_report_folders.sql"
VERIFY = MIGRATIONS / "verify_add_report_folders.sql"
TABLES = ("report_folders", "report_folder_addresses")
MARKER = "owner:add_report_folders"
DROP_OWNED = ("DROP TABLE report_cycle_assignees; DROP TABLE report_cycles; DROP TABLE periodic_report_assignees; DROP TABLE periodic_reports;"
              " DROP TABLE report_folder_addresses; DROP TABLE report_folders;"
              " DROP TABLE checklist_folder_type_report_types;"
              " DROP TABLE checklist_item_default_assignees; DROP TABLE checklist_items;")


def _schema_sql(tables: tuple[str, ...]) -> str:
    """Columns, constraints and indexes of the given tables, in a comparable text form."""
    names = ", ".join(f"'{t}'" for t in tables)
    regs = ", ".join(f"'{t}'::regclass" for t in tables)
    return f"""
SELECT string_agg(item, E'\\n' ORDER BY item) FROM (
    SELECT 'col ' || table_name || '.' || column_name || ' ' || data_type
           || coalesce('(' || character_maximum_length || ')', '') || ' null=' || is_nullable
           || ' default=' || coalesce(column_default, '-') AS item
      FROM information_schema.columns
     WHERE table_schema = 'public' AND table_name IN ({names})
    UNION ALL
    SELECT 'con ' || conrelid::regclass::text || ' ' || contype::text || ' '
           || regexp_replace(pg_get_constraintdef(oid), '\\s+', ' ', 'g')
      FROM pg_constraint
     WHERE conrelid IN ({regs})
    UNION ALL
    SELECT 'idx ' || regexp_replace(pg_get_indexdef(indexrelid), ' ON public\\.', ' ON ')
      FROM pg_index
     WHERE indrelid IN ({regs})
       AND NOT indisprimary
) s
"""


OWN_SCHEMA = _schema_sql(TABLES)
# Existing tables this migration must not change.
UNTOUCHED_SCHEMA = _schema_sql(("buildings", "projects", "checklist_items",
                                "checklist_item_default_assignees", "checklist_folder_type_report_types"))


async def _before_this_stage(name: str, *, stages: int = 2, building: bool = True) -> str:
    """Today's schema with the checklist stages applied by their migrations, without this one."""
    await pg.create_db(name)
    await pg.create_all(name, include_legal=True)
    await pg.execute(name, DROP_OWNED)
    await pg.execute(name, "INSERT INTO users (email, password_hash, full_name, role, is_active, email_verified,"
                           " requires_password_change, created_at)"
                           " VALUES ('u@test', 'x', 'U', 'Admin', true, true, false, now())")
    await pg.execute(name, "INSERT INTO projects (name, show_in_quotes_tab, budget_monthly, budget_annual,"
                           " is_parent_project, is_active, created_at)"
                           " VALUES ('P1', false, 0, 0, false, true, now())")
    if building:
        await pg.execute(name, "INSERT INTO buildings (name, project_id, floors_count, units_per_floor,"
                               " has_common_areas, show_in_reception_desk, created_at)"
                               " SELECT 'B1', min(id), 0, 0, false, false, now() FROM projects")
    for path in (CATALOG, LINKS)[:stages]:
        await _ok(name, path)
    return name


@pytest_asyncio.fixture
async def dbs():
    created: list[str] = []

    async def make(suffix: str, **kwargs) -> str:
        name = pg.DB_PREFIX + "rfolders_" + suffix
        created.append(name)
        await pg.drop_db(name)
        return await _before_this_stage(name, **kwargs)

    yield make
    for name in created:
        await pg.drop_db(name)


async def _ok(db: str, path) -> pg.SqlRun:
    run = await pg.run_sql_file(db, path)
    assert run.ok, f"{path.name}: {run.error}"
    return run


async def _exists(db: str, table: str) -> bool:
    return await pg.query(db, f"SELECT to_regclass('public.{table}') IS NOT NULL")


async def _base_rows(db: str) -> tuple[int, int, int, int, int]:
    """A user, the project, its building, a folder type and a report type."""
    u = await pg.query(db, "SELECT min(id) FROM users")
    p = await pg.query(db, "SELECT min(id) FROM projects")
    b = await pg.query(db, "SELECT min(id) FROM buildings")
    ft = await pg.query(db, "INSERT INTO checklist_items (checklist_type, name, created_at, created_by_user_id)"
                            f" VALUES ('folder_type', 'F', now(), {u}) RETURNING id")
    rt = await pg.query(db, "INSERT INTO checklist_items (checklist_type, name, created_at, created_by_user_id)"
                            f" VALUES ('report_type', 'R', now(), {u}) RETURNING id")
    return u, p, b, ft, rt


async def _folder(db: str, p: int, type_id: int, u: int, name: str = "Folder", extra: str = "") -> int:
    cols, vals = ("", "") if not extra else extra.split("|")
    return await pg.query(db, f"INSERT INTO report_folders (project_id, folder_type_item_id, name, created_at,"
                              f" created_by_user_id{cols}) VALUES ({p}, {type_id}, '{name}', now(), {u}{vals})"
                              " RETURNING id")


async def _link(db: str, folder: int, building: int, u: int) -> None:
    await pg.execute(db, "INSERT INTO report_folder_addresses (folder_id, building_id, created_at, created_by_user_id)"
                         f" VALUES ({folder}, {building}, now(), {u})")


async def test_migration_matches_models_and_is_marked(dbs):
    migrated = await dbs("migrated")
    await _ok(migrated, MIGRATION)
    for table in TABLES:
        assert await pg.query(migrated, f"SELECT obj_description('public.{table}'::regclass, 'pg_class')") == MARKER

    modelled = pg.DB_PREFIX + "rfolders_modelled"
    await pg.drop_db(modelled)
    await pg.create_db(modelled)
    try:
        await pg.create_all(modelled, include_legal=True)
        assert await pg.query(migrated, OWN_SCHEMA) == await pg.query(modelled, OWN_SCHEMA)
    finally:
        await pg.drop_db(modelled)


async def test_creates_only_its_two_tables_and_changes_nothing_else(dbs):
    db = await dbs("only")
    tables_sql = "SELECT string_agg(tablename, ',' ORDER BY tablename) FROM pg_tables WHERE schemaname = 'public'"
    tables_before = (await pg.query(db, tables_sql)).split(",")
    untouched_before = await pg.query(db, UNTOUCHED_SCHEMA)
    buildings_before = await pg.query(db, "SELECT string_agg(row_to_json(b)::text, ',') FROM buildings b")

    await _ok(db, MIGRATION)

    tables_after = (await pg.query(db, tables_sql)).split(",")
    assert sorted(set(tables_after) - set(tables_before)) == sorted(TABLES)
    assert set(tables_before) <= set(tables_after)
    assert await pg.query(db, UNTOUCHED_SCHEMA) == untouched_before
    assert await pg.query(db, "SELECT string_agg(row_to_json(b)::text, ',') FROM buildings b") == buildings_before


async def test_needs_the_catalog_stages_first(dbs):
    no_catalog = await dbs("nocatalog", stages=0)
    run = await pg.run_sql_file(no_catalog, MIGRATION)
    assert not run.ok and "add_report_checklist_catalog.sql" in run.error

    no_links = await dbs("nolinks", stages=1)
    run = await pg.run_sql_file(no_links, MIGRATION)
    assert not run.ok and "add_checklist_folder_report_links.sql" in run.error
    for db in (no_catalog, no_links):
        for table in TABLES:
            assert not await _exists(db, table)


@pytest.mark.parametrize("table", TABLES)
async def test_migration_refuses_unmarked_table(dbs, table):
    db = await dbs("unmarked_" + table)
    await pg.execute(db, f"CREATE TABLE {table} (id int)")  # new code started first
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
    for table in (*TABLES, "checklist_items"):
        assert await pg.query(db, f"SELECT count(*) FROM {table}") == 0


async def test_no_sort_order_column(dbs):
    db = await dbs("nosort")
    await _ok(db, MIGRATION)
    assert not await pg.query(db, "SELECT count(*) FROM information_schema.columns WHERE table_schema = 'public'"
                                  " AND table_name IN ('report_folders', 'report_folder_addresses')"
                                  " AND column_name = 'sort_order'")


async def test_db_rules(dbs):
    db = await dbs("rules")
    await _ok(db, MIGRATION)
    u, p, b, ft, rt = await _base_rows(db)
    f = await _folder(db, p, ft, u)
    assert await pg.query(db, f"SELECT type_kind FROM report_folders WHERE id = {f}") == "folder_type"
    await _link(db, f, b, u)

    with pytest.raises(Exception, match="ck_report_folders_name_not_blank"):
        await _folder(db, p, ft, u, name="   ")
    with pytest.raises(Exception, match="ck_report_folders_archive_pair"):
        await pg.execute(db, f"UPDATE report_folders SET archived_at = now() WHERE id = {f}")
    with pytest.raises(Exception, match="fk_report_folders_type"):
        await _folder(db, p, rt, u, name="wrong type")
    with pytest.raises(Exception, match="ck_report_folders_type_kind"):
        await _folder(db, p, rt, u, name="wrong kind", extra=", type_kind|, 'report_type'")
    with pytest.raises(Exception, match="foreign key"):
        await _folder(db, -1, ft, u, name="no project")
    with pytest.raises(Exception, match="duplicate key"):
        await _link(db, f, b, u)
    with pytest.raises(Exception, match="foreign key"):
        await _link(db, f, -1, u)
    with pytest.raises(Exception, match="foreign key"):
        await pg.execute(db, f"UPDATE checklist_items SET checklist_type = 'report_type' WHERE id = {ft}")
    for sql in (f"DELETE FROM checklist_items WHERE id = {ft}",
                f"DELETE FROM report_folders WHERE id = {f}",
                f"DELETE FROM buildings WHERE id = {b}",
                f"DELETE FROM projects WHERE id = {p}"):
        with pytest.raises(Exception, match="foreign key"):
            await pg.execute(db, sql)

    # Archive and restore; removing a building link deletes only the link.
    await pg.execute(db, f"UPDATE report_folders SET archived_at = now(), archived_by_user_id = {u} WHERE id = {f}")
    await pg.execute(db, f"UPDATE report_folders SET archived_at = NULL, archived_by_user_id = NULL WHERE id = {f}")
    await pg.execute(db, f"DELETE FROM report_folder_addresses WHERE folder_id = {f} AND building_id = {b}")
    assert await pg.query(db, f"SELECT count(*) FROM report_folders WHERE id = {f}") == 1
    assert await pg.query(db, f"SELECT count(*) FROM buildings WHERE id = {b}") == 1

    # Same name twice in a project is allowed by the DB (the duplicate rule is the service's).
    await _folder(db, p, ft, u)


async def test_all_foreign_keys_restrict(dbs):
    db = await dbs("restrict")
    await _ok(db, MIGRATION)
    rules = await pg.query(db, "SELECT string_agg(DISTINCT confdeltype::text, ',') FROM pg_constraint"
                               " WHERE contype = 'f' AND conrelid IN ('report_folders'::regclass,"
                               " 'report_folder_addresses'::regclass)")
    assert rules == "r"


async def test_rollback_drops_only_its_tables(dbs):
    db = await dbs("rollback")
    untouched = await pg.query(db, UNTOUCHED_SCHEMA)
    await _ok(db, MIGRATION)
    await _ok(db, ROLLBACK)
    for table in TABLES:
        assert not await _exists(db, table)
    assert await pg.query(db, UNTOUCHED_SCHEMA) == untouched
    await _ok(db, MIGRATION)  # and the migration can run again afterwards


@pytest.mark.parametrize("with_link", [False, True])
async def test_rollback_refuses_with_rows(dbs, with_link):
    db = await dbs("rb_rows_" + ("link" if with_link else "folder"))
    await _ok(db, MIGRATION)
    u, p, b, ft, _rt = await _base_rows(db)
    f = await _folder(db, p, ft, u)
    if with_link:
        await _link(db, f, b, u)
    run = await pg.run_sql_file(db, ROLLBACK)
    assert not run.ok and "holds 1 row" in run.error
    for table in TABLES:
        assert await _exists(db, table)


async def test_rollback_refuses_unmarked_table(dbs):
    db = await dbs("rb_unmarked")
    await _ok(db, MIGRATION)
    await pg.execute(db, "COMMENT ON TABLE report_folders IS NULL")
    run = await pg.run_sql_file(db, ROLLBACK)
    assert not run.ok and "has no migration marker" in run.error
    assert await _exists(db, "report_folder_addresses")


async def test_links_rollback_waits_for_this_stage(dbs):
    db = await dbs("order")
    await _ok(db, MIGRATION)
    run = await pg.run_sql_file(db, MIGRATIONS / "rollback_add_checklist_folder_report_links.sql")
    assert not run.ok and "roll back those stages first" in run.error
