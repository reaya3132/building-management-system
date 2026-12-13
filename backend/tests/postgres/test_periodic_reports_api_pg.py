"""Periodic reports under REAL concurrent PostgreSQL transactions (TEST_POSTGRES_URL only).

Each request runs the real endpoint function in its own session (commit at the end,
roll back on an error). Where order matters, the test waits until PostgreSQL reports
the second transaction as blocked on a lock.

- identical multi-creates at the same time: one succeeds, the others get 409 and create
  nothing (atomic);
- a create waiting on the folder lock sees the reports committed before it;
- the partial unique indexes refuse a duplicate even when the service is bypassed;
- cycle numbers stay unique under concurrent new cycles;
- a folder archive and restore move only the folder's own reports.
"""
from __future__ import annotations

import asyncio

import pytest
import pytest_asyncio
from fastapi import HTTPException
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from backend.api.v1.endpoints import periodic_reports as ep
from backend.api.v1.endpoints import report_folders as fep
from backend.core.security import hash_password
from backend.models.building import Building
from backend.models.checklist_item import ChecklistFolderTypeReportType, ChecklistItem
from backend.models.periodic_report import PeriodicReport, ReportCycle
from backend.models.project import Project
from backend.models.report_folder import ReportFolder, ReportFolderAddress
from backend.models.user import User, UserRole
from backend.schemas.periodic_report import CompleteSetup, NewCycle, ReportsCreate, ReportUpdate
from backend.services.periodic_report_service import PeriodicReportService

pytestmark = pytest.mark.asyncio

ROUNDS = 5


@pytest_asyncio.fixture
async def ctx(test_db, test_engine):
    admin = User(email="reports-admin@x.io", full_name="מנהלת", password_hash=hash_password("Passw0rd!"),
                 role=UserRole.ADMIN.value, is_active=True, email_verified=True)
    test_db.add(admin)
    await test_db.flush()
    project = Project(name="פרויקט דוחות", is_parent_project=True, is_active=True)
    test_db.add(project)
    await test_db.flush()
    buildings = [Building(name=f"בניין {i}", project_id=project.id) for i in range(1, 4)]
    ft = ChecklistItem(checklist_type="folder_type", name="מעליות", created_by_user_id=admin.id)
    types = [ChecklistItem(checklist_type="report_type", name=f"סוג {i}", created_by_user_id=admin.id)
             for i in range(ROUNDS + 1)]
    test_db.add_all([*buildings, ft, *types])
    await test_db.flush()
    test_db.add_all([ChecklistFolderTypeReportType(folder_type_item_id=ft.id, report_type_item_id=t.id,
                                                   created_by_user_id=admin.id) for t in types])
    folder = ReportFolder(project_id=project.id, folder_type_item_id=ft.id, name="תיקייה", created_by_user_id=admin.id)
    test_db.add(folder)
    await test_db.flush()
    test_db.add_all([ReportFolderAddress(folder_id=folder.id, building_id=b.id, created_by_user_id=admin.id)
                     for b in buildings])
    await test_db.commit()
    maker = async_sessionmaker(test_engine, class_=AsyncSession, expire_on_commit=False)
    return admin, project.id, folder.id, [b.id for b in buildings], [t.id for t in types], maker


async def call(maker, fn, **kwargs):
    async with maker() as db:
        try:
            result = await fn(db=db, **kwargs)
            await db.commit()
            return result
        except HTTPException as exc:
            await db.rollback()
            return exc


def create(maker, user, project_id, folder_id, items):
    data = ReportsCreate(items=[{"report_type_item_id": t, "building_ids": b} for t, b in items])
    return call(maker, ep.create_reports, project_id=project_id, folder_id=folder_id, data=data, user=user)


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


async def test_concurrent_identical_creates_one_wins_atomically(ctx):
    admin, pid, fid, (b1, b2, b3), types, maker = ctx
    for i in range(ROUNDS):
        items = [(types[i], [b1, b2, b3])]
        results = await asyncio.gather(*(create(maker, admin, pid, fid, items) for _ in range(3)))
        ok = [r for r in results if not isinstance(r, HTTPException)]
        refused = [r for r in results if isinstance(r, HTTPException)]
        assert len(ok) == 1 and len(ok[0]) == 3, results
        assert all(r.status_code == 409 and r.detail["code"] == "report_conflicts" for r in refused)
        assert await count(maker, PeriodicReport, PeriodicReport.report_type_item_id == types[i]) == 3


async def test_create_waiting_on_the_folder_lock_sees_committed_reports(ctx):
    admin, pid, fid, (b1, b2, _b3), types, maker = ctx
    async with maker() as db_a:
        await PeriodicReportService(db_a, admin).create_many(
            pid, fid, ReportsCreate(items=[{"report_type_item_id": types[0], "building_ids": [b1]}]))
        second = asyncio.create_task(create(maker, admin, pid, fid, [(types[0], [b2, b1])]))
        await wait_until_blocked(maker)
        await db_a.commit()
    result = await second
    assert isinstance(result, HTTPException) and result.status_code == 409
    assert [c["building_id"] for c in result.detail["conflicts"]] == [b1]
    assert await count(maker, PeriodicReport) == 1          # b2 was not created either


async def test_indexes_refuse_duplicates_without_the_service(ctx):
    admin, pid, fid, (b1, _b2, _b3), types, maker = ctx
    await create(maker, admin, pid, fid, [(types[0], [b1])])
    async with maker() as db:
        db.add(PeriodicReport(folder_id=fid, report_type_item_id=types[0], address_building_id=b1, name="dup",
                              created_by_user_id=admin.id))
        with pytest.raises(Exception, match="ux_periodic_reports_type_building"):
            await db.flush()
        await db.rollback()
    async with maker() as db:
        for _ in range(2):
            db.add(PeriodicReport(folder_id=fid, report_type_item_id=types[1], name="no building",
                                  created_by_user_id=admin.id))
        with pytest.raises(Exception, match="ux_periodic_reports_type_no_building"):
            await db.flush()
        await db.rollback()


async def test_concurrent_new_cycles_get_unique_numbers(ctx):
    admin, pid, fid, (b1, _b2, _b3), types, maker = ctx
    [report] = await create(maker, admin, pid, fid, [(types[0], [b1])])
    await call(maker, ep.update_report, project_id=pid, report_id=report.id,
               data=ReportUpdate(periodicity={"value": 1, "unit": "month"}), user=admin)
    await call(maker, ep.complete_setup, project_id=pid, report_id=report.id,
               data=CompleteSetup(start_date="2026-01-01"), user=admin)
    results = await asyncio.gather(*(call(maker, ep.create_cycle, project_id=pid, report_id=report.id,
                                          data=NewCycle(start_option="date", start_date=f"2026-0{i + 2}-01"),
                                          user=admin) for i in range(4)))
    assert not [r for r in results if isinstance(r, HTTPException)]
    async with maker() as db:
        numbers = sorted((await db.execute(select(ReportCycle.cycle_no)
                                           .where(ReportCycle.report_id == report.id))).scalars())
    assert numbers == [1, 2, 3, 4, 5]


async def test_folder_archive_and_restore_move_only_its_reports(ctx):
    admin, pid, fid, (b1, b2, _b3), types, maker = ctx
    reports = await create(maker, admin, pid, fid, [(types[0], [b1, b2])])
    own = reports[0]
    await call(maker, ep.archive_report, project_id=pid, report_id=own.id, user=admin)
    assert not isinstance(await call(maker, fep.archive_report_folder, project_id=pid, folder_id=fid, user=admin),
                          HTTPException)
    async with maker() as db:
        sources = dict((await db.execute(select(PeriodicReport.id, PeriodicReport.archive_source))).all())
    assert sources == {own.id: "self", reports[1].id: "folder"}
    assert not isinstance(await call(maker, fep.restore_report_folder, project_id=pid, folder_id=fid, user=admin),
                          HTTPException)
    async with maker() as db:
        sources = dict((await db.execute(select(PeriodicReport.id, PeriodicReport.archive_source))).all())
    assert sources == {own.id: "self", reports[1].id: None}
