"""Business rules for periodic reports (Reports Module V8, sections 2.2 to 2.3, stage 4).

Access is checked by the routes (shared with folders: backend/services/report_access.py).
This service applies the report rules:

- Reports are created only from inside a folder, by explicit choice: report types
  (active, linked to the folder's type) and, for each, buildings of the folder - one
  report per building, in preparation. A building is mandatory when the folder has
  buildings; a folder without buildings gets at most one report per type, without a
  building. Several reports are created atomically: one conflict refuses the whole
  request, naming every conflicting building and the state of the existing report.
- A building that already has a report of the type, in ANY state (preparation, active,
  inactive, archived), cannot get another. The choice list shows it disabled with the
  reason; restoring is offered for archived reports only (no reactivation of inactive
  reports in this scope). The partial unique indexes enforce it in the database too.
- Defaults on creation: name = the report type's name; reminder days, primary assignee
  and additional assignees are copied from the catalog as an independent snapshot
  (inactive users are skipped; the primary is never also an additional assignee).
- Fixed after creation: folder, report type, building. Everything else is editable; on
  an active report the periodicity can change but not be removed; an inactive report
  gets no periodicity. Report assignee changes affect future cycles only.
- Complete Setup: with a periodicity the start date is required, the report becomes
  active and its first cycle is created; without one the report becomes inactive with
  one open-ended cycle, with a start date only if one was entered (never filled in
  automatically).
- Cycles: the current cycle is the one with the highest cycle_no, numbered under a lock
  on the report row. Each cycle snapshots the periodicity and copies the report's
  assignees. A manual new cycle needs an active, tracked report; start date = today, a
  chosen date or the previous cycle's end date (default). Only the current cycle can be
  edited; its end date is removed only by Stop Tracking.
- Stop Tracking clears the current cycle's end date (active reports only); Resume
  Tracking opens a new cycle or reopens the current one with a new end date.
- Archive (self) and restore; a report in an archived folder can be viewed but not
  changed (restore the folder first). A preparation report can be deleted fully.
- Every change is written to ``audit_logs`` (entity='periodic_report').

Every operation runs in the request's transaction (commit at the end, rollback on any
error), so a refused request leaves nothing behind. The service only flushes.
"""
from __future__ import annotations

from datetime import date, datetime, timezone

from fastapi import HTTPException
from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from backend.models.audit_log import AuditLog
from backend.models.building import Building
from backend.models.checklist_item import (
    ChecklistFolderTypeReportType,
    ChecklistItem,
    ChecklistItemDefaultAssignee,
    ChecklistType,
)
from backend.models.periodic_report import (
    ArchiveSource,
    LifecycleState,
    PeriodicReport,
    PeriodicReportAssignee,
    ReportCycle,
    ReportCycleAssignee,
)
from backend.models.project import Project
from backend.models.report_folder import ReportFolder, ReportFolderAddress
from backend.models.user import User
from backend.schemas.periodic_report import (
    CompleteSetup,
    CycleUpdate,
    NewCycle,
    ReportsCreate,
    ReportUpdate,
    ResumeTracking,
)
from backend.services.audit_service import AuditService
from backend.services.building_service import clean_building_name
from backend.services.report_folder_service import ReportFolderService, folder_error
from backend.services.report_periods import end_date_for, today_il

PERIODIC_REPORT_AUDIT_ENTITY = "periodic_report"
DUPLICATE_INDEXES = ("ux_periodic_reports_type_no_building", "ux_periodic_reports_type_building")


class ReportEvent:
    CREATED = "created"
    UPDATED = "updated"
    SETUP_COMPLETED = "setup_completed"
    DELETED = "deleted"
    ARCHIVED = "archived"
    RESTORED = "restored"
    ARCHIVED_WITH_FOLDER = "archived_with_folder"
    RESTORED_WITH_FOLDER = "restored_with_folder"
    TRACKING_STOPPED = "tracking_stopped"
    TRACKING_RESUMED = "tracking_resumed"
    CYCLE_CREATED = "cycle_created"
    CYCLE_UPDATED = "cycle_updated"


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def report_error(status_code: int, code: str, message: str, **extra) -> HTTPException:
    return HTTPException(status_code=status_code, detail={"code": code, "message": message, **extra})


def report_state(report: PeriodicReport) -> str:
    """The state shown for a blocking report: archived wins over the lifecycle."""
    return "archived" if report.archived_at is not None else report.lifecycle_state


class PeriodicReportService:
    def __init__(self, db: AsyncSession, user):
        self.db = db
        self.user = user
        self.folders = ReportFolderService(db, user)

    # ── reads ────────────────────────────────────────────────────────────────

    async def get_folder(self, project_id: int, folder_id: int, *, for_update: bool = False) -> ReportFolder:
        return await self.folders.get(project_id, folder_id, for_update=for_update)

    async def get(self, project_id: int, report_id: int, *, for_update: bool = False
                  ) -> tuple[PeriodicReport, ReportFolder]:
        """The report and its folder; 404 when either does not exist in this (parent) project."""
        await self.folders.get_parent_project(project_id)
        stmt = (select(PeriodicReport, ReportFolder).join(ReportFolder, ReportFolder.id == PeriodicReport.folder_id)
                .where(PeriodicReport.id == report_id, ReportFolder.project_id == project_id))
        if for_update:
            stmt = stmt.with_for_update(of=PeriodicReport)
        row = (await self.db.execute(stmt)).first()
        if row is None:
            raise HTTPException(status_code=404, detail="Report not found")
        return row[0], row[1]

    async def list_reports(self, project_id: int, folder_id: int, *, archived: bool) -> list[PeriodicReport]:
        await self.get_folder(project_id, folder_id)
        stmt = select(PeriodicReport).where(PeriodicReport.folder_id == folder_id)
        stmt = stmt.where(PeriodicReport.archived_at.is_not(None) if archived else PeriodicReport.archived_at.is_(None))
        return list((await self.db.execute(stmt.order_by(PeriodicReport.name, PeriodicReport.id))).scalars())

    async def options(self, project_id: int, folder_id: int):
        """For each active report type linked to the folder's type: every building of the
        folder (or the single no-building slot), available or blocked by an existing report."""
        folder = await self.get_folder(project_id, folder_id)
        types = await self._linked_active_types(folder.folder_type_item_id)
        buildings = await self._folder_buildings(folder.id)
        existing = await self._existing_by_slot(folder.id)
        result = []
        for t in types:
            slots = [(b.id, b.name) for b in buildings] if buildings else [(None, None)]
            result.append((t, [(bid, name, existing.get((t.id, bid))) for bid, name in slots]))
        return result

    async def current_cycles(self, report_ids: list[int]) -> dict[int, ReportCycle]:
        if not report_ids:
            return {}
        latest = (select(ReportCycle.report_id, func.max(ReportCycle.cycle_no).label("no"))
                  .where(ReportCycle.report_id.in_(report_ids)).group_by(ReportCycle.report_id).subquery())
        rows = await self.db.execute(select(ReportCycle).join(
            latest, (latest.c.report_id == ReportCycle.report_id) & (latest.c.no == ReportCycle.cycle_no)))
        return {c.report_id: c for c in rows.scalars()}

    async def cycles(self, project_id: int, report_id: int) -> list[ReportCycle]:
        await self.get(project_id, report_id)
        rows = await self.db.execute(select(ReportCycle).where(ReportCycle.report_id == report_id)
                                     .order_by(ReportCycle.cycle_no.desc()))
        return list(rows.scalars())

    async def report_assignee_ids(self, report_ids: list[int]) -> dict[int, list[int]]:
        result: dict[int, list[int]] = {i: [] for i in report_ids}
        if report_ids:
            rows = await self.db.execute(
                select(PeriodicReportAssignee.report_id, PeriodicReportAssignee.user_id)
                .where(PeriodicReportAssignee.report_id.in_(report_ids))
                .order_by(PeriodicReportAssignee.created_at, PeriodicReportAssignee.user_id))
            for rid, uid in rows.all():
                result[rid].append(uid)
        return result

    async def cycle_assignee_ids(self, cycle_ids: list[int]) -> dict[int, list[int]]:
        result: dict[int, list[int]] = {i: [] for i in cycle_ids}
        if cycle_ids:
            rows = await self.db.execute(
                select(ReportCycleAssignee.cycle_id, ReportCycleAssignee.user_id)
                .where(ReportCycleAssignee.cycle_id.in_(cycle_ids))
                .order_by(ReportCycleAssignee.created_at, ReportCycleAssignee.user_id))
            for cid, uid in rows.all():
                result[cid].append(uid)
        return result

    async def items_by_id(self, ids: set[int]) -> dict[int, ChecklistItem]:
        if not ids:
            return {}
        return {i.id: i for i in (await self.db.execute(select(ChecklistItem).where(ChecklistItem.id.in_(ids)))).scalars()}

    async def buildings_by_id(self, ids: set[int | None]) -> dict[int, Building]:
        ids = {i for i in ids if i is not None}
        if not ids:
            return {}
        return {b.id: b for b in (await self.db.execute(select(Building).where(Building.id.in_(ids)))).scalars()}

    async def folders_by_id(self, ids: set[int]) -> dict[int, ReportFolder]:
        if not ids:
            return {}
        return {f.id: f for f in (await self.db.execute(select(ReportFolder).where(ReportFolder.id.in_(ids)))).scalars()}

    async def user_names(self, ids: set[int | None]) -> dict[int, str]:
        return await self.folders.user_names(ids)

    async def history(self, project_id: int, report_id: int, *, limit: int):
        await self.get(project_id, report_id)
        rows = await self.db.execute(
            select(AuditLog, User.full_name).outerjoin(User, User.id == AuditLog.user_id)
            .where(AuditLog.entity == PERIODIC_REPORT_AUDIT_ENTITY, AuditLog.entity_id == str(report_id))
            .order_by(AuditLog.id.desc()).limit(limit))
        return rows.all()

    # ── create ───────────────────────────────────────────────────────────────

    async def create_many(self, project_id: int, folder_id: int, data: ReportsCreate) -> list[PeriodicReport]:
        project = await self.folders.get_parent_project(project_id, for_write=True)
        folder = await self.get_folder(project_id, folder_id, for_update=True)   # serializes creations
        self._ensure_folder_writable(folder, project)

        linked = {t.id: t for t in await self._linked_active_types(folder.folder_type_item_id, lock=True)}
        folder_buildings = {b.id for b in await self._folder_buildings(folder.id)}
        wanted: list[tuple[ChecklistItem, int | None]] = []
        seen: set[tuple[int, int | None]] = set()
        for item in data.items:
            t = linked.get(item.report_type_item_id)
            if t is None:
                raise await self._type_error(item.report_type_item_id)
            if len(set(item.building_ids)) != len(item.building_ids):
                raise report_error(422, "duplicate_building", "A building appears more than once for a report type")
            if folder_buildings:
                if not item.building_ids:
                    raise report_error(422, "building_required",
                                       "Choose at least one building: the folder has buildings")
                foreign = [b for b in item.building_ids if b not in folder_buildings]
                if foreign:
                    raise report_error(422, "building_not_in_folder",
                                       f"Buildings not linked to the folder: {foreign}")
                slots = list(item.building_ids)
            else:
                if item.building_ids:
                    raise report_error(422, "folder_has_no_buildings",
                                       "The folder has no buildings; send no building ids")
                slots = [None]
            for bid in slots:
                if (t.id, bid) in seen:
                    raise report_error(422, "duplicate_report_type", "A report type appears more than once")
                seen.add((t.id, bid))
                wanted.append((t, bid))

        existing = await self._existing_by_slot(folder.id)
        conflicts = [{"report_type_item_id": t.id, "building_id": bid,
                      "existing": {"report_id": existing[(t.id, bid)].id, "state": report_state(existing[(t.id, bid)])}}
                     for t, bid in wanted if (t.id, bid) in existing]
        if conflicts:
            raise report_error(409, "report_conflicts",
                               "Nothing was created: some buildings already have a report of the chosen type",
                               conflicts=conflicts)

        defaults = await self._catalog_defaults(list(linked))
        now, created = _now(), []
        for t, bid in wanted:
            primary, extra, days = defaults[t.id]
            report = PeriodicReport(folder_id=folder.id, report_type_item_id=t.id, address_building_id=bid,
                                    name=clean_building_name(t.name) or "Report", reminder_days=days,
                                    primary_assignee_id=primary, created_at=now, created_by_user_id=self.user.id)
            self.db.add(report)
            created.append((report, extra))
        await self._flush_or_conflict()
        for report, extra in created:
            self.db.add_all([PeriodicReportAssignee(report_id=report.id, user_id=uid, created_at=now,
                                                    created_by_user_id=self.user.id) for uid in extra])
        await self._flush_or_conflict()
        for report, extra in created:
            await self._log(report.id, ReportEvent.CREATED, {
                "folder_id": folder.id, "report_type_item_id": report.report_type_item_id,
                "building_id": report.address_building_id, "name": report.name,
                "reminder_days": report.reminder_days, "primary_assignee_id": report.primary_assignee_id,
                "assignee_ids": extra})
        return [r for r, _ in created]

    # ── edit ─────────────────────────────────────────────────────────────────

    async def update(self, project_id: int, report_id: int, data: ReportUpdate) -> PeriodicReport:
        report, folder = await self._writable(project_id, report_id)
        sent = data.model_fields_set
        before: dict = {}
        after: dict = {}

        def change(field: str, value) -> None:
            if getattr(report, field) != value:
                before[field], after[field] = getattr(report, field), value
                setattr(report, field, value)

        if "name" in sent:
            name = clean_building_name(data.name or "")
            if not name:
                raise report_error(422, "blank_name", "The report name cannot be empty")
            change("name", name)
        if "description" in sent:
            change("description", data.description or None)
        if "details" in sent:
            change("details", data.details or None)
        if "reminder_days" in sent:
            change("reminder_days", data.reminder_days)
        if "periodicity" in sent:
            p = data.periodicity
            if report.lifecycle_state == LifecycleState.ACTIVE and p is None:
                raise report_error(409, "periodicity_required",
                                   "An active report's periodicity can be changed but not removed")
            if report.lifecycle_state == LifecycleState.INACTIVE and p is not None:
                raise report_error(409, "report_inactive", "An inactive report has no periodicity")
            change("periodicity_value", p.value if p else None)
            change("periodicity_unit", p.unit if p else None)

        current_extra = (await self.report_assignee_ids([report.id]))[report.id]
        primary = data.primary_assignee_id if "primary_assignee_id" in sent else report.primary_assignee_id
        extra = list(dict.fromkeys(data.assignee_ids)) if data.assignee_ids is not None else current_extra
        if "primary_assignee_id" in sent or data.assignee_ids is not None:
            await self._check_assignees(primary, extra,
                                        new_only={primary} - {report.primary_assignee_id} | (set(extra) - set(current_extra)))
            change("primary_assignee_id", primary)
            if extra != current_extra:
                await self.db.execute(delete(PeriodicReportAssignee).where(PeriodicReportAssignee.report_id == report.id))
                now = _now()
                self.db.add_all([PeriodicReportAssignee(report_id=report.id, user_id=uid, created_at=now,
                                                        created_by_user_id=self.user.id) for uid in extra])
                before["assignee_ids"], after["assignee_ids"] = current_extra, extra
        await self.db.flush()
        if after:
            await self._log(report.id, ReportEvent.UPDATED, {"before": before, "after": after})
        return report

    async def complete_setup(self, project_id: int, report_id: int, data: CompleteSetup) -> PeriodicReport:
        report, _folder = await self._writable(project_id, report_id)
        if report.lifecycle_state != LifecycleState.PREPARATION:
            raise report_error(409, "not_in_preparation", "Setup was already completed")
        if report.periodicity_value is not None:
            if data.start_date is None:
                raise report_error(422, "start_date_required", "A start date is required for a periodic report")
            start = data.start_date
            end = end_date_for(start, report.periodicity_value, report.periodicity_unit)
            report.lifecycle_state = LifecycleState.ACTIVE
        else:
            start, end = data.start_date, None   # no date unless one was entered
            report.lifecycle_state = LifecycleState.INACTIVE
        report.activated_at, report.activated_by_user_id = _now(), self.user.id
        cycle = await self._new_cycle(report, start, end)
        await self._log(report.id, ReportEvent.SETUP_COMPLETED, {
            "lifecycle_state": report.lifecycle_state, "cycle_id": cycle.id, "start_date": start.isoformat() if start else None,
            "end_date": end.isoformat() if end else None})
        return report

    async def delete_report(self, project_id: int, report_id: int) -> None:
        report, _folder = await self._writable(project_id, report_id)
        if report.lifecycle_state != LifecycleState.PREPARATION:
            raise report_error(409, "not_in_preparation",
                               "Only a report in preparation can be deleted; archive it instead")
        details = {"name": report.name, "folder_id": report.folder_id,
                   "report_type_item_id": report.report_type_item_id, "building_id": report.address_building_id}
        await self.db.execute(delete(PeriodicReportAssignee).where(PeriodicReportAssignee.report_id == report_id))
        await self.db.delete(report)   # in PostgreSQL ON DELETE CASCADE would also remove the assignee rows
        await self.db.flush()
        await self._log(report_id, ReportEvent.DELETED, details)

    # ── archive ──────────────────────────────────────────────────────────────

    async def archive(self, project_id: int, report_id: int) -> PeriodicReport:
        report, folder = await self.get(project_id, report_id, for_update=True)
        self._ensure_folder_not_archived(folder)
        if report.archived_at is not None:
            raise report_error(409, "already_archived", "The report is already archived")
        report.archived_at, report.archived_by_user_id, report.archive_source = _now(), self.user.id, ArchiveSource.SELF
        await self.db.flush()
        await self._log(report.id, ReportEvent.ARCHIVED, {})
        return report

    async def restore(self, project_id: int, report_id: int) -> PeriodicReport:
        project = await self.folders.get_parent_project(project_id, for_write=True)
        report, folder = await self.get(project_id, report_id, for_update=True)
        self._ensure_folder_not_archived(folder)
        if report.archived_at is None:
            raise report_error(409, "not_archived", "The report is not archived")
        self._ensure_project_active(project)
        before = report.archived_at
        report.archived_at = report.archived_by_user_id = report.archive_source = None
        await self.db.flush()
        await self._log(report.id, ReportEvent.RESTORED, {"archived_at": before.isoformat()})
        return report

    # ── tracking and cycles ──────────────────────────────────────────────────

    async def stop_tracking(self, project_id: int, report_id: int) -> PeriodicReport:
        report, _folder = await self._writable(project_id, report_id)
        if report.lifecycle_state != LifecycleState.ACTIVE:
            raise report_error(409, "not_active", "Only an active report has tracking to stop")
        if report.tracking_stopped_at is not None:
            raise report_error(409, "already_stopped", "Tracking is already stopped")
        cycle = await self._current_cycle(report.id)
        before = cycle.end_date
        cycle.end_date = None
        report.tracking_stopped_at, report.tracking_stopped_by_user_id = _now(), self.user.id
        await self.db.flush()
        await self._log(report.id, ReportEvent.TRACKING_STOPPED,
                        {"cycle_id": cycle.id, "end_date_before": before.isoformat() if before else None})
        return report

    async def resume_tracking(self, project_id: int, report_id: int, data: ResumeTracking) -> PeriodicReport:
        report, _folder = await self._writable(project_id, report_id)
        if report.tracking_stopped_at is None:
            raise report_error(409, "not_stopped", "Tracking is not stopped")
        current = await self._current_cycle(report.id)
        if data.mode == "reopen":
            if data.end_date is None:
                raise report_error(422, "end_date_required", "Reopening the current cycle needs a new end date")
            self._check_dates(current.start_date, data.end_date)
            current.end_date = data.end_date
            details = {"mode": "reopen", "cycle_id": current.id, "end_date": data.end_date.isoformat()}
        else:
            start = self._start_date(data.start_option, data.start_date, current)
            cycle = await self._new_cycle(report, start, end_date_for(start, report.periodicity_value,
                                                                      report.periodicity_unit))
            details = {"mode": "new_cycle", "cycle_id": cycle.id, "start_option": data.start_option,
                       "start_date": start.isoformat()}
        report.tracking_stopped_at = report.tracking_stopped_by_user_id = None
        await self.db.flush()
        await self._log(report.id, ReportEvent.TRACKING_RESUMED, details)
        return report

    async def create_cycle(self, project_id: int, report_id: int, data: NewCycle) -> ReportCycle:
        report, _folder = await self._writable(project_id, report_id)
        if report.lifecycle_state != LifecycleState.ACTIVE:
            raise report_error(409, "not_active", "New cycles are created only for an active report")
        if report.tracking_stopped_at is not None:
            raise report_error(409, "tracking_stopped", "Tracking is stopped; resume it to start a new cycle")
        current = await self._current_cycle(report.id)
        start = self._start_date(data.start_option, data.start_date, current)
        cycle = await self._new_cycle(report, start, end_date_for(start, report.periodicity_value,
                                                                  report.periodicity_unit))
        await self._log(report.id, ReportEvent.CYCLE_CREATED, {
            "cycle_id": cycle.id, "cycle_no": cycle.cycle_no, "start_option": data.start_option,
            "start_date": start.isoformat(), "end_date": cycle.end_date.isoformat()})
        return cycle

    async def update_cycle(self, project_id: int, report_id: int, cycle_id: int, data: CycleUpdate) -> ReportCycle:
        report, _folder = await self._writable(project_id, report_id)
        current = await self._current_cycle(report.id)
        if current.id != cycle_id:
            exists = await self.db.scalar(select(ReportCycle.id).where(ReportCycle.id == cycle_id,
                                                                       ReportCycle.report_id == report.id))
            if exists is None:
                raise HTTPException(status_code=404, detail="Cycle not found")
            raise report_error(409, "historical_cycle", "Only the current cycle can be edited")
        sent = data.model_fields_set
        before: dict = {}
        after: dict = {}
        start = data.start_date if "start_date" in sent else current.start_date
        end = data.end_date if "end_date" in sent else current.end_date
        if "start_date" in sent and start is None and current.periodicity_value is not None:
            raise report_error(422, "start_date_required", "A periodic cycle needs a start date")
        if "end_date" in sent:
            if end is None and current.end_date is not None:
                raise report_error(409, "end_date_required", "Only Stop Tracking removes the end date")
            if end is not None and (report.tracking_stopped_at is not None or current.end_date is None):
                raise report_error(409, "no_end_date", "This cycle has no end date; use Resume Tracking"
                                   if report.tracking_stopped_at else "This cycle has no end date")
        self._check_dates(start, end)
        for field, value in (("start_date", start), ("end_date", end)):
            if getattr(current, field) != value:
                before[field], after[field] = (getattr(current, field) or None), value
                setattr(current, field, value)
        current_extra = (await self.cycle_assignee_ids([current.id]))[current.id]
        if "primary_assignee_id" in sent or data.assignee_ids is not None:
            primary = data.primary_assignee_id if "primary_assignee_id" in sent else current.primary_assignee_id
            extra = list(dict.fromkeys(data.assignee_ids)) if data.assignee_ids is not None else current_extra
            await self._check_assignees(primary, extra,
                                        new_only={primary} - {current.primary_assignee_id} | (set(extra) - set(current_extra)))
            if primary != current.primary_assignee_id:
                before["primary_assignee_id"], after["primary_assignee_id"] = current.primary_assignee_id, primary
                current.primary_assignee_id = primary
            if extra != current_extra:
                await self.db.execute(delete(ReportCycleAssignee).where(ReportCycleAssignee.cycle_id == current.id))
                now = _now()
                self.db.add_all([ReportCycleAssignee(cycle_id=current.id, user_id=uid, created_at=now,
                                                     created_by_user_id=self.user.id) for uid in extra])
                before["assignee_ids"], after["assignee_ids"] = current_extra, extra
        await self.db.flush()
        if after:
            ser = lambda d: {k: (v.isoformat() if isinstance(v, date) else v) for k, v in d.items()}  # noqa: E731
            await self._log(report.id, ReportEvent.CYCLE_UPDATED,
                            {"cycle_id": current.id, "before": ser(before), "after": ser(after)})
        return current

    # ── folder archive cascade (called by ReportFolderService) ──────────────

    async def archive_with_folder(self, folder_id: int) -> list[int]:
        rows = list((await self.db.execute(select(PeriodicReport).where(
            PeriodicReport.folder_id == folder_id, PeriodicReport.archived_at.is_(None)).with_for_update())).scalars())
        now = _now()
        for r in rows:
            r.archived_at, r.archived_by_user_id, r.archive_source = now, self.user.id, ArchiveSource.FOLDER
        await self.db.flush()
        for r in rows:
            await self._log(r.id, ReportEvent.ARCHIVED_WITH_FOLDER, {"folder_id": folder_id})
        return [r.id for r in rows]

    async def restore_with_folder(self, folder_id: int) -> list[int]:
        rows = list((await self.db.execute(select(PeriodicReport).where(
            PeriodicReport.folder_id == folder_id, PeriodicReport.archive_source == ArchiveSource.FOLDER)
            .with_for_update())).scalars())
        for r in rows:
            r.archived_at = r.archived_by_user_id = r.archive_source = None
        await self.db.flush()
        for r in rows:
            await self._log(r.id, ReportEvent.RESTORED_WITH_FOLDER, {"folder_id": folder_id})
        return [r.id for r in rows]

    # ── helpers ──────────────────────────────────────────────────────────────

    async def _writable(self, project_id: int, report_id: int) -> tuple[PeriodicReport, ReportFolder]:
        """Lock the report for a change: the folder must not be archived, the report not
        archived, the project active."""
        project = await self.folders.get_parent_project(project_id, for_write=True)
        report, folder = await self.get(project_id, report_id, for_update=True)
        self._ensure_folder_writable(folder, project)
        if report.archived_at is not None:
            raise report_error(409, "report_archived", "An archived report cannot be changed; restore it first")
        return report, folder

    @staticmethod
    def _ensure_folder_not_archived(folder: ReportFolder) -> None:
        if folder.archived_at is not None:
            raise report_error(409, "folder_archived", "The folder is archived; restore the folder first")

    @staticmethod
    def _ensure_project_active(project: Project) -> None:
        if not project.is_active:
            raise folder_error(409, "project_archived", "The project is archived")

    def _ensure_folder_writable(self, folder: ReportFolder, project: Project) -> None:
        self._ensure_folder_not_archived(folder)
        self._ensure_project_active(project)

    async def _linked_active_types(self, folder_type_id: int, *, lock: bool = False) -> list[ChecklistItem]:
        link = ChecklistFolderTypeReportType
        stmt = (select(ChecklistItem).join(link, link.report_type_item_id == ChecklistItem.id)
                .where(link.folder_type_item_id == folder_type_id, ChecklistItem.archived_at.is_(None),
                       ChecklistItem.checklist_type == ChecklistType.REPORT_TYPE)
                .order_by(ChecklistItem.sort_order, ChecklistItem.id))
        if lock:
            stmt = stmt.with_for_update(read=True, of=ChecklistItem)
        return list((await self.db.execute(stmt)).scalars())

    async def _type_error(self, item_id: int) -> HTTPException:
        item = await self.db.get(ChecklistItem, item_id)
        if item is None:
            return report_error(422, "unknown_report_type", f"Report type not found: {item_id}")
        if item.checklist_type != ChecklistType.REPORT_TYPE:
            return report_error(422, "wrong_report_type", f"Item {item_id} is not a report type")
        if item.archived_at is not None:
            return report_error(409, "archived_report_type", f"Report type {item_id} is archived")
        return report_error(422, "report_type_not_linked", f"Report type {item_id} is not linked to the folder's type")

    async def _folder_buildings(self, folder_id: int) -> list[Building]:
        rows = await self.db.execute(
            select(Building).join(ReportFolderAddress, ReportFolderAddress.building_id == Building.id)
            .where(ReportFolderAddress.folder_id == folder_id).order_by(Building.name, Building.id))
        return list(rows.scalars())

    async def _existing_by_slot(self, folder_id: int) -> dict[tuple[int, int | None], PeriodicReport]:
        rows = await self.db.execute(select(PeriodicReport).where(PeriodicReport.folder_id == folder_id))
        return {(r.report_type_item_id, r.address_building_id): r for r in rows.scalars()}

    async def _catalog_defaults(self, type_ids: list[int]) -> dict[int, tuple[int | None, list[int], int | None]]:
        """Per report type: (primary, additional, reminder days), active users only, the
        primary never also additional."""
        items = await self.items_by_id(set(type_ids))
        rows = await self.db.execute(
            select(ChecklistItemDefaultAssignee.item_id, ChecklistItemDefaultAssignee.user_id)
            .where(ChecklistItemDefaultAssignee.item_id.in_(type_ids))
            .order_by(ChecklistItemDefaultAssignee.created_at, ChecklistItemDefaultAssignee.user_id))
        extra: dict[int, list[int]] = {i: [] for i in type_ids}
        for item_id, uid in rows.all():
            extra[item_id].append(uid)
        users = {i.default_primary_assignee_id for i in items.values()} | {u for v in extra.values() for u in v}
        active = await self._active_users({u for u in users if u is not None})
        result = {}
        for tid in type_ids:
            item = items[tid]
            primary = item.default_primary_assignee_id if item.default_primary_assignee_id in active else None
            result[tid] = (primary, [u for u in extra[tid] if u in active and u != primary], item.default_reminder_days)
        return result

    async def _active_users(self, ids: set[int]) -> set[int]:
        if not ids:
            return set()
        return set((await self.db.execute(select(User.id).where(User.id.in_(ids), User.is_active.is_(True)))).scalars())

    async def _check_assignees(self, primary: int | None, extra: list[int], *, new_only: set) -> None:
        """No user both primary and additional; newly chosen users must be active (users
        already assigned may stay, even if deactivated since)."""
        if primary is not None and primary in extra:
            raise report_error(422, "assignee_overlap", "A user cannot be both the primary and an additional assignee")
        new = {u for u in new_only if u is not None}
        missing = sorted(new - await self._active_users(new))
        if missing:
            raise report_error(422, "inactive_user", f"Users not found or inactive: {missing}")

    async def _current_cycle(self, report_id: int) -> ReportCycle:
        cycle = (await self.db.execute(select(ReportCycle).where(ReportCycle.report_id == report_id)
                                       .order_by(ReportCycle.cycle_no.desc()).limit(1))).scalar_one_or_none()
        if cycle is None:
            raise report_error(409, "no_cycle", "The report has no cycle")
        return cycle

    async def _new_cycle(self, report: PeriodicReport, start: date | None, end: date | None) -> ReportCycle:
        """Next cycle_no (the report row is locked by the caller); snapshot of the
        periodicity; an independent copy of the report's assignees."""
        last = await self.db.scalar(select(func.max(ReportCycle.cycle_no)).where(ReportCycle.report_id == report.id))
        now = _now()
        cycle = ReportCycle(report_id=report.id, cycle_no=(last or 0) + 1, start_date=start, end_date=end,
                            periodicity_value=report.periodicity_value, periodicity_unit=report.periodicity_unit,
                            primary_assignee_id=report.primary_assignee_id, created_at=now,
                            created_by_user_id=self.user.id)
        self.db.add(cycle)
        await self.db.flush()
        extra = (await self.report_assignee_ids([report.id]))[report.id]
        self.db.add_all([ReportCycleAssignee(cycle_id=cycle.id, user_id=uid, created_at=now,
                                             created_by_user_id=self.user.id) for uid in extra])
        await self.db.flush()
        return cycle

    @staticmethod
    def _start_date(option: str, chosen: date | None, previous: ReportCycle | None) -> date:
        if option == "today":
            return today_il()
        if option == "date":
            if chosen is None:
                raise report_error(422, "start_date_required", "Choose a start date")
            return chosen
        if previous is None or previous.end_date is None:
            raise report_error(422, "no_previous_end_date",
                               "The previous cycle has no end date; choose today or a date")
        return previous.end_date

    @staticmethod
    def _check_dates(start: date | None, end: date | None) -> None:
        if start is not None and end is not None and end < start:
            raise report_error(422, "end_before_start", "The end date cannot be before the start date")

    async def _flush_or_conflict(self) -> None:
        """A concurrent creation that hits a duplicate index becomes the same 409."""
        try:
            await self.db.flush()
        except IntegrityError as exc:
            await self.db.rollback()
            if any(name in str(exc.orig) for name in DUPLICATE_INDEXES):
                raise report_error(409, "report_conflicts",
                                   "Nothing was created: a report of the chosen type was created meanwhile",
                                   conflicts=[]) from exc
            raise

    async def _log(self, report_id: int, event: str, details: dict) -> None:
        await AuditService(self.db).log_action(self.user.id, event, PERIODIC_REPORT_AUDIT_ENTITY, str(report_id),
                                               details)
