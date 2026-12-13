"""add_report_checklist_catalog.sql, its rollback and verify file on a real PostgreSQL
(TEST_POSTGRES_URL only; every test uses its own throw-away database).

- the migration builds exactly the schema the models declare (columns, constraints,
  indexes), marked for the rollback; it refuses tables it did not create;
- the verify file passes and leaves no rows;
- the DB enforces decision 19 (defaults only on report_type), unique normalized
  names per type (archived included) and RESTRICT deletes;
- the rollback refuses with rows or dependants, and drops only its own tables.
"""
from __future__ import annotations

import pytest
import pytest_asyncio

from backend.tests.postgres import pg_utils as pg
from backend.tests.postgres.pg_utils import MIGRATIONS

pytestmark = pytest.mark.asyncio

MIGRATION = MIGRATIONS / "add_report_checklist_catalog.sql"
ROLLBACK = MIGRATIONS / "rollback_add_report_checklist_catalog.sql"
VERIFY = MIGRATIONS / "verify_add_report_checklist_catalog.sql"
TABLES = ("checklist_items", "checklist_item_default_assignees")
MARKER = "owner:add_report_checklist_catalog"
# What add_checklist_folder_report_links.sql and add_report_folders.sql add on top of this stage (the models
# declare it too): removed so create_all matches this stage alone.
DROP_LATER_STAGE = ("DROP TABLE report_cycle_assignees; DROP TABLE report_cycles; DROP TABLE periodic_report_assignees; DROP TABLE periodic_reports;"
                    " DROP TABLE report_folder_addresses; DROP TABLE report_folders;"
                    " DROP TABLE checklist_folder_type_report_types;"
                    " ALTER TABLE checklist_items DROP CONSTRAINT uq_checklist_items_id_type;"
                    # checklist_reminder_days_limit.sql: back to this stage's constraint
                    " ALTER TABLE checklist_items DROP CONSTRAINT ck_checklist_items_reminder_days_range;"
                    " ALTER TABLE checklist_items ADD CONSTRAINT ck_checklist_items_reminder_days_positive"
                    " CHECK (default_reminder_days IS NULL OR default_reminder_days > 0);")

# Columns, constraints and indexes of the two tables, in a comparable text form.
_SCHEMA_SQL = """
SELECT string_agg(item, E'\n' ORDER BY item) FROM (
    SELECT 'col ' || table_name || '.' || column_name || ' ' || data_type
           || coalesce('(' || character_maximum_length || ')', '') || ' null=' || is_nullable
           || ' default=' || coalesce(column_default, '-') AS item
      FROM information_schema.columns WHERE table_name IN ('checklist_items', 'checklist_item_default_assignees')
    UNION ALL
    SELECT 'con ' || conrelid::regclass::text || ' ' || contype::text || ' '
           || regexp_replace(pg_get_constraintdef(oid), '\\s+', ' ', 'g')
      FROM pg_constraint
     WHERE conrelid IN ('checklist_items'::regclass, 'checklist_item_default_assignees'::regclass)
    UNION ALL
    SELECT 'idx ' || regexp_replace(pg_get_indexdef(indexrelid), ' ON public\\.', ' ON ')
      FROM pg_index
     WHERE indrelid IN ('checklist_items'::regclass, 'checklist_item_default_assignees'::regclass)
       AND NOT indisprimary
) s
"""


async def _without_catalog(name: str) -> str:
    """Today's schema: everything the models declare except the two new tables."""
    await pg.create_db(name)
    await pg.create_all(name, include_legal=True)
    await pg.execute(name, f"{DROP_LATER_STAGE} DROP TABLE checklist_item_default_assignees; DROP TABLE checklist_items;")
    await pg.execute(name, "INSERT INTO users (email, password_hash, full_name, role, is_active, email_verified, requires_password_change, created_at)"
                           " VALUES ('u@test', 'x', 'U', 'Admin', true, true, false, now())")
    return name


@pytest_asyncio.fixture
async def dbs():
    created: list[str] = []

    async def make(suffix: str) -> str:
        name = pg.DB_PREFIX + "catalog_" + suffix
        created.append(name)
        return await _without_catalog(name)

    yield make
    for name in created:
        await pg.drop_db(name)


async def _ok(db: str, path) -> pg.SqlRun:
    run = await pg.run_sql_file(db, path)
    assert run.ok, f"{path.name}: {run.error}"
    return run


async def _exists(db: str, table: str) -> bool:
    return await pg.query(db, f"SELECT to_regclass('public.{table}') IS NOT NULL")


async def _user_id(db: str) -> int:
    return await pg.query(db, "SELECT min(id) FROM users")


async def _insert(db: str, sql_values: str) -> None:
    await pg.execute(db, "INSERT INTO checklist_items (checklist_type, name, default_primary_assignee_id, "
                         "default_reminder_days, created_at, created_by_user_id) VALUES " + sql_values)


async def test_migration_matches_models_and_is_marked(dbs):
    migrated = await dbs("migrated")
    await _ok(migrated, MIGRATION)
    for table in TABLES:
        assert await pg.query(migrated, f"SELECT obj_description('public.{table}'::regclass, 'pg_class')") == MARKER

    modelled = pg.DB_PREFIX + "catalog_modelled"
    await pg.create_db(modelled)
    try:
        await pg.create_all(modelled, include_legal=True)
        await pg.execute(modelled, DROP_LATER_STAGE)
        assert await pg.query(migrated, _SCHEMA_SQL) == await pg.query(modelled, _SCHEMA_SQL)
    finally:
        await pg.drop_db(modelled)


async def test_no_process_key_and_no_type_list_in_db(dbs):
    db = await dbs("shape")
    await _ok(db, MIGRATION)
    assert not await pg.query(db, "SELECT count(*) FROM information_schema.columns "
                                  "WHERE table_name = 'checklist_items' AND column_name = 'process_key'")
    u = await _user_id(db)
    await _insert(db, f"('a_future_type', 'x', NULL, NULL, now(), {u})")  # types live in code


async def test_verify_file_passes_and_leaves_nothing(dbs):
    db = await dbs("verify")
    await _ok(db, MIGRATION)
    run = await _ok(db, VERIFY)
    assert any("ALL CHECKS PASSED" in n for n in run.notices), run.notices
    assert await pg.query(db, "SELECT count(*) FROM checklist_items") == 0


async def test_db_rules(dbs):
    db = await dbs("rules")
    await _ok(db, MIGRATION)
    u = await _user_id(db)
    await _insert(db, f"('report_type', 'Gas', {u}, 30, now(), {u})")
    await _insert(db, f"('folder_type', 'Gas', NULL, NULL, now(), {u})")  # same name, other type

    with pytest.raises(Exception, match="ck_checklist_items_defaults_type"):
        await _insert(db, f"('folder_type', 'Lift', NULL, 5, now(), {u})")
    with pytest.raises(Exception, match="ck_checklist_items_reminder_days_positive"):
        await _insert(db, f"('report_type', 'Zero', NULL, 0, now(), {u})")
    with pytest.raises(Exception, match="ux_checklist_items_type_name_norm"):
        await _insert(db, f"('report_type', '  gas  ', NULL, NULL, now(), {u})")
    await pg.execute(db, f"UPDATE checklist_items SET archived_at = now(), archived_by_user_id = {u} WHERE name = 'Gas'")
    with pytest.raises(Exception, match="ux_checklist_items_type_name_norm"):
        await _insert(db, f"('report_type', 'GAS', NULL, NULL, now(), {u})")  # archived still counts
    with pytest.raises(Exception, match="ck_checklist_items_archive_pair"):
        await pg.execute(db, "UPDATE checklist_items SET archived_by_user_id = NULL WHERE checklist_type = 'report_type'")

    item = await pg.query(db, "SELECT id FROM checklist_items WHERE checklist_type = 'report_type'")
    await pg.execute(db, f"INSERT INTO checklist_item_default_assignees (item_id, user_id, created_at, created_by_user_id)"
                         f" VALUES ({item}, {u}, now(), {u})")
    with pytest.raises(Exception, match="foreign key"):
        await pg.execute(db, f"DELETE FROM checklist_items WHERE id = {item}")
    with pytest.raises(Exception, match="foreign key"):
        await pg.execute(db, f"DELETE FROM users WHERE id = {u}")


async def test_migration_refuses_unmarked_tables(dbs):
    db = await dbs("unmarked")
    await pg.create_all(db, include_legal=True)  # new code started first: create_all made the tables
    run = await pg.run_sql_file(db, MIGRATION)
    assert not run.ok and "was not created by this migration" in run.error
    assert await pg.query(db, "SELECT obj_description('public.checklist_items'::regclass, 'pg_class')") is None


async def test_migration_rerun_is_harmless(dbs):
    db = await dbs("rerun")
    await _ok(db, MIGRATION)
    schema = await pg.query(db, _SCHEMA_SQL)
    await _ok(db, MIGRATION)
    assert await pg.query(db, _SCHEMA_SQL) == schema


async def test_rollback_drops_only_its_tables_and_grants(dbs):
    db = await dbs("rollback")
    await _ok(db, MIGRATION)
    u = await _user_id(db)
    await pg.execute(db, f"INSERT INTO iam_resource_policies (user_id, resource_type, resource_id, action, effect, created_at, updated_at)"
                         f" VALUES ({u}, 'checklists_reports', '*', 'update', 'allow', now(), now()),"
                         f"        ({u}, 'project', '*', 'read', 'allow', now(), now())")
    await _ok(db, ROLLBACK)
    for table in TABLES:
        assert not await _exists(db, table)
    assert await pg.query(db, "SELECT count(*) FROM iam_resource_policies WHERE resource_type = 'checklists_reports'") == 0
    assert await pg.query(db, "SELECT count(*) FROM iam_resource_policies WHERE resource_type = 'project'") == 1
    await _ok(db, MIGRATION)  # and the migration can run again afterwards


async def test_rollback_refuses_with_rows(dbs):
    db = await dbs("rb_rows")
    await _ok(db, MIGRATION)
    u = await _user_id(db)
    await _insert(db, f"('folder_type', 'Lift', NULL, NULL, now(), {u})")
    run = await pg.run_sql_file(db, ROLLBACK)
    assert not run.ok and "holds 1 row" in run.error
    assert await _exists(db, "checklist_items")


async def test_rollback_refuses_with_dependants(dbs):
    db = await dbs("rb_deps")
    await _ok(db, MIGRATION)
    await pg.execute(db, "CREATE TABLE later_stage (id serial PRIMARY KEY, item_id int REFERENCES checklist_items(id))")
    run = await pg.run_sql_file(db, ROLLBACK)
    assert not run.ok and "roll back those stages first" in run.error
    assert await _exists(db, "checklist_items")


async def test_rollback_refuses_unmarked_tables(dbs):
    db = await dbs("rb_unmarked")
    await pg.create_all(db, include_legal=True)
    run = await pg.run_sql_file(db, ROLLBACK)
    assert not run.ok and "no migration marker" in run.error
    assert await _exists(db, "checklist_items")
