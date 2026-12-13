"""checklist_reminder_days_limit.sql, its rollback and verify file on a real PostgreSQL
(TEST_POSTGRES_URL only; every test uses its own throw-away database).

- replaces the catalog constraint with 1-180, marked, exactly as the models declare it;
- stops and changes nothing while a catalog item holds more than 180 days, naming it;
- re-runs harmlessly; the verify file passes and leaves no rows;
- the rollback restores the previous constraint and refuses an unmarked constraint.
"""
from __future__ import annotations

import pytest
import pytest_asyncio

from backend.tests.postgres import pg_utils as pg
from backend.tests.postgres.pg_utils import MIGRATIONS
from backend.tests.postgres.test_report_folders_migration_pg import DROP_OWNED, _ok

pytestmark = pytest.mark.asyncio

CATALOG = MIGRATIONS / "add_report_checklist_catalog.sql"
MIGRATION = MIGRATIONS / "checklist_reminder_days_limit.sql"
ROLLBACK = MIGRATIONS / "rollback_checklist_reminder_days_limit.sql"
VERIFY = MIGRATIONS / "verify_checklist_reminder_days_limit.sql"
NEW = "ck_checklist_items_reminder_days_range"
OLD = "ck_checklist_items_reminder_days_positive"
_CONSTRAINT = ("SELECT pg_get_constraintdef(oid) || ' | ' || coalesce(obj_description(oid, 'pg_constraint'), '-')"
               " FROM pg_constraint WHERE conrelid = 'checklist_items'::regclass AND conname = '{}'")


@pytest_asyncio.fixture
async def dbs():
    created: list[str] = []

    async def make(suffix: str) -> str:
        name = pg.DB_PREFIX + "reminder_" + suffix
        created.append(name)
        await pg.drop_db(name)
        await pg.create_db(name)
        await pg.create_all(name, include_legal=True)
        await pg.execute(name, DROP_OWNED)
        await pg.execute(name, "INSERT INTO users (email, password_hash, full_name, role, is_active,"
                               " email_verified, requires_password_change, created_at)"
                               " VALUES ('u@test', 'x', 'U', 'Admin', true, true, false, now())")
        await _ok(name, CATALOG)
        return name

    yield make
    for name in created:
        await pg.drop_db(name)


async def _item(db: str, days: int) -> None:
    await pg.execute(db, "INSERT INTO checklist_items (checklist_type, name, default_reminder_days, created_at,"
                         f" created_by_user_id) SELECT 'report_type', 'R{days}', {days}, now(), min(id) FROM users")


async def test_replaces_the_constraint_as_the_models_declare_it(dbs):
    db = await dbs("ok")
    await _item(db, 180)
    await _ok(db, MIGRATION)
    assert await pg.query(db, _CONSTRAINT.format(OLD)) is None
    migrated = await pg.query(db, _CONSTRAINT.format(NEW))
    assert migrated.endswith("| owner:checklist_reminder_days_limit")
    modelled = pg.DB_PREFIX + "reminder_modelled"
    await pg.drop_db(modelled)
    await pg.create_db(modelled)
    try:
        await pg.create_all(modelled, include_legal=True)
        assert (await pg.query(modelled, _CONSTRAINT.format(NEW))).split(" | ")[0] == migrated.split(" | ")[0]
    finally:
        await pg.drop_db(modelled)


async def test_stops_when_a_value_is_over_180(dbs):
    db = await dbs("over")
    await _item(db, 200)
    run = await pg.run_sql_file(db, MIGRATION)
    assert not run.ok and "R200" in run.error and "200" in run.error
    assert await pg.query(db, _CONSTRAINT.format(OLD)) is not None  # nothing changed
    assert await pg.query(db, _CONSTRAINT.format(NEW)) is None


async def test_rerun_and_verify(dbs):
    db = await dbs("verify")
    await _ok(db, MIGRATION)
    await _ok(db, MIGRATION)
    run = await _ok(db, VERIFY)
    assert any("ALL CHECKS PASSED" in n for n in run.notices), run.notices
    assert await pg.query(db, "SELECT count(*) FROM checklist_items") == 0


async def test_rollback_restores_the_previous_constraint(dbs):
    db = await dbs("rollback")
    await _ok(db, MIGRATION)
    await _ok(db, ROLLBACK)
    assert await pg.query(db, _CONSTRAINT.format(NEW)) is None
    assert "> 0" in await pg.query(db, _CONSTRAINT.format(OLD))
    await _item(db, 400)                                  # the old rule again
    await pg.execute(db, "DELETE FROM checklist_items")
    await _ok(db, MIGRATION)                              # and it can run again


async def test_rollback_refuses_unmarked_constraint(dbs):
    db = await dbs("rb_unmarked")
    await _ok(db, MIGRATION)
    await pg.execute(db, f"COMMENT ON CONSTRAINT {NEW} ON checklist_items IS NULL")
    run = await pg.run_sql_file(db, ROLLBACK)
    assert not run.ok and "has no migration marker" in run.error
