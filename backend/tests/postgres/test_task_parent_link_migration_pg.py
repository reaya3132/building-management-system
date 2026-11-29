"""add_task_parent_link*.sql and its rollback on a real PostgreSQL (TEST_POSTGRES_URL only).

Starting from today's production shape (tasks WITHOUT parent_task_id, with rows):
the migration adds the column, the FK (ON DELETE SET NULL) and the CHECK exactly as
the model declares them, leaves every existing row unlinked, is re-runnable, the
CONCURRENTLY file builds a valid partial index, and the rollback removes it all.
"""
from __future__ import annotations

import pytest

from backend.models.task import Task
from backend.models.user import User, UserRole
from backend.tests.postgres import pg_utils as pg
from backend.tests.postgres.pg_utils import MIGRATIONS

pytestmark = pytest.mark.asyncio

ADD = MIGRATIONS / "add_task_parent_link.sql"
INDEX = MIGRATIONS / "add_task_parent_link_index_concurrently.sql"
UNDO = MIGRATIONS / "rollback_task_parent_link.sql"


async def _ok(db: str, path) -> None:
    run = await pg.run_sql_file(db, path)
    assert run.ok, f"{path.name}: {run.error}"


async def _constraint(db: str, name: str) -> str | None:
    return await pg.query(db, "SELECT pg_get_constraintdef(oid) FROM pg_constraint WHERE conname = $1", name)


async def _column_exists(db: str) -> bool:
    return bool(await pg.query(db, "SELECT count(*) FROM information_schema.columns "
                                   "WHERE table_name = 'tasks' AND column_name = 'parent_task_id'"))


async def test_migration_index_and_rollback(test_engine, test_db):
    db = test_engine.url.database
    # Existing tasks, then today's production shape: no parent_task_id column.
    owner = User(email="m@x.io", full_name="m", password_hash="x", role=UserRole.MEMBER.value,
                 is_active=True, email_verified=True)
    test_db.add(owner)
    await test_db.flush()
    test_db.add_all([Task(title=f"t{i}", assigned_to_user_id=owner.id) for i in range(3)])
    await test_db.commit()
    await test_db.close()
    await pg.execute(db, "ALTER TABLE tasks DROP COLUMN parent_task_id")

    await _ok(db, ADD)
    await _ok(db, ADD)                                              # re-runnable
    assert await _column_exists(db)
    assert await _constraint(db, "fk_tasks_parent_task_id") == \
        "FOREIGN KEY (parent_task_id) REFERENCES tasks(id) ON DELETE SET NULL"
    assert await _constraint(db, "ck_tasks_parent_not_self") == \
        "CHECK (((parent_task_id IS NULL) OR (parent_task_id <> id)))"
    assert await pg.query(db, "SELECT count(*) FROM tasks WHERE parent_task_id IS NOT NULL") == 0
    assert await pg.query(db, "SELECT count(*) FROM tasks") == 3

    await _ok(db, INDEX)
    await _ok(db, INDEX)
    assert await pg.query(db, "SELECT indisvalid FROM pg_index WHERE indexrelid = 'ix_tasks_parent_task_id'::regclass")
    assert await pg.query(db, "SELECT indexdef FROM pg_indexes WHERE indexname = 'ix_tasks_parent_task_id'") == \
        "CREATE INDEX ix_tasks_parent_task_id ON public.tasks USING btree (parent_task_id) " \
        "WHERE (parent_task_id IS NOT NULL)"

    # The constraints really hold, and SET NULL acts as the safety net.
    ids = [r for r in await _ids(db)]
    await pg.execute(db, f"UPDATE tasks SET parent_task_id = {ids[0]} WHERE id = {ids[1]}")
    with pytest.raises(Exception):
        await pg.execute(db, f"UPDATE tasks SET parent_task_id = id WHERE id = {ids[2]}")
    await pg.execute(db, f"DELETE FROM tasks WHERE id = {ids[0]}")
    assert await pg.query(db, f"SELECT parent_task_id FROM tasks WHERE id = {ids[1]}") is None

    await _ok(db, UNDO)
    await _ok(db, UNDO)                                             # re-runnable
    assert not await _column_exists(db)
    assert await _constraint(db, "fk_tasks_parent_task_id") is None
    assert await pg.query(db, "SELECT count(*) FROM tasks") == 2    # tasks themselves untouched

    await _ok(db, ADD)                                              # and back again
    assert await _column_exists(db)


async def _ids(db: str) -> list[int]:
    conn = await pg.connect(db)
    try:
        return [r[0] for r in await conn.fetch("SELECT id FROM tasks ORDER BY id")]
    finally:
        await conn.close()
