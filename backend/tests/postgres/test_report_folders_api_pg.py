"""Report folders under REAL concurrent PostgreSQL transactions (TEST_POSTGRES_URL only).

Each request runs the real endpoint function in its own session (what get_db does:
commit at the end, roll back on an error). Where order matters, the test first waits
until PostgreSQL reports the second transaction as blocked on a lock, so the
interleaving is observed, not assumed.

- identical creates at the same time: exactly one folder, the others get 409;
- a create waiting on the project lock sees the folder committed before it;
- a refused request leaves nothing (folder, links or history);
- buildings and the checklist catalog are never changed by folder operations.
"""
from __future__ import annotations

import asyncio

import pytest
import pytest_asyncio
from fastapi import HTTPException, Response
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from backend.api.v1.endpoints import report_folders as ep
from backend.core.security import hash_password
from backend.models.audit_log import AuditLog
from backend.models.building import Building
from backend.models.checklist_item import ChecklistItem
from backend.models.project import Project
from backend.models.report_folder import ReportFolder, ReportFolderAddress
from backend.models.user import User, UserRole
from backend.schemas.report_folder import ReportFolderCreate, ReportFolderUpdate
from backend.services.report_folder_service import ReportFolderService

pytestmark = pytest.mark.asyncio

ROUNDS = 6


@pytest_asyncio.fixture
async def ctx(test_db, test_engine):
    admin = User(email="folders-admin@x.io", full_name="מנהלת", password_hash=hash_password("Passw0rd!"),
                 role=UserRole.ADMIN.value, is_active=True, email_verified=True)
    test_db.add(admin)
    await test_db.flush()
    project = Project(name="פרויקט תיקיות", is_parent_project=True, is_active=True)
    test_db.add(project)
    await test_db.flush()
    b1 = Building(name="בניין 1", project_id=project.id)
    b2 = Building(name="בניין 2", project_id=project.id)
    ft = ChecklistItem(checklist_type="folder_type", name="מעליות", created_by_user_id=admin.id)
    test_db.add_all([b1, b2, ft])
    await test_db.commit()
    maker = async_sessionmaker(test_engine, class_=AsyncSession, expire_on_commit=False)
    return admin, project, (b1.id, b2.id), ft.id, maker


async def call(maker, fn, **kwargs):
    async with maker() as db:
        try:
            result = await fn(db=db, **kwargs)
            await db.commit()
            return result
        except HTTPException as exc:
            await db.rollback()
            return exc


def create(maker, user, project_id, body: dict):
    return call(maker, ep.create_report_folder, project_id=project_id, data=ReportFolderCreate(**body),
                response=Response(), user=user)


async def count(maker, model, *where) -> int:
    async with maker() as db:
        return (await db.execute(select(func.count()).select_from(model).where(*where))).scalar_one()


async def wait_until_blocked(maker, timeout=10.0) -> None:
    deadline = asyncio.get_running_loop().time() + timeout
    sql = text("SELECT count(*) FROM pg_stat_activity WHERE datname = current_database() "
               "AND wait_event_type = 'Lock'")
    while asyncio.get_running_loop().time() < deadline:
        async with maker() as db:
            if (await db.execute(sql)).scalar():
                return
        await asyncio.sleep(0.02)
    raise AssertionError("no transaction was blocked on a lock")


async def snapshot(maker, table: str) -> str:
    async with maker() as db:
        return (await db.execute(text(
            f"SELECT coalesce(string_agg(row_to_json(t)::text, ',' ORDER BY id), '') FROM {table} t"))).scalar()


async def test_identical_concurrent_creates_make_one_folder(ctx):
    admin, project, (b1, b2), ft, maker = ctx
    for i in range(ROUNDS):
        body = {"folder_type_item_id": ft, "name": f"תיקייה {i}", "building_ids": [b1, b2]}
        results = await asyncio.gather(*(create(maker, admin, project.id, body) for _ in range(3)))
        ok = [r for r in results if not isinstance(r, HTTPException)]
        refused = [r for r in results if isinstance(r, HTTPException)]
        assert len(ok) == 1, results
        assert all(r.status_code == 409 and r.detail["code"] == "duplicate_folder" for r in refused)
        assert await count(maker, ReportFolder, ReportFolder.name == f"תיקייה {i}") == 1
    assert await count(maker, ReportFolderAddress) == 2 * ROUNDS


async def test_create_waiting_on_the_project_lock_sees_the_committed_folder(ctx):
    admin, project, (b1, _b2), ft, maker = ctx
    body = {"folder_type_item_id": ft, "building_ids": [b1]}
    first = maker()
    async with first as db_a:
        await ReportFolderService(db_a, admin).create(project.id, ReportFolderCreate(**body))  # holds the lock
        second = asyncio.create_task(create(maker, admin, project.id, body))
        await wait_until_blocked(maker)
        await db_a.commit()
    result = await second
    assert isinstance(result, HTTPException) and result.status_code == 409
    assert await count(maker, ReportFolder) == 1


async def test_rename_into_a_concurrently_created_duplicate_is_refused(ctx):
    admin, project, _b, ft, maker = ctx
    other = await create(maker, admin, project.id, {"folder_type_item_id": ft, "name": "ב"})
    async with maker() as db_a:
        await ReportFolderService(db_a, admin).create(project.id, ReportFolderCreate(folder_type_item_id=ft,
                                                                                     name="א"))
        rename = asyncio.create_task(call(maker, ep.update_report_folder, project_id=project.id,
                                          folder_id=other.id, data=ReportFolderUpdate(name="א"), user=admin))
        await wait_until_blocked(maker)
        await db_a.commit()
    result = await rename
    assert isinstance(result, HTTPException) and result.status_code == 409
    async with maker() as db:
        assert (await db.get(ReportFolder, other.id)).name == "ב"


async def test_refused_request_leaves_nothing(ctx):
    admin, project, (b1, _b2), ft, maker = ctx
    foreign_project = Project(name="אחר", is_parent_project=True, is_active=True)
    async with maker() as db:
        db.add(foreign_project)
        await db.flush()
        foreign = Building(name="זר", project_id=foreign_project.id)
        db.add(foreign)
        await db.commit()
    result = await create(maker, admin, project.id, {"folder_type_item_id": ft, "building_ids": [b1, foreign.id]})
    assert isinstance(result, HTTPException) and result.status_code == 422
    assert await count(maker, ReportFolder) == 0
    assert await count(maker, ReportFolderAddress) == 0
    assert await count(maker, AuditLog, AuditLog.entity == "report_folder") == 0


async def test_folder_operations_never_change_buildings_or_the_catalog(ctx):
    admin, project, (b1, b2), ft, maker = ctx
    buildings_before = await snapshot(maker, "buildings")
    catalog_before = await snapshot(maker, "checklist_items")
    folder = await create(maker, admin, project.id, {"folder_type_item_id": ft, "building_ids": [b1, b2]})
    for fn, kwargs in (
        (ep.update_report_folder, {"data": ReportFolderUpdate(name="חדש", building_ids=[b2])}),
        (ep.archive_report_folder, {}),
        (ep.restore_report_folder, {}),
        (ep.update_report_folder, {"data": ReportFolderUpdate(building_ids=[])}),
    ):
        result = await call(maker, fn, project_id=project.id, folder_id=folder.id, user=admin, **kwargs)
        assert not isinstance(result, HTTPException), result.detail
    assert await snapshot(maker, "buildings") == buildings_before
    assert await snapshot(maker, "checklist_items") == catalog_before
    assert await count(maker, ReportFolderAddress) == 0


@pytest.mark.parametrize("kind", ["sub", "regular"])
async def test_non_parent_project_is_refused_and_nothing_is_written(ctx, kind):
    admin, project, _b, ft, maker = ctx
    async with maker() as db:
        other = Project(name=f"{kind} project", is_parent_project=False, is_active=True,
                        relation_project=project.id if kind == "sub" else None)
        db.add(other)
        await db.commit()
    result = await create(maker, admin, other.id, {"folder_type_item_id": ft})
    assert isinstance(result, HTTPException) and result.status_code == 422
    assert result.detail["code"] == "project_not_parent"
    listed = await call(maker, ep.list_report_folders, project_id=other.id, user=admin, archived=False)
    assert isinstance(listed, HTTPException) and listed.status_code == 404
    assert await count(maker, ReportFolder) == 0
    assert await count(maker, AuditLog, AuditLog.entity == "report_folder") == 0


async def test_project_choices_are_every_active_parent_project(ctx):
    admin, project, _b, _ft, maker = ctx
    async with maker() as db:
        db.add(Project(name="משנה", is_parent_project=False, is_active=True, relation_project=project.id))
        member = User(email="plain@x.io", full_name="רגילה", password_hash=hash_password("Passw0rd!"),
                      role=UserRole.MEMBER.value, is_active=True, email_verified=True)
        db.add(member)
        await db.commit()
    async with maker() as db:
        parents = list((await db.execute(select(Project.id).where(Project.is_parent_project.is_(True),
                       Project.is_active.is_(True)).order_by(Project.name, Project.id))).scalars())
    for user in (admin, member):  # no permission needed: id and name only
        listed = await call(maker, ep.report_folder_projects, user=user, include_archived=False)
        assert [p.id for p in listed] == parents and project.id in parents
