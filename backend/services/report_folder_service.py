"""Business rules for report folders (Reports Module V8, section 2.1, stage 3).

Access is checked by the routes (backend/api/v1/endpoints/report_folders.py); this
service applies the folder rules:

- a folder belongs to an existing PARENT project (``is_parent_project``), never to a
  subproject or a regular project; creating, editing and restoring need the
  project to be active;
- the folder type is an active ``folder_type`` item of the checklist catalog, chosen
  on create and fixed afterwards; the project is fixed too;
- the name is a field of its own. On create, a missing, empty or whitespace-only name
  means the folder type's name. It is stored and never recomputed (renaming a folder
  type in the catalog does not rename folders). Stored cleaned (whitespace runs
  collapsed, trimmed), at most 255 characters;
- zero, one or several buildings, each in the folder's project, each at most once.
  Editing sends the full new set; a removed building loses only its link row;
- duplicate folders: same project, same normalized name (the buildings rule:
  trim, collapse whitespace, lower case) and the identical building set (order
  ignored), archived folders included. On create, an identical ARCHIVED folder is
  restored instead (``restored_existing``); an identical active one is refused. On
  rename or building change a duplicate is refused. The check runs under a lock on
  the project row, so two requests cannot create duplicates concurrently;
- an archived folder can be viewed but not edited until it is restored;
- folders are archived and restored, never deleted; archiving a folder archives its
  reports (archive_source=folder) and restoring it restores only those;
- every change is written to ``audit_logs`` (entity='report_folder').

Every operation runs in the request's transaction: the session commits at the end
of the request (backend.db.session.get_db) and rolls back on any error, so a refused
request leaves nothing behind. The service only flushes.
"""
from __future__ import annotations

from datetime import datetime, timezone

from fastapi import HTTPException
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.models.audit_log import AuditLog
from backend.models.building import Building
from backend.models.checklist_item import ChecklistItem, ChecklistType
from backend.models.project import Project
from backend.models.report_folder import FOLDER_NAME_MAX_LENGTH, ReportFolder, ReportFolderAddress
from backend.models.user import User
from backend.schemas.report_folder import ReportFolderCreate, ReportFolderUpdate
from backend.services.audit_service import AuditService
from backend.services.building_service import clean_building_name, normalize_building_name

REPORT_FOLDER_AUDIT_ENTITY = "report_folder"


class FolderEvent:
    CREATED = "created"
    RESTORED_EXISTING = "restored_existing"
    RENAMED = "renamed"
    BUILDINGS_CHANGED = "buildings_changed"
    ARCHIVED = "archived"
    RESTORED = "restored"


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def folder_error(status_code: int, code: str, message: str) -> HTTPException:
    """Business-rule errors carry a stable ``code`` the client can translate."""
    return HTTPException(status_code=status_code, detail={"code": code, "message": message})


class ReportFolderService:
    def __init__(self, db: AsyncSession, user):
        self.db = db
        self.user = user

    # ── reads ────────────────────────────────────────────────────────────────

    async def get_project(self, project_id: int, *, for_update: bool = False) -> Project:
        stmt = select(Project).where(Project.id == project_id)
        if for_update:
            stmt = stmt.with_for_update()
        project = (await self.db.execute(stmt)).scalar_one_or_none()
        if project is None:
            raise HTTPException(status_code=404, detail="Project not found")
        return project

    async def get_parent_project(self, project_id: int, *, for_update: bool = False,
                                 for_write: bool = False) -> Project:
        """The project, which must be a parent project (folders belong to parent projects
        only). A missing project is 404. A project that is not a parent: 422
        ``project_not_parent`` for a change (as for buildings), 404 for a read, since
        no folder can exist there."""
        project = await self.get_project(project_id, for_update=for_update)
        self.ensure_parent(project, for_write=for_write)
        return project

    @staticmethod
    def ensure_parent(project: Project, *, for_write: bool) -> None:
        if project.is_parent_project:
            return
        if for_write:
            raise folder_error(422, "project_not_parent",
                               "Report folders belong to parent projects only")
        raise HTTPException(status_code=404, detail="Project not found")

    async def list_folders(self, project_id: int, *, archived: bool) -> list[ReportFolder]:
        await self.get_parent_project(project_id)
        stmt = select(ReportFolder).where(ReportFolder.project_id == project_id)
        stmt = stmt.where(ReportFolder.archived_at.is_not(None) if archived else ReportFolder.archived_at.is_(None))
        return list((await self.db.execute(stmt.order_by(ReportFolder.name, ReportFolder.id))).scalars())

    async def get(self, project_id: int, folder_id: int, *, for_update: bool = False) -> ReportFolder:
        """The folder, 404 when it does not exist, belongs to another project, or the
        project is not a parent project."""
        await self.get_parent_project(project_id)
        stmt = select(ReportFolder).where(ReportFolder.id == folder_id, ReportFolder.project_id == project_id)
        if for_update:
            stmt = stmt.with_for_update()
        folder = (await self.db.execute(stmt)).scalar_one_or_none()
        if folder is None:
            raise HTTPException(status_code=404, detail="Report folder not found")
        return folder

    async def parent_projects(self, *, include_archived: bool):
        """Parent projects by name: rows of (id, name, is_active) only."""
        stmt = select(Project.id, Project.name, Project.is_active).where(Project.is_parent_project.is_(True))
        if not include_archived:
            stmt = stmt.where(Project.is_active.is_(True))
        return list((await self.db.execute(stmt.order_by(Project.name, Project.id))).all())

    async def project_buildings(self, project_id: int) -> list[Building]:
        """The project's buildings by name (choices in the folder form)."""
        rows = await self.db.execute(select(Building).where(Building.project_id == project_id)
                                     .order_by(Building.name, Building.id))
        return list(rows.scalars())

    async def folder_types(self) -> list[ChecklistItem]:
        """Active folder types, in catalog order (the choices on create)."""
        rows = await self.db.execute(
            select(ChecklistItem)
            .where(ChecklistItem.checklist_type == ChecklistType.FOLDER_TYPE, ChecklistItem.archived_at.is_(None))
            .order_by(ChecklistItem.sort_order, ChecklistItem.id))
        return list(rows.scalars())

    async def buildings_of(self, folder_ids: list[int]) -> dict[int, list[Building]]:
        """Linked buildings per folder, sorted by building name."""
        result: dict[int, list[Building]] = {i: [] for i in folder_ids}
        if not folder_ids:
            return result
        rows = await self.db.execute(
            select(ReportFolderAddress.folder_id, Building)
            .join(Building, Building.id == ReportFolderAddress.building_id)
            .where(ReportFolderAddress.folder_id.in_(folder_ids))
            .order_by(Building.name, Building.id))
        for folder_id, building in rows.all():
            result[folder_id].append(building)
        return result

    async def types_by_id(self, type_ids: set[int]) -> dict[int, ChecklistItem]:
        if not type_ids:
            return {}
        rows = await self.db.execute(select(ChecklistItem).where(ChecklistItem.id.in_(type_ids)))
        return {i.id: i for i in rows.scalars()}

    async def user_names(self, user_ids: set[int | None]) -> dict[int, str]:
        ids = {i for i in user_ids if i is not None}
        if not ids:
            return {}
        rows = await self.db.execute(select(User.id, User.full_name).where(User.id.in_(ids)))
        return {uid: name for uid, name in rows.all()}

    async def history(self, project_id: int, folder_id: int, *, limit: int):
        await self.get(project_id, folder_id)
        rows = await self.db.execute(
            select(AuditLog, User.full_name)
            .outerjoin(User, User.id == AuditLog.user_id)
            .where(AuditLog.entity == REPORT_FOLDER_AUDIT_ENTITY, AuditLog.entity_id == str(folder_id))
            .order_by(AuditLog.id.desc())
            .limit(limit))
        return rows.all()

    # ── writes ───────────────────────────────────────────────────────────────

    async def create(self, project_id: int, data: ReportFolderCreate) -> tuple[ReportFolder, bool]:
        """Create a folder; returns (folder, restored_existing)."""
        project = await self.get_parent_project(project_id, for_update=True, for_write=True)
        self._ensure_project_active(project)
        folder_type = await self._active_folder_type(data.folder_type_item_id)
        name = self._clean_name(data.name) or self._clean_name(folder_type.name)
        if not name:
            raise folder_error(422, "blank_name", "The folder name cannot be empty")
        building_ids = await self._valid_buildings(project_id, data.building_ids)

        duplicate = await self._find_duplicate(project_id, name, building_ids)
        if duplicate is not None:
            if not duplicate.archived_at:
                raise folder_error(409, "duplicate_folder",
                                   "A folder with this name and these buildings already exists in the project")
            duplicate = await self.get(project_id, duplicate.id, for_update=True)
            before = duplicate.archived_at
            duplicate.archived_at = None
            duplicate.archived_by_user_id = None
            await self.db.flush()
            await self._reports().restore_with_folder(duplicate.id)
            await self._log(duplicate.id, FolderEvent.RESTORED_EXISTING,
                            {"archived_at": before.isoformat() if before else None,
                             "requested_folder_type_item_id": folder_type.id})
            return duplicate, True

        now = _now()
        folder = ReportFolder(project_id=project_id, folder_type_item_id=folder_type.id, name=name,
                              created_at=now, created_by_user_id=self.user.id)
        self.db.add(folder)
        await self.db.flush()
        self.db.add_all([ReportFolderAddress(folder_id=folder.id, building_id=bid, created_at=now,
                                             created_by_user_id=self.user.id) for bid in building_ids])
        await self.db.flush()
        await self._log(folder.id, FolderEvent.CREATED,
                        {"name": name, "folder_type_item_id": folder_type.id, "building_ids": building_ids})
        return folder, False

    async def update(self, project_id: int, folder_id: int, data: ReportFolderUpdate) -> ReportFolder:
        project = await self.get_parent_project(project_id, for_update=True, for_write=True)
        folder = await self.get(project_id, folder_id, for_update=True)
        if folder.archived_at is not None:
            raise folder_error(409, "folder_archived", "An archived folder cannot be edited; restore it first")
        self._ensure_project_active(project)

        current_ids = await self._building_ids(folder.id)
        new_name = folder.name
        if data.name is not None:
            new_name = self._clean_name(data.name)
            if not new_name:
                raise folder_error(422, "blank_name", "The folder name cannot be empty")
        new_ids = current_ids if data.building_ids is None else await self._valid_buildings(project_id,
                                                                                            data.building_ids)
        added = [b for b in new_ids if b not in current_ids]
        removed = [b for b in current_ids if b not in new_ids]
        renamed = new_name != folder.name
        if not renamed and not added and not removed:
            return folder

        if await self._find_duplicate(project_id, new_name, new_ids, exclude_id=folder.id) is not None:
            raise folder_error(409, "duplicate_folder",
                               "A folder with this name and these buildings already exists in the project")

        if renamed:
            before = folder.name
            folder.name = new_name
            await self.db.flush()
            await self._log(folder.id, FolderEvent.RENAMED, {"before": before, "after": new_name})
        if added or removed:
            if removed:
                await self.db.execute(delete(ReportFolderAddress).where(
                    ReportFolderAddress.folder_id == folder.id, ReportFolderAddress.building_id.in_(removed)))
            now = _now()
            self.db.add_all([ReportFolderAddress(folder_id=folder.id, building_id=bid, created_at=now,
                                                 created_by_user_id=self.user.id) for bid in added])
            await self.db.flush()
            await self._log(folder.id, FolderEvent.BUILDINGS_CHANGED,
                            {"added": added, "removed": removed, "before": current_ids, "after": new_ids})
        return folder

    async def archive(self, project_id: int, folder_id: int) -> ReportFolder:
        await self.get_parent_project(project_id, for_write=True)
        folder = await self.get(project_id, folder_id, for_update=True)
        if folder.archived_at is not None:
            raise folder_error(409, "already_archived", "The folder is already archived")
        folder.archived_at = _now()
        folder.archived_by_user_id = self.user.id
        await self.db.flush()
        reports = await self._reports().archive_with_folder(folder.id)
        await self._log(folder.id, FolderEvent.ARCHIVED, {"report_ids": reports})
        return folder

    async def restore(self, project_id: int, folder_id: int) -> ReportFolder:
        project = await self.get_parent_project(project_id, for_update=True, for_write=True)
        folder = await self.get(project_id, folder_id, for_update=True)
        if folder.archived_at is None:
            raise folder_error(409, "not_archived", "The folder is not archived")
        self._ensure_project_active(project)
        before = folder.archived_at
        folder.archived_at = None
        folder.archived_by_user_id = None
        await self.db.flush()
        reports = await self._reports().restore_with_folder(folder.id)
        await self._log(folder.id, FolderEvent.RESTORED, {"archived_at": before.isoformat(), "report_ids": reports})
        return folder

    # ── helpers ──────────────────────────────────────────────────────────────

    def _reports(self):
        """The folder's reports follow its archive and restore (only the reports archived
        together with the folder come back with it)."""
        from backend.services.periodic_report_service import PeriodicReportService  # avoids a circular import
        return PeriodicReportService(self.db, self.user)

    @staticmethod
    def _clean_name(name: str | None) -> str:
        cleaned = clean_building_name(name or "")
        if len(cleaned) > FOLDER_NAME_MAX_LENGTH:
            raise folder_error(422, "name_too_long", f"The folder name is longer than {FOLDER_NAME_MAX_LENGTH}")
        return cleaned

    @staticmethod
    def _ensure_project_active(project: Project) -> None:
        if not project.is_active:
            raise folder_error(409, "project_archived", "The project is archived")

    async def _active_folder_type(self, item_id: int) -> ChecklistItem:
        # FOR SHARE: a concurrent archive of the type (FOR UPDATE) waits for this
        # transaction, or this one waits and then sees it archived.
        item = (await self.db.execute(
            select(ChecklistItem).where(ChecklistItem.id == item_id).with_for_update(read=True)
        )).scalar_one_or_none()
        if item is None:
            raise folder_error(422, "unknown_folder_type", "Folder type not found")
        if item.checklist_type != ChecklistType.FOLDER_TYPE:
            raise folder_error(422, "wrong_folder_type", "The item is not a folder type")
        if item.is_archived:
            raise folder_error(409, "archived_folder_type", "An archived folder type cannot be used")
        return item

    async def _valid_buildings(self, project_id: int, building_ids: list[int]) -> list[int]:
        if len(set(building_ids)) != len(building_ids):
            raise folder_error(422, "duplicate_building", "A building appears more than once")
        if not building_ids:
            return []
        rows = await self.db.execute(select(Building.id, Building.project_id).where(Building.id.in_(building_ids)))
        found = dict(rows.all())
        missing = [b for b in building_ids if b not in found]
        if missing:
            raise folder_error(422, "unknown_building", f"Buildings not found: {missing}")
        foreign = [b for b in building_ids if found[b] != project_id]
        if foreign:
            raise folder_error(422, "building_not_in_project",
                               f"Buildings do not belong to the folder's project: {foreign}")
        return list(building_ids)

    async def _building_ids(self, folder_id: int) -> list[int]:
        rows = await self.db.execute(select(ReportFolderAddress.building_id)
                                     .where(ReportFolderAddress.folder_id == folder_id)
                                     .order_by(ReportFolderAddress.building_id))
        return list(rows.scalars())

    async def _find_duplicate(self, project_id: int, name: str, building_ids: list[int], *,
                              exclude_id: int | None = None) -> ReportFolder | None:
        """A folder of the project (archived included) with the same normalized name and the
        identical building set. Callers hold the project row lock."""
        key = normalize_building_name(name)
        stmt = select(ReportFolder).where(ReportFolder.project_id == project_id)
        if exclude_id is not None:
            stmt = stmt.where(ReportFolder.id != exclude_id)
        same_name = [f for f in (await self.db.execute(stmt.order_by(ReportFolder.id))).scalars()
                     if normalize_building_name(f.name) == key]
        if not same_name:
            return None
        wanted = set(building_ids)
        links = await self.buildings_of([f.id for f in same_name])
        for folder in same_name:
            if {b.id for b in links[folder.id]} == wanted:
                return folder
        return None

    async def _log(self, folder_id: int, event: str, details: dict) -> None:
        await AuditService(self.db).log_action(self.user.id, event, REPORT_FOLDER_AUDIT_ENTITY, str(folder_id),
                                               details)
