"""add_checklist_folder_report_links.sql, its rollback and verify file on a real
PostgreSQL (TEST_POSTGRES_URL only; every test uses its own throw-away database).

- after the stage-1 catalog migration, this one builds exactly the schema the models
  declare, marked for the rollback; it refuses a table it did not create and needs
  the catalog first;
- the verify file passes and leaves no rows;
- the DB refuses links whose sides are not a folder type and a report type,
  duplicates, deletes of linked items and type changes of linked items;
- the rollback refuses with rows and drops only its own objects.
"""
from __future__ import annotations

import pytest
import pytest_asyncio

from backend.tests.postgres import pg_utils as pg
from backend.tests.postgres.pg_utils import MIGRATIONS

pytestmark = pytest.mark.asyncio

CATALOG = MIGRATIONS / "add_report_checklist_catalog.sql"
MIGRATION = MIGRATIONS / "add_checklist_folder_report_links.sql"
ROLLBACK = MIGRATIONS / "rollback_add_checklist_folder_report_links.sql"
VERIFY = MIGRATIONS / "verify_add_checklist_folder_report_links.sql"
TABLE = "checklist_folder_type_report_types"
MARKER = "owner:add_checklist_folder_report_links"

_SCHEMA_SQL = """
SELECT string_agg(item, E'\n' ORDER BY item) FROM (
    SELECT 'col ' || table_name || '.' || column_name || ' ' || data_type
           || coalesce('(' || character_maximum_length || ')', '') || ' null=' || is_nullable
           || ' default=' || coalesce(column_default, '-') AS item
      FROM information_schema.columns
     WHERE table_name IN ('checklist_items', 'checklist_folder_type_report_types')
    UNION ALL
    SELECT 'con ' || conrelid::regclass::text || ' ' || contype::text || ' '
           || regexp_replace(pg_get_constraintdef(oid), '\\s+', ' ', 'g')
      FROM pg_constraint
     WHERE conrelid IN ('checklist_items'::regclass, 'checklist_folder_type_report_types'::regclass)
    UNION ALL
    SELECT 'idx ' || regexp_replace(pg_get_indexdef(indexrelid), ' ON public\\.', ' ON ')
      FROM pg_index
     WHERE indrelid IN ('checklist_items'::regclass, 'checklist_folder_type_report_types'::regclass)
       AND NOT indisprimary
) s
"""


async def _catalog_only(name: str, *, with_catalog: bool = True) -> str:
    """Today's schema (stage 1 applied by its migration), without this stage."""
    await pg.create_db(name)
    await pg.create_all(name, include_legal=True)
    await pg.execute(name, "DROP TABLE report_cycle_assignees; DROP TABLE report_cycles; DROP TABLE periodic_report_assignees; DROP TABLE periodic_reports;"  # later stages
                           " DROP TABLE report_folder_addresses; DROP TABLE report_folders;"
                           f" DROP TABLE {TABLE}; DROP TABLE checklist_item_default_assignees; DROP TABLE checklist_items;")
    await pg.execute(name, "INSERT INTO users (email, password_hash, full_name, role, is_active, email_verified, requires_password_change, created_at)"
                           " VALUES ('u@test', 'x', 'U', 'Admin', true, true, false, now())")
    if with_catalog:
        await _ok(name, CATALOG)
    return name


@pytest_asyncio.fixture
async def dbs():
    created: list[str] = []

    async def make(suffix: str, **kwargs) -> str:
        name = pg.DB_PREFIX + "cflinks_" + suffix
        created.append(name)
        return await _catalog_only(name, **kwargs)

    yield make
    for name in created:
        await pg.drop_db(name)


async def _ok(db: str, path) -> pg.SqlRun:
    run = await pg.run_sql_file(db, path)
    assert run.ok, f"{path.name}: {run.error}"
    return run


async def _exists(db: str, table: str) -> bool:
    return await pg.query(db, f"SELECT to_regclass('public.{table}') IS NOT NULL")


async def _items(db: str) -> tuple[int, int, int, int]:
    """A user, two folder types and a report type."""
    u = await pg.query(db, "SELECT min(id) FROM users")
    ids = []
    for kind, name in (("folder_type", "F1"), ("folder_type", "F2"), ("report_type", "R1")):
        ids.append(await pg.query(db, f"INSERT INTO checklist_items (checklist_type, name, created_at, created_by_user_id)"
                                      f" VALUES ('{kind}', '{name}', now(), {u}) RETURNING id"))
    return u, *ids


async def _link(db: str, folder: int, report: int, u: int) -> None:
    await pg.execute(db, f"INSERT INTO {TABLE} (folder_type_item_id, report_type_item_id, created_at, created_by_user_id)"
                         f" VALUES ({folder}, {report}, now(), {u})")


async def test_migration_matches_models_and_is_marked(dbs):
    migrated = await dbs("migrated")
    await _ok(migrated, MIGRATION)
    await _ok(migrated, MIGRATIONS / "checklist_reminder_days_limit.sql")  # the models hold its constraint
    assert await pg.query(migrated, f"SELECT obj_description('public.{TABLE}'::regclass, 'pg_class')") == MARKER

    modelled = pg.DB_PREFIX + "cflinks_modelled"
    await pg.create_db(modelled)
    try:
        await pg.create_all(modelled, include_legal=True)
        assert await pg.query(migrated, _SCHEMA_SQL) == await pg.query(modelled, _SCHEMA_SQL)
    finally:
        await pg.drop_db(modelled)


async def test_needs_the_catalog_first(dbs):
    db = await dbs("nocatalog", with_catalog=False)
    run = await pg.run_sql_file(db, MIGRATION)
    assert not run.ok and "run that first" in run.error
    assert not await _exists(db, TABLE)


async def test_migration_refuses_unmarked_table(dbs):
    db = await dbs("unmarked")
    await pg.execute(db, f"CREATE TABLE {TABLE} (id int)")  # new code started first
    run = await pg.run_sql_file(db, MIGRATION)
    assert not run.ok and "was not created by this migration" in run.error


async def test_migration_rerun_is_harmless(dbs):
    db = await dbs("rerun")
    await _ok(db, MIGRATION)
    schema = await pg.query(db, _SCHEMA_SQL)
    await _ok(db, MIGRATION)
    assert await pg.query(db, _SCHEMA_SQL) == schema


async def test_verify_file_passes_and_leaves_nothing(dbs):
    db = await dbs("verify")
    await _ok(db, MIGRATION)
    run = await _ok(db, VERIFY)
    assert any("ALL CHECKS PASSED" in n for n in run.notices), run.notices
    assert await pg.query(db, f"SELECT count(*) FROM {TABLE}") == 0
    assert await pg.query(db, "SELECT count(*) FROM checklist_items") == 0


async def test_db_rules(dbs):
    db = await dbs("rules")
    await _ok(db, MIGRATION)
    u, f1, f2, r1 = await _items(db)
    await _link(db, f1, r1, u)
    await _link(db, f2, r1, u)  # many-to-many

    with pytest.raises(Exception, match="duplicate key"):
        await _link(db, f1, r1, u)
    with pytest.raises(Exception, match="fk_cftrt"):
        await _link(db, r1, f1, u)  # swapped sides
    with pytest.raises(Exception, match="fk_cftrt"):
        await _link(db, f1, f2, u)  # folder to folder
    with pytest.raises(Exception, match="foreign key"):
        await pg.execute(db, f"UPDATE checklist_items SET checklist_type = 'folder_type' WHERE id = {r1}")
    with pytest.raises(Exception, match="foreign key"):
        await pg.execute(db, f"DELETE FROM checklist_items WHERE id = {f1}")

    await pg.execute(db, f"UPDATE checklist_items SET archived_at = now(), archived_by_user_id = {u} WHERE id = {r1}")
    assert await pg.query(db, f"SELECT count(*) FROM {TABLE}") == 2  # links kept on archive


async def test_rollback_drops_only_its_objects(dbs):
    db = await dbs("rollback")
    await _ok(db, MIGRATION)
    await _ok(db, ROLLBACK)
    assert not await _exists(db, TABLE)
    assert not await pg.query(db, "SELECT count(*) FROM pg_constraint WHERE conname = 'uq_checklist_items_id_type'")
    assert await _exists(db, "checklist_items")
    await _ok(db, MIGRATION)  # and the migration can run again afterwards


async def test_rollback_refuses_with_rows(dbs):
    db = await dbs("rb_rows")
    await _ok(db, MIGRATION)
    u, f1, _f2, r1 = await _items(db)
    await _link(db, f1, r1, u)
    run = await pg.run_sql_file(db, ROLLBACK)
    assert not run.ok and "holds 1 row" in run.error
    assert await _exists(db, TABLE)


async def test_catalog_rollback_waits_for_this_stage(dbs):
    db = await dbs("order")
    await _ok(db, MIGRATION)
    run = await pg.run_sql_file(db, MIGRATIONS / "rollback_add_report_checklist_catalog.sql")
    assert not run.ok and "roll back those stages first" in run.error
