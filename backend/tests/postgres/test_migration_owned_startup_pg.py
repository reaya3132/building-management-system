"""Startup and migration-owned tables (backend/db/migration_owned.py), on a real
PostgreSQL (TEST_POSTGRES_URL only; every test uses its own throw-away database).

- brand-new database: startup builds every table, the checklist tables included,
  writes the migrations' markers and passes the startup check; the migrations then
  run as harmless re-runs;
- existing database without the checklist migrations: startup refuses to start,
  names the migration, and creates none of the migration-owned tables;
- existing database after the migrations: startup succeeds;
- a migration-owned table without its marker is reported.
"""
from __future__ import annotations

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool

from backend.db.init_db import init_database
from backend.db.migration_owned import MIGRATION_OWNED, MIGRATION_OWNED_TABLES
from backend.db.schema_check import SchemaMismatchError, find_schema_mismatches
from backend.tests.postgres import pg_utils as pg
from backend.tests.postgres.pg_utils import MIGRATIONS

pytestmark = pytest.mark.asyncio

_DROP_OWNED = ("DROP TABLE report_cycle_assignees; DROP TABLE report_cycles; DROP TABLE periodic_report_assignees; DROP TABLE periodic_reports;"
               " DROP TABLE report_folder_addresses; DROP TABLE report_folders;"
               " DROP TABLE checklist_folder_type_report_types;"
               " DROP TABLE checklist_item_default_assignees; DROP TABLE checklist_items;")


@pytest_asyncio.fixture
async def db():
    name = pg.DB_PREFIX + "owned_startup"
    await pg.drop_db(name)
    await pg.create_db(name)
    yield name
    await pg.drop_db(name)


async def _startup(db: str) -> None:
    import backend.models  # noqa: F401  (registers every model, as the server does)
    import backend.models.cems_models  # noqa: F401
    engine = create_async_engine(pg.sqlalchemy_url(db), poolclass=NullPool)
    try:
        await init_database(engine)
    finally:
        await engine.dispose()


async def _owned_problems(db: str) -> list[str]:
    engine = create_async_engine(pg.sqlalchemy_url(db), poolclass=NullPool)
    try:
        async with engine.connect() as conn:
            problems = await find_schema_mismatches(conn)
    finally:
        await engine.dispose()
    return [p for p in problems if any(m.path in p for m in MIGRATION_OWNED)]


async def _exists(db: str, table: str) -> bool:
    return await pg.query(db, f"SELECT to_regclass('public.{table}') IS NOT NULL")


async def test_brand_new_install_builds_and_marks_everything(db):
    await _startup(db)
    for m in MIGRATION_OWNED:
        for table in m.tables:
            assert await pg.query(db, f"SELECT obj_description('public.{table}'::regclass, 'pg_class')") == m.marker
        for table, constraint in m.constraints:
            assert await pg.query(db, f"SELECT obj_description(oid, 'pg_constraint') FROM pg_constraint "
                                      f"WHERE conname = '{constraint}'") == m.marker
        for index in m.indexes:
            assert await pg.query(db, f"SELECT obj_description('public.{index}'::regclass, 'pg_class')") == m.marker
    assert await _owned_problems(db) == []
    for m in MIGRATION_OWNED:  # the migrations accept the result as their own
        run = await pg.run_sql_file(db, MIGRATIONS / f"{m.name}.sql")
        assert run.ok, run.error
    await _startup(db)  # and a second start is fine


async def test_existing_database_without_migrations_refuses_and_creates_nothing(db):
    await pg.create_all(db, include_legal=True)
    await pg.execute(db, _DROP_OWNED)  # an existing database from before the checklists
    with pytest.raises(SchemaMismatchError, match="add_report_checklist_catalog.sql"):
        await _startup(db)
    for table in MIGRATION_OWNED_TABLES:
        assert not await _exists(db, table)


async def test_existing_database_with_only_stage_one_names_stage_two(db):
    await pg.create_all(db, include_legal=True)
    await pg.execute(db, _DROP_OWNED)
    assert (await pg.run_sql_file(db, MIGRATIONS / "add_report_checklist_catalog.sql")).ok
    with pytest.raises(SchemaMismatchError, match="add_checklist_folder_report_links.sql"):
        await _startup(db)
    assert not await _exists(db, "checklist_folder_type_report_types")


async def test_existing_database_after_migrations_starts(db):
    await pg.create_all(db, include_legal=True)
    await pg.execute(db, _DROP_OWNED)
    for m in MIGRATION_OWNED:
        assert (await pg.run_sql_file(db, MIGRATIONS / f"{m.name}.sql")).ok
    await _startup(db)
    assert await _owned_problems(db) == []


async def test_unmarked_owned_table_is_reported(db):
    await pg.create_all(db, include_legal=True)  # tables made by create_all, no markers
    problems = await _owned_problems(db)
    assert any("checklist_items: not created by" in p for p in problems)
    assert any("uq_checklist_items_id_type: not created by" in p for p in problems)


async def test_existing_database_with_checklist_stages_names_report_folders(db):
    await pg.create_all(db, include_legal=True)
    await pg.execute(db, _DROP_OWNED)
    for name in ("add_report_checklist_catalog", "add_checklist_folder_report_links"):
        assert (await pg.run_sql_file(db, MIGRATIONS / f"{name}.sql")).ok
    with pytest.raises(SchemaMismatchError, match="add_report_folders.sql"):
        await _startup(db)
    assert not await _exists(db, "report_folders")
    assert not await _exists(db, "report_folder_addresses")


async def test_existing_database_without_the_multiple_reports_migration_refuses(db):
    await pg.create_all(db, include_legal=True)
    await pg.execute(db, _DROP_OWNED)
    for m in MIGRATION_OWNED[:-1]:
        assert (await pg.run_sql_file(db, MIGRATIONS / f"{m.name}.sql")).ok
    with pytest.raises(SchemaMismatchError, match="allow_multiple_reports_per_type.sql"):
        await _startup(db)
