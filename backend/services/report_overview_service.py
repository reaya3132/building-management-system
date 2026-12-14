"""The all-reports view across projects - Reports Module V8, section 9.6 (read only).

- Visibility: only reports of PARENT projects the user may view
  (``report_access.viewable_project_ids``: every parent project with the global
  ``report_folder`` read or update, otherwise the projects where the user is the IAM
  ProjectManager). Filtering by visibility happens in the query, before paging.
- Validity bucket (display only), from the current cycle and the report's reminder
  days, reusing ``validity_color``:
    expired      active, end date before today
    due_soon     active, inside the reminder window (UI label: "מתוזמנים")
    valid        active, end date later than the window (or no reminder days, not ended)
    preparation  lifecycle state preparation
    no_end_date  inactive, tracking stopped, or a current cycle without an end date
  Archived reports have no bucket and are listed only when ``state=archived``.
- Counts per bucket follow the same filters without the bucket filter.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.models.building import Building
from backend.models.checklist_item import ChecklistItem
from backend.models.periodic_report import LifecycleState, PeriodicReport, ReportCycle
from backend.models.project import Project
from backend.models.report_folder import ReportFolder
from backend.services.report_document_service import (
    cycle_document_counts,
    is_missing_document,
    past_cycles_missing_documents,
)
from backend.services.report_periods import ValidityColor, today_il, validity_color


class Bucket:
    EXPIRED = "expired"
    DUE_SOON = "due_soon"
    VALID = "valid"
    PREPARATION = "preparation"
    NO_END_DATE = "no_end_date"

    ALL = (EXPIRED, DUE_SOON, VALID, PREPARATION, NO_END_DATE)


ARCHIVED_STATE = "archived"


def report_bucket(state: str, tracking_stopped: bool, end_date: date | None,
                  reminder_days: int | None, today: date) -> str | None:
    """The validity bucket of a report; None for an archived report (``state='archived'``)."""
    if state == ARCHIVED_STATE:
        return None
    if state == LifecycleState.PREPARATION:
        return Bucket.PREPARATION
    if state != LifecycleState.ACTIVE or tracking_stopped or end_date is None:
        return Bucket.NO_END_DATE
    color = validity_color(state, end_date, reminder_days, today)
    if color == ValidityColor.RED:
        return Bucket.EXPIRED
    if color == ValidityColor.YELLOW:
        return Bucket.DUE_SOON
    if color == ValidityColor.GREEN:
        return Bucket.VALID
    # gray with an end date = no reminder days: judged by the end date alone
    return Bucket.EXPIRED if today > end_date else Bucket.VALID


@dataclass
class OverviewRow:
    id: int
    name: str
    report_type_id: int
    report_type_name: str
    project_id: int
    project_name: str
    building_id: int | None
    building_name: str | None
    folder_id: int
    folder_name: str
    state: str
    tracking_stopped: bool
    cycle_start: date | None
    cycle_end: date | None
    bucket: str | None
    days_to_end: int | None
    periodicity_value: int | None = None
    periodicity_unit: str | None = None
    cycle_count: int = 0
    missing_document: bool = False       # in the current cycle
    past_cycles_missing_documents: int = 0


@dataclass
class OverviewFilters:
    project_id: int | None = None
    report_type_item_id: int | None = None
    folder_id: int | None = None
    building_id: int | None = None
    state: str | None = None
    bucket: str | None = None
    end_from: date | None = None
    end_to: date | None = None
    q: str | None = None


def _counts(rows: list[OverviewRow]) -> dict[str, int]:
    counts = {b: 0 for b in Bucket.ALL}
    for r in rows:
        if r.bucket is not None:
            counts[r.bucket] += 1
    return counts


class ReportOverviewService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def _current_cycles(self, report_ids: list[int]) -> dict[int, ReportCycle]:
        """The current cycle (highest cycle_no) of each report."""
        if not report_ids:
            return {}
        latest = (select(ReportCycle.report_id, func.max(ReportCycle.cycle_no).label("no"))
                  .where(ReportCycle.report_id.in_(report_ids)).group_by(ReportCycle.report_id).subquery())
        rows = await self.db.execute(select(ReportCycle).join(
            latest, (latest.c.report_id == ReportCycle.report_id) & (latest.c.no == ReportCycle.cycle_no)))
        return {c.report_id: c for c in rows.scalars()}

    async def _cycle_counts(self, report_ids: list[int]) -> dict[int, int]:
        if not report_ids:
            return {}
        rows = await self.db.execute(select(ReportCycle.report_id, func.count()).where(
            ReportCycle.report_id.in_(report_ids)).group_by(ReportCycle.report_id))
        return {rid: n for rid, n in rows.all()}

    async def _rows(self, project_ids: set[int] | None, *, include_archived: bool,
                    project_id: int | None = None, today: date) -> list[OverviewRow]:
        """Every visible report (archived ones only when asked), with its current cycle."""
        stmt = (select(PeriodicReport, ReportFolder.name, Project.id, Project.name, Building.name, ChecklistItem.name)
                .join(ReportFolder, ReportFolder.id == PeriodicReport.folder_id)
                .join(Project, Project.id == ReportFolder.project_id)
                .join(ChecklistItem, ChecklistItem.id == PeriodicReport.report_type_item_id)
                .outerjoin(Building, Building.id == PeriodicReport.address_building_id)
                .where(Project.is_parent_project.is_(True)))
        if project_ids is not None:
            if not project_ids:
                return []
            stmt = stmt.where(Project.id.in_(project_ids))
        if project_id is not None:
            stmt = stmt.where(Project.id == project_id)
        if not include_archived:
            stmt = stmt.where(PeriodicReport.archived_at.is_(None))
        found = (await self.db.execute(stmt)).all()
        cycles = await self._current_cycles([r[0].id for r in found])
        cycle_counts = await self._cycle_counts([r[0].id for r in found])
        document_counts = await cycle_document_counts(self.db, [c.id for c in cycles.values()])
        past_missing = await past_cycles_missing_documents(self.db, [r[0] for r in found], cycles)
        rows = []
        for report, folder_name, pid, pname, bname, tname in found:
            cycle = cycles.get(report.id)
            state = ARCHIVED_STATE if report.archived_at is not None else report.lifecycle_state
            stopped = report.tracking_stopped_at is not None
            documents = document_counts.get(cycle.id, 0) if cycle else 0
            end = cycle.end_date if cycle else None
            bucket = report_bucket(state, stopped, end, report.reminder_days, today)
            rows.append(OverviewRow(
                id=report.id, name=report.name, report_type_id=report.report_type_item_id,
                report_type_name=tname, project_id=pid, project_name=pname,
                building_id=report.address_building_id, building_name=bname,
                folder_id=report.folder_id, folder_name=folder_name, state=state, tracking_stopped=stopped,
                cycle_start=cycle.start_date if cycle else None, cycle_end=end, bucket=bucket,
                days_to_end=(end - today).days if end is not None else None,
                periodicity_value=report.periodicity_value, periodicity_unit=report.periodicity_unit,
                cycle_count=cycle_counts.get(report.id, 0),
                missing_document=cycle is not None and is_missing_document(report, documents),
                past_cycles_missing_documents=past_missing.get(report.id, 0)))
        return rows

    async def list_reports(self, project_ids: set[int] | None, f: OverviewFilters, *, sort: str,
                           page: int, page_size: int, today: date | None = None
                           ) -> tuple[list[OverviewRow], int, dict[str, int], list[tuple[int, str]],
                                      list[tuple[int, str]]]:
        today = today or today_il()
        rows = await self._rows(project_ids, include_archived=f.state == ARCHIVED_STATE,
                                project_id=f.project_id, today=today)
        q = (f.q or "").strip().casefold()
        # filter choices: the report types of the visible reports, before any other filter
        listed = [r for r in rows if r.state != ARCHIVED_STATE or f.state == ARCHIVED_STATE]
        types = sorted({(r.report_type_id, r.report_type_name) for r in listed}, key=lambda t: (t[1].casefold(), t[0]))
        buildings = sorted({(r.building_id, r.building_name or "") for r in listed if r.building_id is not None},
                           key=lambda b: (b[1].casefold(), b[0]))

        def keep(r: OverviewRow) -> bool:
            if f.state is not None and r.state != f.state:
                return False
            if f.state is None and r.state == ARCHIVED_STATE:
                return False
            if f.report_type_item_id is not None and r.report_type_id != f.report_type_item_id:
                return False
            if f.folder_id is not None and r.folder_id != f.folder_id:
                return False
            if f.building_id is not None and r.building_id != f.building_id:
                return False
            if f.end_from is not None and (r.cycle_end is None or r.cycle_end < f.end_from):
                return False
            if f.end_to is not None and (r.cycle_end is None or r.cycle_end > f.end_to):
                return False
            if q and not any(q in (s or "").casefold() for s in
                             (r.name, r.report_type_name, r.project_name, r.building_name, r.folder_name)):
                return False
            return True

        matched = [r for r in rows if keep(r)]
        counts = _counts(matched)
        if f.bucket is not None:
            matched = [r for r in matched if r.bucket == f.bucket]
        if sort == "name":
            matched.sort(key=lambda r: (r.name.casefold(), r.id))
        else:
            # end date (ascending, or descending for "-end_date"), reports without one last
            sign = -1 if sort == "-end_date" else 1
            matched.sort(key=lambda r: (r.cycle_end is None,
                                        sign * r.cycle_end.toordinal() if r.cycle_end else 0,
                                        r.name.casefold(), r.id))
        start = (page - 1) * page_size
        return matched[start:start + page_size], len(matched), counts, types, buildings

    async def project_summaries(self, project_ids: set[int] | None, *, include_archived: bool,
                                today: date | None = None):
        """Per visible parent project: (project, active folder count, report count, counts)."""
        today = today or today_il()
        stmt = select(Project).where(Project.is_parent_project.is_(True))
        if project_ids is not None:
            if not project_ids:
                return []
            stmt = stmt.where(Project.id.in_(project_ids))
        if not include_archived:
            stmt = stmt.where(Project.is_active.is_(True))
        projects = list((await self.db.execute(stmt.order_by(Project.name, Project.id))).scalars())
        if not projects:
            return []
        ids = {p.id for p in projects}
        folders = (await self.db.execute(select(ReportFolder.project_id).where(
            ReportFolder.project_id.in_(ids), ReportFolder.archived_at.is_(None)))).scalars().all()
        rows = await self._rows(ids, include_archived=False, today=today)
        result = []
        for p in projects:
            mine = [r for r in rows if r.project_id == p.id]
            result.append((p, sum(1 for pid in folders if pid == p.id), len(mine), _counts(mine)))
        return result
