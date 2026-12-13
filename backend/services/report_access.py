"""Access to report folders and periodic reports - ONE shared system for both.

Temporary access (decided 2026-12-10, until the permissions phase), used by the folder
routes (report_folders.py) and the report routes (periodic_reports.py):
- the global permission ``report_folder`` (per-user grant with resource id "*";
  Admin and SuperAdmin have it by role): READ = view every folder and report of every
  parent project (archived ones and history included), UPDATE = create, edit, archive
  and restore them (UPDATE also allows viewing);
- the project's manager (``projects.manager_id``) views and manages the folders and
  reports of their own project without a grant.
This module is the only place to change in the permissions phase.
"""
from __future__ import annotations

from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from backend.iam.engine import PermissionsEngine
from backend.iam.enums import Action, ResourceType
from backend.models.project import Project
from backend.services.report_folder_service import ReportFolderService


async def _has_global(db: AsyncSession, user, action: str) -> bool:
    return await PermissionsEngine(db).has_permission(
        user_id=user.id, action=action, resource_type=ResourceType.REPORT_FOLDER.value,
        resource_id=None, project_id=None)


def _is_project_manager(user, project: Project) -> bool:
    return project.manager_id is not None and project.manager_id == user.id


def _forbidden(what: str) -> HTTPException:
    return HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                         detail={"code": "forbidden", "message": f"No permission to {what} report folders and reports"})


async def require_view(db: AsyncSession, user, project_id: int) -> Project:
    """404 when the project does not exist; 403 unless the user has the global
    report_folder read or update, or is the project's manager."""
    project = await ReportFolderService(db, user).get_project(project_id)
    if _is_project_manager(user, project):
        return project
    if await _has_global(db, user, Action.READ.value) or await _has_global(db, user, Action.UPDATE.value):
        return project
    raise _forbidden("view")


async def require_manage(db: AsyncSession, user, project_id: int) -> Project:
    """404 when the project does not exist; 403 unless the user has the global
    report_folder update or is the project's manager; then 422 when the project is not
    a parent project."""
    project = await ReportFolderService(db, user).get_project(project_id)
    if not (_is_project_manager(user, project) or await _has_global(db, user, Action.UPDATE.value)):
        raise _forbidden("manage")
    ReportFolderService.ensure_parent(project, for_write=True)
    return project
