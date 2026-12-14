"""Report folders - /api/v1/projects/{project_id}/report-folders, and the parent-project
choices /api/v1/report-folders/projects.

The reports module is its own Sidebar module, organized by PARENT projects (not a part
of the project screens). Folders belong to parent projects only; for any other project
a read is 404 and a change is 422 project_not_parent.

Spec: Reports Module - Version 8, section 2.1 (stage 3). Business rules live in
ReportFolderService; this module checks access and maps the results.

Temporary access (decided 2026-12-10, until the permissions phase):
- the global permission ``report_folder`` (per-user grant with resource id "*";
  Admin and SuperAdmin have it by role): READ = view every folder of every parent
  project (archived folders and history included), UPDATE = create, edit, archive and
  restore them (UPDATE also allows viewing);
- the project's manager (``projects.manager_id``) views and manages the folders of
  their own project without a grant;
- the parent-project choices are open to every signed-in user (id and name only).
The checks are shared with the reports and live ONLY in
backend/services/report_access.py, the one place the permissions phase replaces.

There is deliberately no DELETE: folders are archived and restored.
"""
from __future__ import annotations

import json
from datetime import date
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status

from backend.core.deps import DBSessionDep, get_current_user
from backend.models.report_folder import ReportFolder
from backend.schemas.report_folder import (
    BucketCounts,
    FolderBuilding,
    FolderTypeOption,
    FolderTypeRef,
    FolderUser,
    ReportFolderCreate,
    ReportFolderHistoryEntry,
    ReportFolderOut,
    ReportFolderProject,
    ReportFolderUpdate,
    OverviewRef,
    ReportOverviewPage,
    ReportOverviewRow,
    ReportProjectSummary,
    ValidityBucket,
)
from backend.services.report_access import require_manage, require_view, viewable_project_ids
from backend.services.report_folder_service import ReportFolderService
from backend.services.report_overview_service import OverviewFilters, ReportOverviewService

router = APIRouter()           # mounted at /projects
module_router = APIRouter()    # mounted at /report-folders

# ── Access: shared with the reports (backend/services/report_access.py) ────────


async def _require_view(service: ReportFolderService, user, project_id: int) -> None:
    await require_view(service.db, user, project_id)


async def _require_manage(service: ReportFolderService, user, project_id: int) -> None:
    await require_manage(service.db, user, project_id)


# ── Serialization ─────────────────────────────────────────────────────────────

async def _out(service: ReportFolderService, folders: list[ReportFolder], *,
               restored_existing: bool = False) -> list[ReportFolderOut]:
    """Folders with their type, buildings (by name) and users, in a few queries."""
    buildings = await service.buildings_of([f.id for f in folders])
    types = await service.types_by_id({f.folder_type_item_id for f in folders})
    names = await service.user_names({u for f in folders for u in (f.archived_by_user_id, f.created_by_user_id)})

    def user(uid: int | None) -> FolderUser | None:
        return FolderUser(id=uid, full_name=names.get(uid, "")) if uid is not None else None

    result = []
    for f in folders:
        t = types[f.folder_type_item_id]
        result.append(ReportFolderOut(
            id=f.id, project_id=f.project_id, name=f.name,
            folder_type=FolderTypeRef(id=t.id, name=t.name, is_archived=t.is_archived),
            buildings=[FolderBuilding(id=b.id, name=b.name) for b in buildings[f.id]],
            is_archived=f.archived_at is not None, archived_at=f.archived_at,
            archived_by=user(f.archived_by_user_id), created_at=f.created_at,
            created_by=user(f.created_by_user_id), restored_existing=restored_existing))
    return result


# ── Routes (static paths before /{folder_id}) ────────────────────────────────

@router.get("/{project_id}/report-folders", response_model=list[ReportFolderOut])
async def list_report_folders(project_id: int, db: DBSessionDep, user=Depends(get_current_user),
                              archived: bool = Query(False, description="true = archived folders only")):
    service = ReportFolderService(db, user)
    await _require_view(service, user, project_id)
    return await _out(service, await service.list_folders(project_id, archived=archived))


@router.get("/{project_id}/report-folders/buildings", response_model=list[FolderBuilding])
async def folder_building_options(project_id: int, db: DBSessionDep, user=Depends(get_current_user)):
    """The project's buildings to choose in the folder form: id and name only, by name.
    For users who may edit folders and reports in the project; the building permission is
    not needed."""
    service = ReportFolderService(db, user)
    await _require_manage(service, user, project_id)
    return [FolderBuilding(id=b.id, name=b.name) for b in await service.project_buildings(project_id)]


@router.get("/{project_id}/report-folders/folder-types", response_model=list[FolderTypeOption])
async def folder_type_options(project_id: int, db: DBSessionDep, user=Depends(get_current_user)):
    """Active folder types to choose on create; the client prefills the name with the type's name."""
    service = ReportFolderService(db, user)
    await _require_manage(service, user, project_id)
    return [FolderTypeOption(id=t.id, name=t.name, description=t.description) for t in await service.folder_types()]


@router.post("/{project_id}/report-folders", response_model=ReportFolderOut, status_code=status.HTTP_201_CREATED)
async def create_report_folder(project_id: int, data: ReportFolderCreate, response: Response,
                               db: DBSessionDep, user=Depends(get_current_user)):
    """201 with a new folder, or 200 with an identical archived folder that was restored
    instead (``restored_existing`` = true)."""
    service = ReportFolderService(db, user)
    await _require_manage(service, user, project_id)
    folder, restored = await service.create(project_id, data)
    if restored:
        response.status_code = status.HTTP_200_OK
    return (await _out(service, [folder], restored_existing=restored))[0]


@router.get("/{project_id}/report-folders/{folder_id}", response_model=ReportFolderOut)
async def get_report_folder(project_id: int, folder_id: int, db: DBSessionDep, user=Depends(get_current_user)):
    service = ReportFolderService(db, user)
    await _require_view(service, user, project_id)
    return (await _out(service, [await service.get(project_id, folder_id)]))[0]


@router.put("/{project_id}/report-folders/{folder_id}", response_model=ReportFolderOut)
async def update_report_folder(project_id: int, folder_id: int, data: ReportFolderUpdate,
                               db: DBSessionDep, user=Depends(get_current_user)):
    service = ReportFolderService(db, user)
    await _require_manage(service, user, project_id)
    return (await _out(service, [await service.update(project_id, folder_id, data)]))[0]


@router.post("/{project_id}/report-folders/{folder_id}/archive", response_model=ReportFolderOut)
async def archive_report_folder(project_id: int, folder_id: int, db: DBSessionDep,
                                user=Depends(get_current_user)):
    service = ReportFolderService(db, user)
    await _require_manage(service, user, project_id)
    return (await _out(service, [await service.archive(project_id, folder_id)]))[0]


@router.post("/{project_id}/report-folders/{folder_id}/restore", response_model=ReportFolderOut)
async def restore_report_folder(project_id: int, folder_id: int, db: DBSessionDep,
                                user=Depends(get_current_user)):
    service = ReportFolderService(db, user)
    await _require_manage(service, user, project_id)
    return (await _out(service, [await service.restore(project_id, folder_id)]))[0]


@router.get("/{project_id}/report-folders/{folder_id}/history", response_model=list[ReportFolderHistoryEntry])
async def report_folder_history(project_id: int, folder_id: int, db: DBSessionDep, user=Depends(get_current_user),
                                limit: int = Query(50, ge=1, le=200)):
    service = ReportFolderService(db, user)
    await _require_view(service, user, project_id)
    rows = await service.history(project_id, folder_id, limit=limit)
    return [
        ReportFolderHistoryEntry(id=log.id, action=log.action, user_id=log.user_id, user_name=name,
                                 details=json.loads(log.details) if log.details else None,
                                 created_at=log.created_at)
        for log, name in rows
    ]


# ── Parent-project choices ────────────────────────────────────────────────────

@module_router.get("/projects", response_model=list[ReportFolderProject])
async def report_folder_projects(db: DBSessionDep, user=Depends(get_current_user),
                                 include_archived: bool = Query(False, description="also archived projects")):
    """Every parent project, by name - id, name and whether it is active only, open to
    every signed-in user (a choice list, not project details). Subprojects and regular
    projects are never listed. One query."""
    projects = await ReportFolderService(db, user).parent_projects(include_archived=include_archived)
    return [ReportFolderProject(id=p.id, name=p.name, is_active=p.is_active) for p in projects]


# ── All-reports view across projects (section 9.6, read only) ─────────────────

@module_router.get("/reports", response_model=ReportOverviewPage)
async def all_reports(
    db: DBSessionDep, user=Depends(get_current_user),
    project_id: int | None = Query(None), report_type_item_id: int | None = Query(None),
    folder_id: int | None = Query(None), building_id: int | None = Query(None),
    state: Literal["preparation", "active", "inactive", "archived"] | None = Query(None),
    bucket: ValidityBucket | None = Query(None),
    end_from: date | None = Query(None), end_to: date | None = Query(None),
    q: str | None = Query(None, max_length=200),
    sort: Literal["end_date", "-end_date", "name"] = Query("end_date"),
    page: int = Query(1, ge=1), page_size: int = Query(25, ge=1, le=100),
):
    """Every report the user may view, across parent projects, with counts per validity
    bucket under the same filters (the bucket filter excluded). Archived reports only with
    ``state=archived``."""
    if end_from and end_to and end_from > end_to:
        raise HTTPException(status_code=422, detail={"code": "invalid_date_range",
                                                     "message": "end_from is after end_to"})
    visible = await viewable_project_ids(db, user)
    filters = OverviewFilters(project_id=project_id, report_type_item_id=report_type_item_id,
                              folder_id=folder_id, building_id=building_id, state=state, bucket=bucket,
                              end_from=end_from, end_to=end_to, q=q)
    rows, total, counts, types, buildings = await ReportOverviewService(db).list_reports(
        visible, filters, sort=sort, page=page, page_size=page_size)

    def ref(i, n):
        return OverviewRef(id=i, name=n)

    return ReportOverviewPage(
        items=[ReportOverviewRow(
            id=r.id, name=r.name, report_type=ref(r.report_type_id, r.report_type_name),
            project=ref(r.project_id, r.project_name),
            building=ref(r.building_id, r.building_name or "") if r.building_id is not None else None,
            folder=ref(r.folder_id, r.folder_name), lifecycle_state=r.state, tracking_stopped=r.tracking_stopped,
            cycle_start_date=r.cycle_start, cycle_end_date=r.cycle_end, bucket=r.bucket,
            days_to_end=r.days_to_end, periodicity_value=r.periodicity_value,
            periodicity_unit=r.periodicity_unit, cycle_count=r.cycle_count,
            missing_document=r.missing_document,
            past_cycles_missing_documents=r.past_cycles_missing_documents) for r in rows],
        total=total, page=page, page_size=page_size, counts=BucketCounts(**counts),
        report_types=[ref(i, n) for i, n in types], buildings=[ref(i, n) for i, n in buildings])


@module_router.get("/projects/summary", response_model=list[ReportProjectSummary])
async def projects_summary(db: DBSessionDep, user=Depends(get_current_user),
                           include_archived: bool = Query(False, description="also archived projects")):
    """Per parent project the user may view: folder and report counts and counts per bucket."""
    visible = await viewable_project_ids(db, user)
    summaries = await ReportOverviewService(db).project_summaries(visible, include_archived=include_archived)
    return [ReportProjectSummary(id=p.id, name=p.name, is_active=p.is_active, folder_count=fc,
                                 report_count=rc, counts=BucketCounts(**c)) for p, fc, rc, c in summaries]
