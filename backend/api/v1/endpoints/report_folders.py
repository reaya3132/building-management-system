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
The checks live ONLY in the "Access" section below, so the permissions phase replaces
them in one place.

There is deliberately no DELETE: folders are archived and restored.
"""
from __future__ import annotations

import json

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status

from backend.core.deps import DBSessionDep, get_current_user
from backend.iam.engine import PermissionsEngine
from backend.iam.enums import Action, ResourceType
from backend.models.project import Project
from backend.models.report_folder import ReportFolder
from backend.schemas.report_folder import (
    FolderBuilding,
    FolderTypeOption,
    FolderTypeRef,
    FolderUser,
    ReportFolderCreate,
    ReportFolderHistoryEntry,
    ReportFolderOut,
    ReportFolderProject,
    ReportFolderUpdate,
)
from backend.services.report_folder_service import ReportFolderService

router = APIRouter()           # mounted at /projects
module_router = APIRouter()    # mounted at /report-folders

# ── Access (temporary; the only place to change in the permissions phase) ───────


async def _has_global(db, user, action: str) -> bool:
    return await PermissionsEngine(db).has_permission(
        user_id=user.id, action=action, resource_type=ResourceType.REPORT_FOLDER.value,
        resource_id=None, project_id=None)


def _is_project_manager(user, project: Project) -> bool:
    return project.manager_id is not None and project.manager_id == user.id


def _forbidden(what: str) -> HTTPException:
    return HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                         detail={"code": "forbidden", "message": f"No permission to {what} report folders"})


async def _require_view(service: ReportFolderService, user, project_id: int) -> None:
    """404 when the project does not exist; 403 unless the user has the global
    report_folder read or update, or is the project's manager."""
    project = await service.get_project(project_id)
    if _is_project_manager(user, project):
        return
    if await _has_global(service.db, user, Action.READ.value) or await _has_global(service.db, user,
                                                                                    Action.UPDATE.value):
        return
    raise _forbidden("view")


async def _require_manage(service: ReportFolderService, user, project_id: int) -> None:
    """404 when the project does not exist; 403 unless the user has the global
    report_folder update or is the project's manager; then 422 when the project is not
    a parent project."""
    project = await service.get_project(project_id)
    if not (_is_project_manager(user, project) or await _has_global(service.db, user, Action.UPDATE.value)):
        raise _forbidden("manage")
    service.ensure_parent(project, for_write=True)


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
