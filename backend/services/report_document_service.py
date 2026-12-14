"""Documents of report cycles (Reports Module V8, sections 2.4 and 9.7).

Only the rules of reports; storing, deleting and listing are the shared
EntityDocumentService:

- a document belongs to one cycle (entity_type ``report_cycle``), never to the report; a
  report in preparation has no cycle and therefore no documents;
- documents are added to and deleted from the current cycle and past cycles alike; an
  archived report, folder or project is view only (the same guard as every other change);
- uploads and deletions are written to the report's history, with the cycle;
- the missing-document indicator is display only: every cycle without a document, current
  or past, of an active report with a periodicity (not archived).

For the future processes: a process step can place its own documents in the same cycle
through ``context_key`` of the shared service; the rules here do not depend on it.
"""
from __future__ import annotations

from collections.abc import Iterable

from fastapi import HTTPException, UploadFile
from sqlalchemy import exists, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.models.document import Document
from backend.models.periodic_report import LifecycleState, PeriodicReport, ReportCycle
from backend.services.entity_document_service import (
    DocumentOwner,
    DocumentView,
    EntityDocumentService,
    document_counts,
)
from backend.services.periodic_report_service import PERIODIC_REPORT_AUDIT_ENTITY, PeriodicReportService

REPORT_CYCLE_DOCUMENT_ENTITY = "report_cycle"


async def cycle_document_counts(db: AsyncSession, cycle_ids: Iterable[int]) -> dict[int, int]:
    return await document_counts(db, REPORT_CYCLE_DOCUMENT_ENTITY, cycle_ids)


def expects_documents(report: PeriodicReport) -> bool:
    return (report.archived_at is None and report.lifecycle_state == LifecycleState.ACTIVE
            and report.periodicity_value is not None)


def is_missing_document(report: PeriodicReport, document_count: int) -> bool:
    """For any cycle of the report, the current one or a past one."""
    return document_count == 0 and expects_documents(report)


async def past_cycles_missing_documents(db: AsyncSession, reports: Iterable[PeriodicReport],
                                        current: dict[int, ReportCycle]) -> dict[int, int]:
    """Report id -> how many of its past cycles miss a document; reports with none are left out.
    ``current``: report id -> its current cycle."""
    ids = [r.id for r in reports if expects_documents(r) and r.id in current]
    if not ids:
        return {}
    has_document = exists().where(Document.entity_type == REPORT_CYCLE_DOCUMENT_ENTITY,
                                  Document.entity_id == ReportCycle.id)
    rows = await db.execute(select(ReportCycle.report_id, func.count()).where(
        ReportCycle.report_id.in_(ids), ReportCycle.id.not_in([current[i].id for i in ids]), ~has_document)
        .group_by(ReportCycle.report_id))
    return {report_id: n for report_id, n in rows.all()}


class ReportDocumentService:
    """Access (view / manage) is checked by the routes, as for every report operation."""

    def __init__(self, db: AsyncSession, user):
        self.db = db
        self.reports = PeriodicReportService(db, user)
        self.documents = EntityDocumentService(db, user)

    async def _owner(self, report: PeriodicReport, cycle_id: int) -> DocumentOwner:
        cycle_no = await self.db.scalar(select(ReportCycle.cycle_no).where(
            ReportCycle.id == cycle_id, ReportCycle.report_id == report.id))
        if cycle_no is None:
            raise HTTPException(status_code=404, detail="Cycle not found")
        return DocumentOwner(entity_type=REPORT_CYCLE_DOCUMENT_ENTITY, entity_id=cycle_id,
                             storage_prefix=f"reports/{report.id}/cycles/{cycle_id}",
                             audit_entity=PERIODIC_REPORT_AUDIT_ENTITY, audit_entity_id=report.id,
                             audit_details={"cycle_id": cycle_id, "cycle_no": cycle_no})

    async def list(self, project_id: int, report_id: int, cycle_id: int) -> list[DocumentView]:
        report, _folder = await self.reports.get(project_id, report_id)
        return await self.documents.views(await self._owner(report, cycle_id))

    async def upload(self, project_id: int, report_id: int, cycle_id: int, files: list[UploadFile]) -> list[DocumentView]:
        # Checked without a lock first, so the report is not locked while the files travel to
        # the storage; then locked and checked again before the rows are written.
        report, _folder = await self.reports.writable(project_id, report_id, lock=False)
        owner = await self._owner(report, cycle_id)
        added = await self.documents.upload(owner, files,
                                            before_save=lambda: self.reports.writable(project_id, report_id))
        ids = {d.id for d in added}
        return [v for v in await self.documents.views(owner) if v.document.id in ids]

    async def delete(self, project_id: int, report_id: int, cycle_id: int, document_id: int) -> None:
        report, _folder = await self.reports.writable(project_id, report_id)
        await self.documents.delete(await self._owner(report, cycle_id), document_id)
