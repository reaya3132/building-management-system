"""Business rules for the reports checklist catalog (folder types and report types).

Spec: Reports Module - Version 8, sections 2.1 and 3, decisions 19 and 20.
Access is checked by the routes (read / update on the module of the type); this service
applies the catalog rules:

- the type must be one of CHECKLIST_TYPES (defined in code);
- one name per type after normalization, archived items included;
- a type with ``name_locked`` (folder types) keeps its name after creation;
- report defaults (primary assignee, reminder days, default assignees) only on a
  type with ``has_report_defaults``; every chosen user must be active;
- items are archived and restored, never deleted;
- links (a report type's folder types, many-to-many) are managed from the type that
  declares ``links_to``: every linked item must exist, be of that type and module;
  a new link to an archived item, or on an archived item, is refused; existing links
  are kept when either side is archived; each change is logged with what was added
  and removed;
- every change is written to ``audit_logs`` (entity='checklist_item') with the
  before / after values.

The request session commits (backend.db.session.get_db); the service only flushes.
"""
from __future__ import annotations

import re

from fastapi import HTTPException
from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from backend.models.audit_log import AuditLog
from backend.models.checklist_item import (
    CHECKLIST_ITEM_AUDIT_ENTITY,
    CHECKLIST_TYPES,
    ChecklistEvent,
    ChecklistFolderTypeReportType,
    ChecklistType,
    ChecklistItem,
    ChecklistItemDefaultAssignee,
    ChecklistTypeSpec,
    _now,
)
from backend.models.user import User
from backend.schemas.checklist_item import ChecklistItemCreate, ChecklistItemUpdate, ChecklistReorder
from backend.services.audit_service import AuditService

UNIQUE_NAME_INDEX = "ux_checklist_items_type_name_norm"
# PostgreSQL's \s is the ASCII whitespace set; spelled out so Python matches the index.
_WHITESPACE_RUN = re.compile(r"[ \t\n\r\f\v]+")


def clean_name(name: str) -> str:
    """The name as stored: whitespace runs collapsed to one space, trimmed."""
    return _WHITESPACE_RUN.sub(" ", name or "").strip(" ")


def normalize_name(name: str) -> str:
    """The uniqueness key; equals the index expression lower(btrim(regexp_replace(...)))."""
    return clean_name(name).lower()


def catalog_error(status_code: int, code: str, message: str) -> HTTPException:
    """Business-rule errors carry a stable ``code`` the client can translate."""
    return HTTPException(status_code=status_code, detail={"code": code, "message": message})


def type_spec(checklist_type: str) -> ChecklistTypeSpec:
    spec = CHECKLIST_TYPES.get(checklist_type)
    if spec is None:
        raise catalog_error(422, "unknown_type", f"Unknown checklist type: {checklist_type}")
    return spec


class ChecklistCatalogService:
    def __init__(self, db: AsyncSession, user):
        self.db = db
        self.user = user

    # ── reads ────────────────────────────────────────────────────────────────

    async def list_items(self, checklist_type: str, *, include_archived: bool) -> list[ChecklistItem]:
        type_spec(checklist_type)
        stmt = select(ChecklistItem).where(ChecklistItem.checklist_type == checklist_type)
        if not include_archived:
            stmt = stmt.where(ChecklistItem.archived_at.is_(None))
        stmt = stmt.order_by(ChecklistItem.archived_at.is_not(None), ChecklistItem.sort_order, ChecklistItem.id)
        return list((await self.db.execute(stmt)).scalars())

    async def get(self, item_id: int, *, for_update: bool = False) -> ChecklistItem:
        stmt = select(ChecklistItem).where(ChecklistItem.id == item_id)
        if for_update:
            stmt = stmt.with_for_update()
        item = (await self.db.execute(stmt)).scalar_one_or_none()
        if item is None:
            raise HTTPException(status_code=404, detail="Checklist item not found")
        return item

    async def default_assignee_ids(self, item_ids: list[int]) -> dict[int, list[int]]:
        """Additional default assignees per item, in the order they were added."""
        if not item_ids:
            return {}
        rows = await self.db.execute(
            select(ChecklistItemDefaultAssignee.item_id, ChecklistItemDefaultAssignee.user_id)
            .where(ChecklistItemDefaultAssignee.item_id.in_(item_ids))
            .order_by(ChecklistItemDefaultAssignee.created_at, ChecklistItemDefaultAssignee.user_id)
        )
        result: dict[int, list[int]] = {i: [] for i in item_ids}
        for item_id, user_id in rows.all():
            result[item_id].append(user_id)
        return result

    async def linked_items(self, items: list[ChecklistItem]) -> dict[int, list[ChecklistItem]]:
        """Per item, the items on the other side of its links, by sort order: a report
        type's folder types, a folder type's report types."""
        result: dict[int, list[ChecklistItem]] = {i.id: [] for i in items}
        link = ChecklistFolderTypeReportType
        for own_type, own_col, other_col in (
            (ChecklistType.REPORT_TYPE, link.report_type_item_id, link.folder_type_item_id),
            (ChecklistType.FOLDER_TYPE, link.folder_type_item_id, link.report_type_item_id),
        ):
            ids = [i.id for i in items if i.checklist_type == own_type]
            if not ids:
                continue
            rows = await self.db.execute(
                select(own_col, ChecklistItem).join(ChecklistItem, ChecklistItem.id == other_col)
                .where(own_col.in_(ids)).order_by(ChecklistItem.sort_order, ChecklistItem.id))
            for own_id, other in rows.all():
                result[own_id].append(other)
        return result

    async def allowed_report_types(self, folder_type_id: int, *, active_only: bool) -> list[ChecklistItem]:
        """The report types linked to a folder type (for creating reports in its folders:
        pass active_only=True, so archived report types are left out)."""
        folder = await self.get(folder_type_id)
        if folder.checklist_type != ChecklistType.FOLDER_TYPE:
            raise catalog_error(422, "wrong_link_type", "The item is not a folder type")
        link = ChecklistFolderTypeReportType
        stmt = (select(ChecklistItem).join(link, link.report_type_item_id == ChecklistItem.id)
                .where(link.folder_type_item_id == folder_type_id))
        if active_only:
            stmt = stmt.where(ChecklistItem.archived_at.is_(None))
        return list((await self.db.execute(stmt.order_by(ChecklistItem.sort_order, ChecklistItem.id))).scalars())

    async def user_names(self, user_ids: set[int]) -> dict[int, str]:
        ids = {i for i in user_ids if i is not None}
        if not ids:
            return {}
        rows = await self.db.execute(select(User.id, User.full_name).where(User.id.in_(ids)))
        return {uid: name for uid, name in rows.all()}

    async def history(self, item_id: int, *, limit: int):
        await self.get(item_id)
        rows = await self.db.execute(
            select(AuditLog, User.full_name)
            .outerjoin(User, User.id == AuditLog.user_id)
            .where(AuditLog.entity == CHECKLIST_ITEM_AUDIT_ENTITY, AuditLog.entity_id == str(item_id))
            .order_by(AuditLog.id.desc())
            .limit(limit)
        )
        return rows.all()

    # ── validation helpers ───────────────────────────────────────────────────

    async def _ensure_name_free(self, checklist_type: str, name: str, *, exclude_id: int | None = None) -> None:
        stmt = select(ChecklistItem.id, ChecklistItem.name).where(ChecklistItem.checklist_type == checklist_type)
        if exclude_id is not None:
            stmt = stmt.where(ChecklistItem.id != exclude_id)
        key = normalize_name(name)
        for _id, other in (await self.db.execute(stmt)).all():
            if normalize_name(other) == key:
                raise catalog_error(409, "name_taken", "A checklist item of this type already has this name")

    async def _ensure_active_users(self, user_ids: set[int]) -> None:
        if not user_ids:
            return
        active = set((await self.db.execute(
            select(User.id).where(User.id.in_(user_ids), User.is_active.is_(True))
        )).scalars())
        missing = sorted(user_ids - active)
        if missing:
            raise catalog_error(422, "inactive_user", f"Users not found or inactive: {missing}")

    @staticmethod
    def _ensure_defaults_allowed(spec: ChecklistTypeSpec, has_defaults: bool) -> None:
        if has_defaults and not spec.has_report_defaults:
            raise catalog_error(422, "defaults_not_allowed",
                                f"Checklist type '{spec.key}' does not take default assignees or reminder days")

    async def _flush(self) -> None:
        """Flush, turning a race on the unique name index into the same 409 as the check."""
        try:
            await self.db.flush()
        except IntegrityError as exc:
            await self.db.rollback()
            if UNIQUE_NAME_INDEX in str(exc.orig):
                raise catalog_error(409, "name_taken",
                                    "A checklist item of this type already has this name") from exc
            raise

    async def _log(self, item_id: int, event: str, details: dict) -> None:
        await AuditService(self.db).log_action(self.user.id, event, CHECKLIST_ITEM_AUDIT_ENTITY, str(item_id), details)

    async def _set_default_assignees(self, item_id: int, user_ids: list[int]) -> None:
        await self.db.execute(delete(ChecklistItemDefaultAssignee)
                              .where(ChecklistItemDefaultAssignee.item_id == item_id))
        now = _now()
        self.db.add_all([
            ChecklistItemDefaultAssignee(item_id=item_id, user_id=uid, created_at=now,
                                         created_by_user_id=self.user.id)
            for uid in user_ids
        ])

    @staticmethod
    def _unique(ids: list[int]) -> list[int]:
        return list(dict.fromkeys(ids))

    async def _current_link_ids(self, item_id: int) -> list[int]:
        link = ChecklistFolderTypeReportType
        rows = await self.db.execute(
            select(link.folder_type_item_id).where(link.report_type_item_id == item_id)
            .order_by(link.folder_type_item_id))
        return list(rows.scalars())

    async def _check_links(self, spec: ChecklistTypeSpec, wanted: list[int], *, current: list[int],
                           item_archived: bool) -> tuple[list[int], list[int], list[int]]:
        """Validate a new link set against ``current``; returns (wanted, added, removed).
        Writes nothing, so it can run before the item itself is created."""
        wanted = self._unique(wanted)
        if spec.links_to is None:
            if wanted:
                raise catalog_error(422, "links_not_allowed", f"Checklist type '{spec.key}' takes no links")
            return [], [], []
        target = type_spec(spec.links_to)
        if target.module != spec.module:
            raise catalog_error(422, "cross_module_link", "Linked types must belong to the same module")
        # FOR SHARE: an archive of a target (which locks its row FOR UPDATE) waits for
        # this transaction, or this one waits and then sees it archived.
        found = {i.id: i for i in (await self.db.execute(
            select(ChecklistItem).where(ChecklistItem.id.in_(wanted)).with_for_update(read=True)
        )).scalars()} if wanted else {}
        missing = [i for i in wanted if i not in found]
        if missing:
            raise catalog_error(422, "unknown_link_item", f"Checklist items not found: {missing}")
        wrong = [i for i in wanted if found[i].checklist_type != target.key]
        if wrong:
            raise catalog_error(422, "wrong_link_type", f"Items {wrong} are not of type '{target.key}'")

        added = [i for i in wanted if i not in current]
        removed = [i for i in current if i not in wanted]
        if added and item_archived:
            raise catalog_error(409, "archived_item", "An archived item cannot get new links")
        archived = [i for i in added if found[i].is_archived]
        if archived:
            raise catalog_error(409, "archived_item", f"Archived items cannot be linked: {archived}")
        return wanted, added, removed

    async def _set_links(self, item: ChecklistItem, spec: ChecklistTypeSpec,
                         wanted: list[int]) -> tuple[list[int], list[int]] | None:
        """Replace the item's links with `wanted`. Returns (added, removed), or None
        when nothing changed. Only the ids that change are checked against archive."""
        current = await self._current_link_ids(item.id)
        wanted, added, removed = await self._check_links(spec, wanted, current=current,
                                                         item_archived=item.is_archived)
        if not added and not removed:
            return None

        link = ChecklistFolderTypeReportType
        if removed:
            await self.db.execute(delete(link).where(link.report_type_item_id == item.id,
                                                     link.folder_type_item_id.in_(removed)))
        now = _now()
        self.db.add_all([link(folder_type_item_id=fid, report_type_item_id=item.id, created_at=now,
                              created_by_user_id=self.user.id) for fid in added])
        return added, removed

    # ── writes ───────────────────────────────────────────────────────────────

    async def create(self, data: ChecklistItemCreate) -> int:
        spec = type_spec(data.checklist_type)
        assignees = self._unique(data.default_assignee_ids)
        self._ensure_defaults_allowed(spec, bool(
            data.default_primary_assignee_id is not None or data.default_reminder_days is not None or assignees))
        name = clean_name(data.name)
        await self._ensure_name_free(spec.key, name)
        # Links are checked before the item exists, so a refused link creates nothing.
        await self._check_links(spec, data.linked_item_ids, current=[], item_archived=False)
        await self._ensure_active_users(
            set(assignees) | ({data.default_primary_assignee_id} if data.default_primary_assignee_id else set()))

        last = (await self.db.execute(
            select(func.max(ChecklistItem.sort_order)).where(ChecklistItem.checklist_type == spec.key)
        )).scalar()
        item = ChecklistItem(
            checklist_type=spec.key, name=name, description=data.description,
            sort_order=(last or 0) + 1,
            default_primary_assignee_id=data.default_primary_assignee_id,
            default_reminder_days=data.default_reminder_days,
            created_by_user_id=self.user.id,
        )
        self.db.add(item)
        await self._flush()
        if assignees:
            await self._set_default_assignees(item.id, assignees)
            await self._flush()
        links = await self._set_links(item, spec, data.linked_item_ids)
        if links:
            await self._flush()
        await self._log(item.id, ChecklistEvent.CREATED, {
            "checklist_type": item.checklist_type, "name": item.name, "description": item.description,
            "sort_order": item.sort_order,
            "default_primary_assignee_id": item.default_primary_assignee_id,
            "default_reminder_days": item.default_reminder_days,
            "default_assignee_ids": assignees,
            "linked_item_ids": links[0] if links else [],
        })
        return item.id

    async def update(self, item_id: int, data: ChecklistItemUpdate) -> int:
        item = await self.get(item_id, for_update=True)
        spec = type_spec(item.checklist_type)
        fields = data.model_fields_set
        before: dict = {}
        after: dict = {}

        defaults_sent = {"default_primary_assignee_id", "default_reminder_days", "default_assignee_ids"} & fields
        self._ensure_defaults_allowed(spec, any(
            getattr(data, f) not in (None, []) for f in defaults_sent))

        if "name" in fields:
            name = clean_name(data.name)
            if name != item.name:
                if spec.name_locked:
                    raise catalog_error(409, "name_locked", "The name of this checklist type cannot be changed")
                await self._ensure_name_free(item.checklist_type, name, exclude_id=item.id)
                before["name"], after["name"] = item.name, name
                item.name = name

        if "description" in fields and data.description != item.description:
            before["description"], after["description"] = item.description, data.description
            item.description = data.description

        if "default_primary_assignee_id" in fields and data.default_primary_assignee_id != item.default_primary_assignee_id:
            if data.default_primary_assignee_id is not None:
                await self._ensure_active_users({data.default_primary_assignee_id})
            before["default_primary_assignee_id"] = item.default_primary_assignee_id
            after["default_primary_assignee_id"] = data.default_primary_assignee_id
            item.default_primary_assignee_id = data.default_primary_assignee_id

        if "default_reminder_days" in fields and data.default_reminder_days != item.default_reminder_days:
            before["default_reminder_days"] = item.default_reminder_days
            after["default_reminder_days"] = data.default_reminder_days
            item.default_reminder_days = data.default_reminder_days

        if "default_assignee_ids" in fields:
            new_ids = self._unique(data.default_assignee_ids or [])
            old_ids = (await self.default_assignee_ids([item.id]))[item.id]
            if set(new_ids) != set(old_ids):
                await self._ensure_active_users(set(new_ids) - set(old_ids))
                await self._set_default_assignees(item.id, new_ids)
                before["default_assignee_ids"], after["default_assignee_ids"] = old_ids, new_ids

        links = None
        if "linked_item_ids" in fields:
            old_links = await self._current_link_ids(item.id)
            links = await self._set_links(item, spec, data.linked_item_ids or [])
            if links:
                before["linked_item_ids"] = old_links
                after["linked_item_ids"] = sorted((set(old_links) | set(links[0])) - set(links[1]))

        if not after:
            return item.id  # nothing changed: no history entry
        await self._flush()
        details: dict = {"before": before, "after": after}
        if links:
            details["links"] = {"added": links[0], "removed": links[1]}
        await self._log(item.id, ChecklistEvent.UPDATED, details)
        return item.id

    async def reorder(self, data: ChecklistReorder) -> None:
        """Set the order of every active item of one type, first to last."""
        type_spec(data.checklist_type)
        items = list((await self.db.execute(
            select(ChecklistItem)
            .where(ChecklistItem.checklist_type == data.checklist_type, ChecklistItem.archived_at.is_(None))
            .order_by(ChecklistItem.id)
            .with_for_update()
        )).scalars())
        by_id = {i.id: i for i in items}
        if len(data.item_ids) != len(set(data.item_ids)) or set(data.item_ids) != set(by_id):
            raise catalog_error(409, "order_mismatch",
                                "The order must list every active item of this type exactly once")
        old_position = {item_id: pos for pos, item_id in
                        enumerate((i.id for i in sorted(items, key=lambda i: (i.sort_order, i.id))), start=1)}
        moved = []
        for position, item_id in enumerate(data.item_ids, start=1):
            item = by_id[item_id]
            if old_position[item_id] != position or item.sort_order != position:
                moved.append((item_id, old_position[item_id], position))
            item.sort_order = position
        if not moved:
            return
        await self._flush()
        for item_id, old, new in moved:
            if old != new:  # a renumbering alone is not a move: no history entry
                await self._log(item_id, ChecklistEvent.REORDERED, {"before": {"position": old},
                                                                    "after": {"position": new}})

    async def archive(self, item_id: int) -> int:
        item = await self.get(item_id, for_update=True)
        if item.is_archived:
            raise catalog_error(409, "already_archived", "This checklist item is already archived")
        item.archived_at = _now()
        item.archived_by_user_id = self.user.id
        await self._flush()
        await self._log(item.id, ChecklistEvent.ARCHIVED, {"name": item.name})
        return item.id

    async def restore(self, item_id: int) -> int:
        item = await self.get(item_id, for_update=True)
        if not item.is_archived:
            raise catalog_error(409, "not_archived", "This checklist item is not archived")
        last = (await self.db.execute(
            select(func.max(ChecklistItem.sort_order))
            .where(ChecklistItem.checklist_type == item.checklist_type, ChecklistItem.archived_at.is_(None))
        )).scalar()
        item.archived_at = None
        item.archived_by_user_id = None
        item.sort_order = (last or 0) + 1  # a restored item goes to the end of the active list
        await self._flush()
        await self._log(item.id, ChecklistEvent.RESTORED, {"name": item.name, "sort_order": item.sort_order})
        return item.id
