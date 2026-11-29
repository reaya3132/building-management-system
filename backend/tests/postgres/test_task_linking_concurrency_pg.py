"""Linked tasks under REAL concurrent PostgreSQL transactions (TEST_POSTGRES_URL only).

Each request runs the real endpoint function in its own session/connection. Where
order matters, the test first waits until PostgreSQL itself reports the second
transaction as blocked on a row lock, so the interleaving is observed, not assumed.

The central property: a linked task created (or linked) concurrently with deleting
its main task is never missed by that delete — under READ COMMITTED, with the
main task locked alone first and its linked tasks selected in a separate statement.
"""
from __future__ import annotations

import asyncio

import pytest
import pytest_asyncio
from fastapi import HTTPException
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from backend.api.v1.endpoints import tasks as ep
from backend.core.security import hash_password
from backend.models.task import Task, TaskKind, task_assignees
from backend.models.user import User, UserRole
from backend.repositories.task_repository import TaskRepository
from backend.schemas.task import TaskCreate, TaskParentLink

pytestmark = pytest.mark.asyncio

ROUNDS = 6


@pytest_asyncio.fixture
async def ctx(test_db, test_engine):
    admin = User(email="link-admin@x.io", full_name="מנהלת", password_hash=hash_password("Passw0rd!"),
                 role=UserRole.ADMIN.value, is_active=True, email_verified=True)
    test_db.add(admin)
    await test_db.commit()
    return admin, async_sessionmaker(test_engine, class_=AsyncSession, expire_on_commit=False)


async def make_task(maker, owner: User, *, parent_id: int | None = None, title: str = "t") -> int:
    async with maker() as db:
        task = Task(title=title, assigned_to_user_id=owner.id, created_by_user_id=owner.id,
                    parent_task_id=parent_id)
        db.add(task)
        await db.flush()
        await db.execute(task_assignees.insert().values(task_id=task.id, user_id=owner.id))
        await db.commit()
        return task.id


async def call(maker, fn, **kwargs):
    """One request: the endpoint in its own transaction, committed at the end
    (what get_db does); an HTTPException / DB error rolls it back and is returned."""
    async with maker() as db:
        try:
            result = await fn(db=db, **kwargs)
            await db.commit()
            return result
        except (HTTPException, IntegrityError) as exc:
            await db.rollback()
            return exc


def delete(maker, user, task_id, linked):
    return call(maker, ep.delete_task, task_id=task_id, user=user, linked=linked)


def create_linked(maker, user, parent_id):
    data = TaskCreate(title="חדשה", assigned_to_user_id=user.id, parent_task_id=parent_id)
    return call(maker, ep.create_task, data=data, user=user)


def link(maker, user, task_id, parent_id):
    return call(maker, ep.link_task_to_parent, task_id=task_id, user=user,
                data=TaskParentLink(parent_task_id=parent_id))


async def wait_until_blocked(maker, timeout=10.0) -> None:
    """Until another backend of this database is waiting on a row/transaction lock."""
    deadline = asyncio.get_running_loop().time() + timeout
    sql = text("SELECT count(*) FROM pg_stat_activity WHERE datname = current_database() "
               "AND wait_event_type = 'Lock'")
    while asyncio.get_running_loop().time() < deadline:
        async with maker() as db:
            if (await db.execute(sql)).scalar():
                return
        await asyncio.sleep(0.02)
    raise AssertionError("no transaction was blocked on a lock")


async def row(maker, task_id: int):
    async with maker() as db:
        return (await db.execute(select(Task.id, Task.parent_task_id).where(Task.id == task_id))).first()


async def linked_ids(maker, parent_id: int) -> list[int]:
    async with maker() as db:
        return list((await db.execute(select(Task.id).where(Task.parent_task_id == parent_id))).scalars())


async def two_level_chains(maker) -> int:
    """Rows violating the one-level rule: a linked task whose main task is itself linked."""
    async with maker() as db:
        return (await db.execute(text(
            "SELECT count(*) FROM tasks c JOIN tasks p ON c.parent_task_id = p.id "
            "WHERE p.parent_task_id IS NOT NULL"))).scalar()


def is_http(result, status: int) -> bool:
    return isinstance(result, HTTPException) and result.status_code == status


# ── delete of a main task vs a concurrent new linked task ────────────────────

@pytest.mark.parametrize("mode", ["delete", "detach"])
async def test_linked_task_committed_while_delete_waits_is_included(ctx, mode):
    """Create holds the main task's lock with an uncommitted new linked task; the
    delete waits on step 1 and, after the commit, its step 2 must see that task."""
    admin, maker = ctx
    parent = await make_task(maker, admin)
    async with maker() as creator:
        locked = await TaskRepository(creator).lock_task(parent)   # what create_task does first
        new_child = Task(title="נוצרה במקביל", assigned_to_user_id=admin.id, created_by_user_id=admin.id,
                         parent_task_id=locked.id)
        creator.add(new_child)
        await creator.flush()
        deleter = asyncio.create_task(delete(maker, admin, parent, mode))
        await wait_until_blocked(maker)
        assert not deleter.done()
        await creator.commit()
        child_id = new_child.id
    result = await asyncio.wait_for(deleter, 10)
    assert result is None, result
    assert await row(maker, parent) is None
    if mode == "delete":
        assert await row(maker, child_id) is None               # included in the delete
    else:
        assert tuple(await row(maker, child_id)) == (child_id, None)  # detached, kept


async def test_fk_check_alone_also_makes_delete_wait(ctx):
    """Safety net: even an insert that skips the explicit lock takes KEY SHARE on the
    main task through the FK check, so the delete still waits and still sees it."""
    admin, maker = ctx
    parent = await make_task(maker, admin)
    async with maker() as raw:
        child = Task(title="ללא נעילה", assigned_to_user_id=admin.id, created_by_user_id=admin.id,
                     parent_task_id=parent)
        raw.add(child)
        await raw.flush()
        deleter = asyncio.create_task(delete(maker, admin, parent, "delete"))
        await wait_until_blocked(maker)
        await raw.commit()
        child_id = child.id
    assert await asyncio.wait_for(deleter, 10) is None
    assert await row(maker, child_id) is None


async def test_create_waiting_on_a_deleted_main_task_gets_404(ctx):
    admin, maker = ctx
    parent = await make_task(maker, admin)
    async with maker() as deleter:
        repo = TaskRepository(deleter)
        task = await repo.lock_task(parent)                       # delete's step 1
        await repo.lock_linked(parent)                            # delete's step 2
        await repo.delete(task)
        creator = asyncio.create_task(create_linked(maker, admin, parent))
        await wait_until_blocked(maker)
        await deleter.commit()
    result = await asyncio.wait_for(creator, 10)
    assert is_http(result, 404), result
    async with maker() as db:
        assert (await db.execute(select(func.count(Task.id)).where(Task.title == "חדשה"))).scalar() == 0


async def test_link_waiting_on_a_deleted_main_task_gets_404(ctx):
    admin, maker = ctx
    parent = await make_task(maker, admin)
    other = await make_task(maker, admin)
    async with maker() as deleter:
        repo = TaskRepository(deleter)
        task = await repo.lock_task(parent)
        await repo.lock_linked(parent)
        await repo.delete(task)
        linker = asyncio.create_task(link(maker, admin, other, parent))
        await wait_until_blocked(maker)
        await deleter.commit()
    result = await asyncio.wait_for(linker, 10)
    assert is_http(result, 404), result
    assert tuple(await row(maker, other)) == (other, None)


async def test_concurrent_creates_and_delete_all_leave_no_survivor(ctx):
    """Several linked-task creations race one "delete all": every linked task that
    exists afterwards was created after the delete (its create got 404 otherwise)."""
    admin, maker = ctx
    for _ in range(ROUNDS):
        parent = await make_task(maker, admin)
        await make_task(maker, admin, parent_id=parent)
        results = await asyncio.wait_for(asyncio.gather(
            *(create_linked(maker, admin, parent) for _ in range(3)),
            delete(maker, admin, parent, "delete"),
        ), 30)
        assert results[-1] is None, results
        assert all(isinstance(r, dict) or is_http(r, 404) for r in results[:-1]), results
        assert await row(maker, parent) is None
        assert await linked_ids(maker, parent) == []              # nothing left pointing at it
        async with maker() as db:                                 # and nothing silently detached
            orphans = (await db.execute(select(func.count(Task.id)).where(
                Task.title == "חדשה", Task.parent_task_id.is_(None)))).scalar()
        assert orphans == 0


# ── the one-level rule under concurrency ─────────────────────────────────────

async def test_opposite_links_never_build_two_levels(ctx):
    """X→P racing P→X: exactly one succeeds; the other gets 409 (lock conflict or rule)."""
    admin, maker = ctx
    for _ in range(ROUNDS):
        x = await make_task(maker, admin)
        p = await make_task(maker, admin)
        results = await asyncio.wait_for(asyncio.gather(link(maker, admin, x, p), link(maker, admin, p, x)), 30)
        ok = [r for r in results if isinstance(r, dict)]
        assert len(ok) == 1 and sum(is_http(r, 409) for r in results) == 1, results
    assert await two_level_chains(maker) == 0


async def test_chain_races_never_build_two_levels(ctx):
    """X→P racing P→Q (and creating under X): never a two-level chain."""
    admin, maker = ctx
    for _ in range(ROUNDS):
        x = await make_task(maker, admin)
        p = await make_task(maker, admin)
        q = await make_task(maker, admin)
        await asyncio.wait_for(asyncio.gather(
            link(maker, admin, x, p),
            link(maker, admin, p, q),
            create_linked(maker, admin, x),
        ), 30)
        assert await two_level_chains(maker) == 0


async def test_create_linked_racing_archive_of_the_main_task(ctx):
    admin, maker = ctx
    parent = await make_task(maker, admin)
    async with maker() as archiver:
        assert await TaskRepository(archiver).archive_if_active(parent, TaskKind.GENERAL) is not None
        creator = asyncio.create_task(create_linked(maker, admin, parent))
        await wait_until_blocked(maker)
        await archiver.commit()
    result = await asyncio.wait_for(creator, 10)
    assert is_http(result, 409), result
    assert await linked_ids(maker, parent) == []


async def test_unlink_racing_delete_all(ctx):
    """Unlink locks the main task first, like delete: they serialize, no deadlock."""
    admin, maker = ctx
    for _ in range(ROUNDS):
        parent = await make_task(maker, admin)
        child = await make_task(maker, admin, parent_id=parent)
        unlink = call(maker, ep.unlink_task_from_parent, task_id=child, user=admin)
        results = await asyncio.wait_for(asyncio.gather(unlink, delete(maker, admin, parent, "delete")), 30)
        assert results[1] is None, results
        if isinstance(results[0], dict):                          # unlink won: child survives, unlinked
            assert tuple(await row(maker, child)) == (child, None)
        else:                                                     # delete won: child deleted with it
            assert is_http(results[0], 404) or is_http(results[0], 409), results
            assert await row(maker, child) is None
