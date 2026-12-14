"""Periodic reports - inside a folder (/projects/{project_id}/report-folders/{folder_id}/...)
and per report (/projects/{project_id}/periodic-reports/{report_id}/...).

Spec: Reports Module - Version 8, sections 2.2 and 2.3 (stage 4), 9.7 (documents). Business rules live
in PeriodicReportService. Access is the one system shared with folders
(backend/services/report_access.py): view to read, manage to change.

A report in an archived folder can be viewed (read_only = true) but not changed; a
report is listed only inside its folder. There is no DELETE except for a report in
preparation.
"""
from __future__ import annotations

import json

from fastapi import APIRouter, Depends, File, Query, Response, UploadFile, status

from backend.core.deps import DBSessionDep, get_current_user
from backend.models.periodic_report import PeriodicReport, ReportCycle
from backend.schemas.entity_document import EntityDocumentOut
from backend.schemas.periodic_report import (
    BuildingOption,
    CompleteSetup,
    CycleOut,
    CycleUpdate,
    ExistingReport,
    NewCycle,
    Periodicity,
    ReportBuilding,
    ReportHistoryEntry,
    ReportOut,
    ReportsCreate,
    ReportTypeOption,
    ReportTypeRef,
    ReportUpdate,
    ReportUser,
    ResumeTracking,
)
from backend.services.periodic_report_service import PeriodicReportService, report_state
from backend.services.report_access import require_manage, require_view
from backend.services.report_document_service import (
    ReportDocumentService,
    cycle_document_counts,
    is_missing_document,
    past_cycles_missing_documents,
)
from backend.services.report_periods import validity_color

router = APIRouter()   # mounted at /projects

FOLDER = "/{project_id}/report-folders/{folder_id}"
REPORT = "/{project_id}/periodic-reports/{report_id}"
DOCUMENTS = REPORT + "/cycles/{cycle_id}/documents"


# ── serialization ─────────────────────────────────────────────────────────────

def _periodicity(value, unit) -> Periodicity | None:
    return Periodicity(value=value, unit=unit) if value is not None else None


async def _cycles_out(service: PeriodicReportService, cycles: list[ReportCycle], current_ids: set[int],
                      names: dict[int, str] | None = None) -> list[CycleOut]:
    assignees = await service.cycle_assignee_ids([c.id for c in cycles])
    documents = await cycle_document_counts(service.db, [c.id for c in cycles])
    reports = await service.reports_by_id({c.report_id for c in cycles})
    if names is None:
        names = await service.user_names({u for c in cycles for u in (c.primary_assignee_id, c.created_by_user_id)}
                                         | {u for ids in assignees.values() for u in ids})

    def user(uid):
        return ReportUser(id=uid, full_name=names.get(uid, "")) if uid is not None else None

    return [CycleOut(id=c.id, cycle_no=c.cycle_no, start_date=c.start_date, end_date=c.end_date,
                     periodicity=_periodicity(c.periodicity_value, c.periodicity_unit), supplier_id=c.supplier_id,
                     primary_assignee=user(c.primary_assignee_id), assignees=[user(u) for u in assignees[c.id]],
                     is_current=c.id in current_ids, document_count=documents.get(c.id, 0),
                     missing_document=is_missing_document(reports[c.report_id], documents.get(c.id, 0)), created_at=c.created_at, created_by=user(c.created_by_user_id))
            for c in cycles]


async def _out(service: PeriodicReportService, reports: list[PeriodicReport]) -> list[ReportOut]:
    """Reports with type, building, assignees, current cycle and validity colour, in a few queries."""
    ids = [r.id for r in reports]
    folders = await service.folders_by_id({r.folder_id for r in reports})
    types = await service.items_by_id({r.report_type_item_id for r in reports})
    buildings = await service.buildings_by_id({r.address_building_id for r in reports})
    assignees = await service.report_assignee_ids(ids)
    current = await service.current_cycles(ids)
    cycle_assignees = await service.cycle_assignee_ids([c.id for c in current.values()])
    past_missing = await past_cycles_missing_documents(service.db, reports, current)
    user_ids = {u for r in reports for u in (r.primary_assignee_id, r.archived_by_user_id, r.created_by_user_id,
                                              r.tracking_stopped_by_user_id, r.activated_by_user_id)}
    user_ids |= {u for v in assignees.values() for u in v} | {u for v in cycle_assignees.values() for u in v}
    user_ids |= {u for c in current.values() for u in (c.primary_assignee_id, c.created_by_user_id)}
    names = await service.user_names(user_ids)
    cycles = {c.report_id: o for c, o in zip(
        current.values(), await _cycles_out(service, list(current.values()), {c.id for c in current.values()}, names))}

    def user(uid):
        return ReportUser(id=uid, full_name=names.get(uid, "")) if uid is not None else None

    result = []
    for r in reports:
        t, b, c = types[r.report_type_item_id], buildings.get(r.address_building_id), current.get(r.id)
        result.append(ReportOut(
            id=r.id, project_id=folders[r.folder_id].project_id, folder_id=r.folder_id, name=r.name,
            description=r.description, details=r.details,
            report_type=ReportTypeRef(id=t.id, name=t.name, is_archived=t.is_archived),
            building=ReportBuilding(id=b.id, name=b.name) if b else None,
            lifecycle_state=r.lifecycle_state, periodicity=_periodicity(r.periodicity_value, r.periodicity_unit),
            reminder_days=r.reminder_days, primary_assignee=user(r.primary_assignee_id),
            assignees=[user(u) for u in assignees[r.id]], current_cycle=cycles.get(r.id),
            missing_document=r.id in cycles and cycles[r.id].missing_document,
            past_cycles_missing_documents=past_missing.get(r.id, 0),
            validity_color=validity_color(r.lifecycle_state, c.end_date if c else None, r.reminder_days)
            if r.archived_at is None else None,
            is_archived=r.archived_at is not None, archived_at=r.archived_at, archived_by=user(r.archived_by_user_id),
            archive_source=r.archive_source, tracking_stopped_at=r.tracking_stopped_at,
            tracking_stopped_by=user(r.tracking_stopped_by_user_id), activated_at=r.activated_at,
            activated_by=user(r.activated_by_user_id), read_only=folders[r.folder_id].archived_at is not None,
            created_at=r.created_at, created_by=user(r.created_by_user_id)))
    return result


async def _one(service: PeriodicReportService, report: PeriodicReport) -> ReportOut:
    return (await _out(service, [report]))[0]


# ── inside a folder ───────────────────────────────────────────────────────────

@router.get(FOLDER + "/report-options", response_model=list[ReportTypeOption])
async def report_options(project_id: int, folder_id: int, db: DBSessionDep, user=Depends(get_current_user)):
    """Every active report type linked to the folder's type, with ALL the folder's buildings
    (or the single no-building slot), each with the reports of the type it already has
    (archived included). Information only: every building can get another report."""
    await require_view(db, user, project_id)
    options = await PeriodicReportService(db, user).options(project_id, folder_id)
    return [ReportTypeOption(
        report_type=ReportTypeRef(id=t.id, name=t.name, is_archived=t.is_archived),
        buildings=[BuildingOption(id=bid, name=name, existing=[
            ExistingReport(report_id=r.id, name=r.name, state=report_state(r)) for r in reports])
            for bid, name, reports in slots])
        for t, slots in options]


@router.get(FOLDER + "/reports", response_model=list[ReportOut])
async def list_reports(project_id: int, folder_id: int, db: DBSessionDep, user=Depends(get_current_user),
                       archived: bool = Query(False, description="true = archived reports of this folder")):
    await require_view(db, user, project_id)
    service = PeriodicReportService(db, user)
    return await _out(service, await service.list_reports(project_id, folder_id, archived=archived))


@router.post(FOLDER + "/reports", response_model=list[ReportOut], status_code=status.HTTP_201_CREATED)
async def create_reports(project_id: int, folder_id: int, data: ReportsCreate, db: DBSessionDep,
                         user=Depends(get_current_user)):
    """One report per item, in preparation; several items may have the same type and
    building. Atomic: one invalid item refuses the whole request."""
    await require_manage(db, user, project_id)
    service = PeriodicReportService(db, user)
    return await _out(service, await service.create_many(project_id, folder_id, data))


# ── one report ────────────────────────────────────────────────────────────────

@router.get(REPORT, response_model=ReportOut)
async def get_report(project_id: int, report_id: int, db: DBSessionDep, user=Depends(get_current_user)):
    await require_view(db, user, project_id)
    service = PeriodicReportService(db, user)
    return await _one(service, (await service.get(project_id, report_id))[0])


@router.put(REPORT, response_model=ReportOut)
async def update_report(project_id: int, report_id: int, data: ReportUpdate, db: DBSessionDep,
                        user=Depends(get_current_user)):
    await require_manage(db, user, project_id)
    service = PeriodicReportService(db, user)
    return await _one(service, await service.update(project_id, report_id, data))


@router.delete(REPORT, status_code=status.HTTP_204_NO_CONTENT)
async def delete_report(project_id: int, report_id: int, db: DBSessionDep, user=Depends(get_current_user)):
    """Only a report in preparation; anything else is archived instead."""
    await require_manage(db, user, project_id)
    await PeriodicReportService(db, user).delete_report(project_id, report_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(REPORT + "/complete-setup", response_model=ReportOut)
async def complete_setup(project_id: int, report_id: int, data: CompleteSetup, db: DBSessionDep,
                         user=Depends(get_current_user)):
    await require_manage(db, user, project_id)
    service = PeriodicReportService(db, user)
    return await _one(service, await service.complete_setup(project_id, report_id, data))


@router.post(REPORT + "/archive", response_model=ReportOut)
async def archive_report(project_id: int, report_id: int, db: DBSessionDep, user=Depends(get_current_user)):
    await require_manage(db, user, project_id)
    service = PeriodicReportService(db, user)
    return await _one(service, await service.archive(project_id, report_id))


@router.post(REPORT + "/restore", response_model=ReportOut)
async def restore_report(project_id: int, report_id: int, db: DBSessionDep, user=Depends(get_current_user)):
    await require_manage(db, user, project_id)
    service = PeriodicReportService(db, user)
    return await _one(service, await service.restore(project_id, report_id))


@router.post(REPORT + "/stop-tracking", response_model=ReportOut)
async def stop_tracking(project_id: int, report_id: int, db: DBSessionDep, user=Depends(get_current_user)):
    await require_manage(db, user, project_id)
    service = PeriodicReportService(db, user)
    return await _one(service, await service.stop_tracking(project_id, report_id))


@router.post(REPORT + "/resume-tracking", response_model=ReportOut)
async def resume_tracking(project_id: int, report_id: int, data: ResumeTracking, db: DBSessionDep,
                          user=Depends(get_current_user)):
    await require_manage(db, user, project_id)
    service = PeriodicReportService(db, user)
    return await _one(service, await service.resume_tracking(project_id, report_id, data))


@router.get(REPORT + "/cycles", response_model=list[CycleOut])
async def list_cycles(project_id: int, report_id: int, db: DBSessionDep, user=Depends(get_current_user)):
    await require_view(db, user, project_id)
    service = PeriodicReportService(db, user)
    cycles = await service.cycles(project_id, report_id)
    return await _cycles_out(service, cycles, {cycles[0].id} if cycles else set())


@router.post(REPORT + "/cycles", response_model=CycleOut, status_code=status.HTTP_201_CREATED)
async def create_cycle(project_id: int, report_id: int, data: NewCycle, db: DBSessionDep,
                       user=Depends(get_current_user)):
    await require_manage(db, user, project_id)
    service = PeriodicReportService(db, user)
    cycle = await service.create_cycle(project_id, report_id, data)
    return (await _cycles_out(service, [cycle], {cycle.id}))[0]


@router.put(REPORT + "/cycles/{cycle_id}", response_model=CycleOut)
async def update_cycle(project_id: int, report_id: int, cycle_id: int, data: CycleUpdate, db: DBSessionDep,
                       user=Depends(get_current_user)):
    await require_manage(db, user, project_id)
    service = PeriodicReportService(db, user)
    cycle = await service.update_cycle(project_id, report_id, cycle_id, data)
    return (await _cycles_out(service, [cycle], {cycle.id}))[0]


# ── documents of a cycle (the current one or a past one) ───────────────────────

@router.get(DOCUMENTS, response_model=list[EntityDocumentOut])
async def list_cycle_documents(project_id: int, report_id: int, cycle_id: int, db: DBSessionDep,
                               user=Depends(get_current_user)):
    await require_view(db, user, project_id)
    return [EntityDocumentOut.of(v) for v in await ReportDocumentService(db, user).list(project_id, report_id, cycle_id)]


@router.post(DOCUMENTS, response_model=list[EntityDocumentOut], status_code=status.HTTP_201_CREATED)
async def upload_cycle_documents(project_id: int, report_id: int, cycle_id: int, db: DBSessionDep,
                                 user=Depends(get_current_user), files: list[UploadFile] = File(...)):
    """Atomic: one refused file refuses the whole upload."""
    await require_manage(db, user, project_id)
    added = await ReportDocumentService(db, user).upload(project_id, report_id, cycle_id, files)
    return [EntityDocumentOut.of(v) for v in added]


@router.delete(DOCUMENTS + "/{document_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_cycle_document(project_id: int, report_id: int, cycle_id: int, document_id: int, db: DBSessionDep,
                                user=Depends(get_current_user)):
    """Permanent: there is no restore."""
    await require_manage(db, user, project_id)
    await ReportDocumentService(db, user).delete(project_id, report_id, cycle_id, document_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get(REPORT + "/history", response_model=list[ReportHistoryEntry])
async def report_history(project_id: int, report_id: int, db: DBSessionDep, user=Depends(get_current_user),
                         limit: int = Query(50, ge=1, le=200)):
    await require_view(db, user, project_id)
    rows = await PeriodicReportService(db, user).history(project_id, report_id, limit=limit)
    return [ReportHistoryEntry(id=log.id, action=log.action, user_id=log.user_id, user_name=name,
                               details=json.loads(log.details) if log.details else None, created_at=log.created_at)
            for log, name in rows]
