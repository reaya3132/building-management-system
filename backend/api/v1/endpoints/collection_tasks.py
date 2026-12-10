"""Collection (גבייה) tasks API — mounted at /api/v1/collection-tasks.

Thin layer: parsing, calling ``CollectionTaskService`` and mapping to schemas.
Access follows the regular tasks exactly: the same IAM decorator where the
regular endpoints use one (create, restore, files) and the shared
``services/task_access`` rules everywhere else. Chat messages reuse the shared ``/tasks/{id}/messages``
endpoints (which apply the collection access rules for collection tasks);
task-level files are served here so they follow collection permissions.

Static paths are declared before ``/{task_id}`` so they are never parsed as ids.
"""
from __future__ import annotations

import io
import json
from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo
from typing import Literal
from urllib.parse import quote

from fastapi import APIRouter, Depends, File, HTTPException, Query, Response, UploadFile
from starlette.datastructures import Headers
from pydantic import TypeAdapter, ValidationError

from backend.api.v1.endpoints.tasks import (
    _delete_stored_file,
    _load_active_assignees,
    _mark_task_chat_read,
    _save_upload_file,
    _unread_message_counts,
)
from backend.core.deps import DBSessionDep, get_current_user
from backend.iam.decorators import require_permission
from backend.iam.enums import ResourceType
from backend.models.collection_task import (
    COLLECTION_AUDIT_ENTITY,
    CollectionAmountAdjustment,
    CollectionEvent,
    CollectionLedgerItem,
    CollectionType,
)
from backend.models.project import Project
from backend.core.config import settings
from backend.models.task import Task, TaskAttachment, TaskKind
from backend.repositories.collection_task_repository import CollectionFilters, CollectionTaskRepository
from backend.repositories.project_repository import ProjectRepository
from backend.repositories.notification_repository import NotificationRepository
from backend.repositories.user_repository import UserRepository
from backend.schemas.collection_task import (
    AdjustmentCreate,
    AdjustmentOut,
    AdjustmentVatUpdate,
    AdjustmentResult,
    AuditEntryOut,
    AuditPage,
    BillingMonth,
    CollectionStatusLiteral,
    CollectionSummary,
    CollectionTaskCreate,
    CollectionTaskDetail,
    CollectionTaskListItem,
    CollectionTaskPage,
    CollectionTaskUpdate,
    CollectionUnreadSummary,
    InitialAmountResult,
    InitialAmountUpdate,
    LedgerItemCreate,
    LedgerItemOut,
    LedgerItemResult,
    LedgerItemUpdate,
    MonthCount,
    MonthCounts,
    MoveMonthIn,
    ProjectBrief,
    ProjectOption,
    StatementRequest,
    StatusIn,
    StatusSummary,
    UserBrief,
    VatFields,
    VatRateOut,
)
from backend.schemas.notification import NotificationOut
from backend.schemas.task import TaskAttachmentOut
from backend.services.audit_service import AuditService
from backend.services.collection_task_service import (
    collection_error,
    STATUS_TO_STORED,
    CollectionTaskService,
    _assignee_ids,
    display_status,
)
from backend.services.collection_statement_pdf import StatementLine, render_statement_pdf
from backend.services.company_assets import load_company_logo, load_company_stamp
from backend.services.file_url_resolver import resolve_stored_file_url
from backend.services.vat import VatBreakdown, current_vat_rate, sum_breakdowns, vat_breakdown
from backend.api.v1.endpoints.notifications import _to_out as _notification_to_out

router = APIRouter()

COLLECTION = ResourceType.COLLECTION_TASK.value


async def _resolve_assignees(db, assignee_ids: list[int]):
    """Active users for the ids (primary first) — the regular tasks' loader."""
    return await _load_active_assignees(UserRepository(db), list(dict.fromkeys(assignee_ids)))

_month_adapter = TypeAdapter(BillingMonth)


# ── mapping ──────────────────────────────────────────────────────────────────

def _user_brief(user) -> UserBrief:
    return UserBrief(id=user.id, full_name=user.full_name, avatar_url=getattr(user, "avatar_url", None))


def _assignees_out(task: Task) -> list[UserBrief]:
    by_id = {u.id: u for u in (task.assignees or [])}
    return [_user_brief(by_id[uid]) for uid in _assignee_ids(task) if uid in by_id]


def _project_brief(project: Project, parent_name: str | None) -> ProjectBrief:
    return ProjectBrief(id=project.id, name=project.name,
                        relation_project=project.relation_project, parent_name=parent_name)


def _list_item(task, details, project, parent_name, total, unread: int) -> CollectionTaskListItem:
    return CollectionTaskListItem(
        id=task.id,
        title=task.title,
        status=display_status(task.status),
        collection_type=details.collection_type,
        billing_month=details.billing_month,
        project=_project_brief(project, parent_name),
        assignees=_assignees_out(task),
        total_amount=total,
        is_archived=task.is_archived,
        unread_messages_count=unread,
        created_at=task.created_at,
        updated_at=task.updated_at,
    )


def _adjustment_out(adj: CollectionAmountAdjustment) -> AdjustmentOut:
    author = adj.created_by_user
    vat, _ = _vat_fields(adj.amount, adj.vat_included, adj.vat_rate)
    return AdjustmentOut(id=adj.id, amount=adj.amount, note=adj.note,
                         created_by=_user_brief(author) if author else None, created_at=adj.created_at,
                         **vat.model_dump())


def _vat_fields(amount, vat_included, vat_rate) -> tuple[VatFields, VatBreakdown]:
    b = vat_breakdown(amount, vat_included, vat_rate)
    return VatFields(vat_included=vat_included, vat_rate=vat_rate, net_amount=b.net, vat_amount=b.vat,
                     gross_amount=b.gross), b


def _initial_vat(details) -> VatFields:
    return _vat_fields(details.initial_amount, details.initial_vat_included, details.initial_vat_rate)[0]


def _item_out(item: CollectionLedgerItem) -> LedgerItemOut:
    vat, _ = _vat_fields(item.amount, item.vat_included, item.vat_rate)
    return LedgerItemOut(
        id=item.id, subject=item.subject, amount=item.amount, sort_order=item.sort_order,
        created_by_user_id=item.created_by_user_id, updated_by_user_id=item.updated_by_user_id,
        created_at=item.created_at, updated_at=item.updated_at,
        archived_at=item.archived_at, archived_by_user_id=item.archived_by_user_id,
        **vat.model_dump(),
    )


async def _detail(db, user, task_id: int) -> CollectionTaskDetail:
    repo = CollectionTaskRepository(db)
    task = await repo.get_task(task_id)
    details = await repo.get_details(task_id)
    project, parent_name = await repo.get_project_brief(details.project_id)
    unread = (await _unread_message_counts(db, user.id, [task_id])).get(task_id, 0)
    base = _list_item(task, details, project, parent_name, await repo.total_for(task_id), unread)
    items = await repo.list_ledger_items(task_id)
    single = details.collection_type == CollectionType.SINGLE
    # Ledger: VAT totals of the active items (None when any has no known VAT).
    ledger_vat = None if single else sum_breakdowns(
        [vat_breakdown(i.amount, i.vat_included, i.vat_rate) for i in items if i.archived_at is None])
    return CollectionTaskDetail(
        **base.model_dump(),
        description=task.description,
        has_messages=await repo.has_messages(task_id),
        initial_amount=details.initial_amount,
        initial_vat=_initial_vat(details) if single and details.initial_amount is not None else None,
        total_net_amount=ledger_vat.net if ledger_vat else None,
        total_vat_amount=ledger_vat.vat if ledger_vat else None,
        adjustments=[_adjustment_out(a) for a in await repo.list_adjustments(task_id)],
        ledger_items=[_item_out(i) for i in items],
        attachments=[
            TaskAttachmentOut(id=a.id, file_name=a.file_name or "", file_url=resolve_stored_file_url(a.file_path))
            for a in (task.attachments or [])
        ],
        created_by_user_id=task.created_by_user_id,
        completed_at=task.completed_at,
        archived_at=task.archived_at,
    )


def _parse_month(value: str | None):
    if value is None:
        return None
    try:
        return _month_adapter.validate_python(value)
    except ValidationError:
        raise HTTPException(status_code=422, detail={"code": "invalid_month", "message": "month must be YYYY-MM"})


def _filters(
    user,
    month: str | None,
    status: list[CollectionStatusLiteral] | None,
    project_id: int | None,
    collection_type: str | None,
    assignee_id: int | None,
    archived: str,
    search: str | None,
) -> CollectionFilters:
    return CollectionFilters(
        month=_parse_month(month),
        statuses=[STATUS_TO_STORED[s] for s in (status or [])],
        project_id=project_id,
        collection_type=collection_type,
        # As in the regular lists, filtering by another user is an Admin tool.
        assignee_id=assignee_id if user.role == "Admin" else None,
        archived=archived,
        search=search or None,
    )


# ── module-level endpoints (declared before /{task_id}) ──────────────────────

@router.get("/", response_model=CollectionTaskPage)
async def list_collection_tasks(
    db: DBSessionDep,
    user=Depends(require_permission("read", COLLECTION, project_id_param=None)),
    month: str = Query(..., description="Billing month, YYYY-MM"),
    status: list[CollectionStatusLiteral] | None = Query(None),
    project_id: int | None = Query(None),
    collection_type: Literal["single", "ledger"] | None = Query(None),
    assignee_id: int | None = Query(None, description="Admin only"),
    archived: Literal["false", "true", "all"] = Query("false"),
    search: str | None = Query(None, max_length=255),
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=200),
):
    filters = _filters(user, month, status, project_id, collection_type, assignee_id, archived, search)
    rows, total = await CollectionTaskRepository(db).list_page(filters, user, page=page, page_size=page_size)
    unread = await _unread_message_counts(db, user.id, [row[0].id for row in rows])
    return CollectionTaskPage(
        items=[_list_item(*row, unread.get(row[0].id, 0)) for row in rows],
        total=total, page=page, page_size=page_size,
    )


@router.get("/summary", response_model=CollectionSummary)
async def collection_summary(
    db: DBSessionDep,
    user=Depends(require_permission("read", COLLECTION, project_id_param=None)),
    month: str = Query(...),
    status: list[CollectionStatusLiteral] | None = Query(None),
    project_id: int | None = Query(None),
    collection_type: Literal["single", "ledger"] | None = Query(None),
    assignee_id: int | None = Query(None),
    archived: Literal["false", "true", "all"] = Query("false"),
    search: str | None = Query(None, max_length=255),
):
    filters = _filters(user, month, status, project_id, collection_type, assignee_id, archived, search)
    by_status = {s: StatusSummary() for s in STATUS_TO_STORED}
    for stored, count, total in await CollectionTaskRepository(db).summary(filters, user):
        bucket = by_status[display_status(stored)]
        bucket.count += count
        bucket.total_amount += total
    return CollectionSummary(
        by_status=by_status,
        count=sum(b.count for b in by_status.values()),
        total_amount=sum((b.total_amount for b in by_status.values()), StatusSummary().total_amount),
    )


@router.get("/unread-summary", response_model=CollectionUnreadSummary)
async def collection_unread_summary(db: DBSessionDep, user=Depends(require_permission("read", COLLECTION, project_id_param=None))):
    """Unread chat messages on collection tasks the user is assigned to.
    Separate from the regular /tasks/unread-summary counter."""
    total, tasks = await CollectionTaskRepository(db).unread_summary(user.id)
    return CollectionUnreadSummary(total_unread=total, task_count=tasks)


@router.get("/month-counts", response_model=MonthCounts)
async def collection_month_counts(
    db: DBSessionDep,
    user=Depends(require_permission("read", COLLECTION, project_id_param=None)),
    year: int = Query(..., ge=2000, le=2100),
):
    """Not-closed (open + in progress) tasks in each month of ``year``, for the
    month navigator. Independent of the page filters; computed, never stored."""
    not_closed = [STATUS_TO_STORED["open"], STATUS_TO_STORED["in_progress"]]
    counts = await CollectionTaskRepository(db).month_counts(year, not_closed, user)
    months = [date(year, m, 1) for m in range(1, 13)]
    return MonthCounts(year=year, months=[MonthCount(month=m, count=counts.get(m, 0)) for m in months])


@router.get("/notifications", response_model=list[NotificationOut])
async def collection_notifications(
    db: DBSessionDep,
    user=Depends(require_permission("read", COLLECTION, project_id_param=None)),
    unread_only: bool = Query(False),
    limit: int = Query(100, ge=1, le=200),
    offset: int = Query(0, ge=0),
):
    """The user's notifications about collection tasks (kept out of the general center)."""
    items = await NotificationRepository(db).list_for_user(
        user.id, unread_only=unread_only, limit=limit, offset=offset, task_kind=TaskKind.COLLECTION
    )
    return [_notification_to_out(n) for n in items]


@router.get("/notifications/unread-count")
async def collection_notifications_unread_count(db: DBSessionDep, user=Depends(require_permission("read", COLLECTION, project_id_param=None))):
    return {"count": await NotificationRepository(db).count_unread(user.id, task_kind=TaskKind.COLLECTION)}


@router.get("/vat-rate", response_model=VatRateOut)
async def get_vat_rate(user=Depends(get_current_user)):
    """The VAT rate in force now (VAT_RATE), for form previews only — the server
    freezes the rate itself whenever an amount is saved."""
    return VatRateOut(vat_rate=current_vat_rate())


@router.get("/default-assignees", response_model=list[UserBrief])
async def get_default_assignees(db: DBSessionDep, user=Depends(get_current_user)):
    """Users to pre-select in the new-task form (COLLECTION_DEFAULT_ASSIGNEE_EMAILS).
    A suggestion only: nothing is enforced on create, and a configured address with
    no active user is left out."""
    emails = settings.COLLECTION_DEFAULT_ASSIGNEE_EMAILS
    users = await UserRepository(db).active_by_emails(emails)
    return [_user_brief(u) for u in users]


@router.get("/project-options", response_model=list[ProjectOption])
async def collection_project_options(db: DBSessionDep, user=Depends(require_permission("read", COLLECTION, project_id_param=None))):
    """Projects for the picker: parents and sub-projects (via relation_project).
    Inactive parents appear only to group active sub-projects (is_active=false)."""
    return [
        ProjectOption(id=p.id, name=p.name, relation_project=p.relation_project,
                      is_parent_project=bool(p.is_parent_project), is_active=bool(p.is_active))
        for p in await ProjectRepository(db).project_options()
    ]


@router.post("/", response_model=CollectionTaskDetail, status_code=201)
async def create_collection_task(
    data: CollectionTaskCreate,
    db: DBSessionDep,
    user=Depends(require_permission("write", COLLECTION, project_id_param=None)),
):
    assignees = await _resolve_assignees(db, data.assignee_ids)
    task_id = await CollectionTaskService(db, user).create(data, assignees)
    return await _detail(db, user, task_id)


# ── per-task endpoints ───────────────────────────────────────────────────────

@router.get("/{task_id}", response_model=CollectionTaskDetail)
async def get_collection_task(task_id: int, db: DBSessionDep, user=Depends(get_current_user)):
    """Full details. Opening the task reads its chat (clears this user's unread)."""
    await CollectionTaskService(db, user).load_for_view(task_id)
    await NotificationRepository(db).mark_task_messages_read(user.id, task_id)
    await _mark_task_chat_read(db, task_id, user.id)
    return await _detail(db, user, task_id)


@router.get("/{task_id}/history", response_model=AuditPage)
async def get_collection_task_history(
    task_id: int,
    db: DBSessionDep,
    user=Depends(get_current_user),
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=200),
):
    await CollectionTaskService(db, user).load_for_view(task_id)
    rows, total = await CollectionTaskRepository(db).history(task_id, page=page, page_size=page_size)
    return AuditPage(
        items=[
            AuditEntryOut(id=log.id, action=log.action, user_id=log.user_id, user_name=name,
                          details=json.loads(log.details) if log.details else None, created_at=log.created_at)
            for log, name in rows
        ],
        total=total, page=page, page_size=page_size,
    )


@router.get("/{task_id}/ledger-items", response_model=list[LedgerItemOut])
async def list_collection_ledger_items(
    task_id: int, db: DBSessionDep, user=Depends(get_current_user),
    include_archived: bool = Query(False),
):
    await CollectionTaskService(db, user).load_for_view(task_id)
    items = await CollectionTaskRepository(db).list_ledger_items(task_id, include_archived=include_archived)
    return [_item_out(i) for i in items]


async def _render_statement(task_id: int, data: StatementRequest, db, user) -> tuple[bytes, date]:
    """The statement PDF and its billing month. The lines come from the export
    window — the active items, possibly edited for this document — and are
    rendered as sent; nothing is written to the ledger. The total is recomputed
    here from those lines."""
    await CollectionTaskService(db, user).load_for_view(task_id)
    repo = CollectionTaskRepository(db)
    details = await repo.get_details(task_id)
    if details.collection_type != CollectionType.LEDGER:
        raise collection_error(409, "wrong_collection_type", "A statement is available for ledger tasks only")
    project, parent_name = await repo.get_project_brief(details.project_id)
    # VAT per line, never trusting a rate from the client: a line taken from a ledger
    # item uses that item's frozen rate (the current rate only if the item has none
    # yet); a line added in the export window uses the current rate.
    items = {i.id: i for i in await repo.list_ledger_items(task_id)}
    rate_now = current_vat_rate()
    breakdowns = []
    for line in data.items:
        if line.item_id is None:
            included = True if line.vat_included is None else line.vat_included
            rate = rate_now
        else:
            item = items.get(line.item_id)
            if item is None or item.archived_at is not None:
                raise collection_error(422, "statement_item_not_found",
                                       "A statement line refers to a ledger item that is not active in this task",
                                       item_id=line.item_id)
            included = item.vat_included if line.vat_included is None else line.vat_included
            rate = (item.vat_rate if item.vat_rate is not None else rate_now) if included is not None else None
        breakdowns.append(vat_breakdown(line.amount, included, rate))
    lines = [StatementLine(subject=line.subject, amount=b.gross) for line, b in zip(data.items, breakdowns)]
    totals = sum_breakdowns(breakdowns)
    # The building's address; a sub-project without one uses its parent's.
    building = project
    if not (building.address or building.city) and project.relation_project:
        building = await db.get(Project, project.relation_project) or project
    address = ", ".join(part.strip() for part in (building.address, building.city) if part and part.strip())
    content = render_statement_pdf(
        billing_month=details.billing_month,
        project=f"{parent_name} › {project.name}" if parent_name else project.name,
        lines=lines,
        total=totals.gross,
        net_total=totals.net,
        vat_total=totals.vat,
        address=address or None,
        company_phone=settings.COMPANY_PHONE,
        stamp_source=await load_company_stamp(),
        logo_source=await load_company_logo(),
    )
    return content, details.billing_month


@router.post("/{task_id}/statement.pdf")
async def export_collection_statement(task_id: int, data: StatementRequest, db: DBSessionDep,
                                      user=Depends(get_current_user)):
    """PDF statement of a ledger task (ledger only), for the preview and the
    download. Nothing is stored."""
    content, billing_month = await _render_statement(task_id, data, db, user)
    filename = quote(f"statement_{task_id}_{billing_month:%Y-%m}.pdf")
    return Response(content=content, media_type="application/pdf",
                    headers={"Content-Disposition": f"inline; filename*=UTF-8''{filename}"})


def _export_time() -> datetime:
    try:
        return datetime.now(ZoneInfo("Asia/Jerusalem"))
    except Exception:  # no time-zone database on this host
        return datetime.now(timezone.utc)


@router.post("/{task_id}/statement-attachment", response_model=TaskAttachmentOut, status_code=201)
async def save_collection_statement(
    task_id: int,
    data: StatementRequest,
    db: DBSessionDep,
    user=Depends(require_permission("write", COLLECTION, resource_id_param="task_id", project_id_param=None)),
):
    """Stores the exported statement as a new file of the task, named with the
    export date and time. Every export adds a file; it is a regular attachment,
    so it is listed, opened and deleted like any other."""
    task = await CollectionTaskService(db, user).load_for_manage(task_id)
    content, billing_month = await _render_statement(task_id, data, db, user)
    name = f"פירוט-חיובים-{billing_month:%Y-%m}-{_export_time():%Y-%m-%d_%H-%M}.pdf"
    upload = UploadFile(file=io.BytesIO(content), filename=name,
                        headers=Headers({"content-type": "application/pdf"}))
    stored_path, original_name = await _save_upload_file(upload, "task_attachments")
    attachment = TaskAttachment(file_path=stored_path, file_name=original_name)
    task.attachments.append(attachment)
    await db.flush()
    await AuditService(db).log_action(user.id, CollectionEvent.ATTACHMENT_ADDED, COLLECTION_AUDIT_ENTITY,
                                      str(task.id), {"attachment_id": attachment.id, "file_name": original_name,
                                                     "source": "statement_export"})
    return TaskAttachmentOut(id=attachment.id, file_name=original_name,
                             file_url=resolve_stored_file_url(stored_path))


@router.patch("/{task_id}", response_model=CollectionTaskDetail)
async def update_collection_task(task_id: int, data: CollectionTaskUpdate, db: DBSessionDep,
                                 user=Depends(get_current_user)):
    new_assignees = None
    if data.assignee_ids is not None and user.role == "Admin":
        new_assignees = await _resolve_assignees(db, data.assignee_ids)
    await CollectionTaskService(db, user).update(task_id, data, new_assignees)
    return await _detail(db, user, task_id)


@router.post("/{task_id}/move-month", response_model=CollectionTaskDetail)
async def move_collection_task_month(task_id: int, data: MoveMonthIn, db: DBSessionDep,
                                     user=Depends(get_current_user)):
    await CollectionTaskService(db, user).move_month(task_id, data.billing_month, data.reason)
    return await _detail(db, user, task_id)


@router.post("/{task_id}/status", response_model=CollectionTaskDetail)
async def set_collection_task_status(task_id: int, data: StatusIn, db: DBSessionDep,
                                     user=Depends(get_current_user)):
    await CollectionTaskService(db, user).set_status(task_id, data.status)
    return await _detail(db, user, task_id)


@router.post("/{task_id}/archive", response_model=CollectionTaskDetail)
async def archive_collection_task(task_id: int, db: DBSessionDep, user=Depends(get_current_user)):
    await CollectionTaskService(db, user).set_archived(task_id, True)
    return await _detail(db, user, task_id)


@router.post("/{task_id}/unarchive", response_model=CollectionTaskDetail)
async def unarchive_collection_task(
    task_id: int,
    db: DBSessionDep,
    user=Depends(require_permission("update", COLLECTION, resource_id_param="task_id", project_id_param=None)),
):
    await CollectionTaskService(db, user).set_archived(task_id, False)
    return await _detail(db, user, task_id)


@router.post("/{task_id}/adjustments", response_model=AdjustmentResult, status_code=201)
async def add_collection_adjustment(task_id: int, data: AdjustmentCreate, db: DBSessionDep,
                                    user=Depends(get_current_user)):
    adjustment = await CollectionTaskService(db, user).add_adjustment(task_id, data)
    total = await CollectionTaskRepository(db).total_for(task_id)
    return AdjustmentResult(adjustment=_adjustment_out(adjustment), total_amount=total)


@router.patch("/{task_id}/adjustments/{adjustment_id}", response_model=AdjustmentResult)
async def update_collection_adjustment_vat(task_id: int, adjustment_id: int, data: AdjustmentVatUpdate,
                                           db: DBSessionDep, user=Depends(get_current_user)):
    """Only the VAT choice of an adjustment can change (never its amount or note)."""
    adjustment = await CollectionTaskService(db, user).update_adjustment_vat(task_id, adjustment_id, data)
    total = await CollectionTaskRepository(db).total_for(task_id)
    return AdjustmentResult(adjustment=_adjustment_out(adjustment), total_amount=total)


@router.patch("/{task_id}/initial-amount", response_model=InitialAmountResult)
async def update_collection_initial_amount(task_id: int, data: InitialAmountUpdate, db: DBSessionDep,
                                           user=Depends(get_current_user)):
    await CollectionTaskService(db, user).update_initial_amount(task_id, data)
    repo = CollectionTaskRepository(db)
    details = await repo.get_details(task_id)
    return InitialAmountResult(initial_amount=details.initial_amount, initial_vat=_initial_vat(details),
                               total_amount=await repo.total_for(task_id))


@router.post("/{task_id}/ledger-items", response_model=LedgerItemResult, status_code=201)
async def add_collection_ledger_item(task_id: int, data: LedgerItemCreate, db: DBSessionDep,
                                     user=Depends(get_current_user)):
    item = await CollectionTaskService(db, user).add_ledger_item(task_id, data)
    total = await CollectionTaskRepository(db).total_for(task_id)
    return LedgerItemResult(item=_item_out(item), total_amount=total)


@router.patch("/{task_id}/ledger-items/{item_id}", response_model=LedgerItemResult)
async def update_collection_ledger_item(task_id: int, item_id: int, data: LedgerItemUpdate,
                                        db: DBSessionDep, user=Depends(get_current_user)):
    item = await CollectionTaskService(db, user).update_ledger_item(task_id, item_id, data)
    total = await CollectionTaskRepository(db).total_for(task_id)
    return LedgerItemResult(item=_item_out(item), total_amount=total)


@router.post("/{task_id}/ledger-items/{item_id}/archive", response_model=LedgerItemResult)
async def archive_collection_ledger_item(task_id: int, item_id: int, db: DBSessionDep,
                                         user=Depends(get_current_user)):
    item = await CollectionTaskService(db, user).archive_ledger_item(task_id, item_id)
    total = await CollectionTaskRepository(db).total_for(task_id)
    return LedgerItemResult(item=_item_out(item), total_amount=total)


@router.post("/{task_id}/attachments", response_model=TaskAttachmentOut, status_code=201)
async def upload_collection_attachment(
    task_id: int,
    db: DBSessionDep,
    user=Depends(require_permission("write", COLLECTION, resource_id_param="task_id", project_id_param=None)),
    file: UploadFile = File(...),
):
    task = await CollectionTaskService(db, user).load_for_manage(task_id)
    stored_path, original_name = await _save_upload_file(file, "task_attachments")
    attachment = TaskAttachment(file_path=stored_path, file_name=original_name)
    task.attachments.append(attachment)
    await db.flush()
    await AuditService(db).log_action(user.id, CollectionEvent.ATTACHMENT_ADDED, COLLECTION_AUDIT_ENTITY,
                                      str(task.id), {"attachment_id": attachment.id, "file_name": original_name})
    return TaskAttachmentOut(id=attachment.id, file_name=original_name,
                             file_url=resolve_stored_file_url(stored_path))


@router.delete("/{task_id}/attachments/{attachment_id}", status_code=204)
async def delete_collection_attachment(
    task_id: int,
    attachment_id: int,
    db: DBSessionDep,
    user=Depends(require_permission("update", COLLECTION, resource_id_param="task_id", project_id_param=None)),
):
    """Same rule as a regular task's file: Admin or the primary assignee.
    Files are not financial records; the removal is recorded in the history."""
    task = await CollectionTaskService(db, user).get_task(task_id)
    if user.role != "Admin" and task.assigned_to_user_id != user.id:
        raise HTTPException(status_code=403, detail="Access denied.")
    attachment = next((a for a in (task.attachments or []) if a.id == attachment_id), None)
    if attachment is None:
        raise HTTPException(status_code=404, detail="Attachment not found")
    await _delete_stored_file(attachment.file_path)
    await AuditService(db).log_action(user.id, CollectionEvent.ATTACHMENT_DELETED, COLLECTION_AUDIT_ENTITY,
                                      str(task.id), {"attachment_id": attachment.id,
                                                     "file_name": attachment.file_name})
    task.attachments.remove(attachment)  # delete-orphan cascade removes the row
    await db.flush()
    return None
