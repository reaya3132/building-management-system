"""Checklist catalog — /api/v1/report-catalog.

Folder types and report types of the reports module (spec: Reports Module -
Version 8, section 2.1), and in the future the checklists of other modules.
Every module has its own permission (CHECKLIST_MODULES[...].resource_type):
reading a type's items needs read on its module, every change needs update.
Admin and SuperAdmin have both; other users get them by a per-user grant
(resource id "*"). The module is derived from the checklist type, or for an
existing item from the item's type.
"""
from __future__ import annotations

import json

from fastapi import APIRouter, Depends, HTTPException, Query, status

from backend.core.deps import DBSessionDep, get_current_user
from backend.iam.engine import PermissionsEngine
from backend.iam.enums import Action
from backend.models.checklist_item import CHECKLIST_MODULES, CHECKLIST_TYPES, ChecklistItem
from backend.schemas.checklist_item import (
    CatalogUser,
    ChecklistHistoryEntry,
    ChecklistItemCreate,
    ChecklistItemOut,
    ChecklistItemUpdate,
    ChecklistReorder,
    ChecklistTypeOut,
    LinkedItem,
)
from backend.services.checklist_catalog_service import ChecklistCatalogService, type_spec

router = APIRouter()


async def _allowed(db, user, action: str, module: str) -> bool:
    return await PermissionsEngine(db).has_permission(
        user_id=user.id, action=action, resource_type=CHECKLIST_MODULES[module].resource_type,
        resource_id=None, project_id=None)


async def _require(db, user, action: str, checklist_type: str) -> None:
    """403 unless the user has ``action`` on the module of ``checklist_type``
    (an unknown type is refused first, as unknown_type)."""
    module = type_spec(checklist_type).module
    if not await _allowed(db, user, action, module):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                            detail=f"Permission denied: {action} on {CHECKLIST_MODULES[module].resource_type}")


async def _item_for(service: ChecklistCatalogService, db, user, action: str, item_id: int) -> ChecklistItem:
    """Load an item (404 if missing) and check ``action`` on its module."""
    item = await service.get(item_id)
    await _require(db, user, action, item.checklist_type)
    return item


async def _out(service: ChecklistCatalogService, items: list[ChecklistItem]) -> list[ChecklistItemOut]:
    """Serialize items with their users, in two queries for the whole list."""
    assignees = await service.default_assignee_ids([i.id for i in items])
    user_ids = {uid for ids in assignees.values() for uid in ids}
    for i in items:
        user_ids |= {i.default_primary_assignee_id, i.archived_by_user_id, i.created_by_user_id}
    names = await service.user_names(user_ids)
    links = await service.linked_items(items)

    def user(uid: int | None) -> CatalogUser | None:
        return CatalogUser(id=uid, full_name=names.get(uid, "")) if uid is not None else None

    return [
        ChecklistItemOut(
            id=i.id, checklist_type=i.checklist_type, name=i.name, description=i.description,
            sort_order=i.sort_order,
            default_primary_assignee=user(i.default_primary_assignee_id),
            default_reminder_days=i.default_reminder_days,
            default_assignees=[user(uid) for uid in assignees[i.id]],
            linked_items=[LinkedItem(id=o.id, checklist_type=o.checklist_type, name=o.name,
                                     is_archived=o.is_archived) for o in links[i.id]],
            is_archived=i.is_archived, archived_at=i.archived_at, archived_by=user(i.archived_by_user_id),
            created_at=i.created_at, created_by=user(i.created_by_user_id),
        )
        for i in items
    ]


async def _one(service: ChecklistCatalogService, item_id: int) -> ChecklistItemOut:
    return (await _out(service, [await service.get(item_id)]))[0]


@router.get("/types", response_model=list[ChecklistTypeOut])
async def list_types(db: DBSessionDep, user=Depends(get_current_user)):
    """The checklist types defined in code, in display order, of the modules the
    user may view. 403 when the user may view no module."""
    readable: dict[str, bool] = {}
    for key in CHECKLIST_MODULES:
        if await _allowed(db, user, Action.READ.value, key):
            readable[key] = await _allowed(db, user, Action.UPDATE.value, key)
    if not readable:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Permission denied: no checklist module")
    return [ChecklistTypeOut(key=s.key, label=s.label, plural_label=s.plural_label, module=s.module,
                             module_label=CHECKLIST_MODULES[s.module].label,
                             module_color=CHECKLIST_MODULES[s.module].color,
                             can_manage=readable[s.module], name_locked=s.name_locked,
                             has_report_defaults=s.has_report_defaults, links_to=s.links_to)
            for s in CHECKLIST_TYPES.values() if s.module in readable]


@router.get("/items", response_model=list[ChecklistItemOut])
async def list_items(
    db: DBSessionDep,
    checklist_type: str = Query(..., min_length=1, max_length=30),
    include_archived: bool = Query(False),
    user=Depends(get_current_user),
):
    await _require(db, user, Action.READ.value, checklist_type)
    service = ChecklistCatalogService(db, user)
    return await _out(service, await service.list_items(checklist_type, include_archived=include_archived))


@router.get("/items/{item_id}", response_model=ChecklistItemOut)
async def get_item(item_id: int, db: DBSessionDep, user=Depends(get_current_user)):
    service = ChecklistCatalogService(db, user)
    await _item_for(service, db, user, Action.READ.value, item_id)
    return await _one(service, item_id)


@router.get("/items/{item_id}/report-types", response_model=list[ChecklistItemOut])
async def folder_type_report_types(item_id: int, db: DBSessionDep, user=Depends(get_current_user),
                                   active_only: bool = Query(True)):
    """The report types linked to a folder type. With active_only (the default) these
    are the report types a report can be created from in folders of this type."""
    service = ChecklistCatalogService(db, user)
    await _item_for(service, db, user, Action.READ.value, item_id)
    return await _out(service, await service.allowed_report_types(item_id, active_only=active_only))


@router.post("/items", response_model=ChecklistItemOut, status_code=201)
async def create_item(data: ChecklistItemCreate, db: DBSessionDep, user=Depends(get_current_user)):
    await _require(db, user, Action.UPDATE.value, data.checklist_type)
    service = ChecklistCatalogService(db, user)
    return await _one(service, await service.create(data))


@router.patch("/items/{item_id}", response_model=ChecklistItemOut)
async def update_item(item_id: int, data: ChecklistItemUpdate, db: DBSessionDep, user=Depends(get_current_user)):
    service = ChecklistCatalogService(db, user)
    await _item_for(service, db, user, Action.UPDATE.value, item_id)
    return await _one(service, await service.update(item_id, data))


@router.put("/order", status_code=204)
async def reorder_items(data: ChecklistReorder, db: DBSessionDep, user=Depends(get_current_user)):
    await _require(db, user, Action.UPDATE.value, data.checklist_type)
    await ChecklistCatalogService(db, user).reorder(data)


@router.post("/items/{item_id}/archive", response_model=ChecklistItemOut)
async def archive_item(item_id: int, db: DBSessionDep, user=Depends(get_current_user)):
    service = ChecklistCatalogService(db, user)
    await _item_for(service, db, user, Action.UPDATE.value, item_id)
    return await _one(service, await service.archive(item_id))


@router.post("/items/{item_id}/restore", response_model=ChecklistItemOut)
async def restore_item(item_id: int, db: DBSessionDep, user=Depends(get_current_user)):
    service = ChecklistCatalogService(db, user)
    await _item_for(service, db, user, Action.UPDATE.value, item_id)
    return await _one(service, await service.restore(item_id))


@router.get("/items/{item_id}/history", response_model=list[ChecklistHistoryEntry])
async def item_history(item_id: int, db: DBSessionDep, user=Depends(get_current_user),
                       limit: int = Query(50, ge=1, le=200)):
    service = ChecklistCatalogService(db, user)
    await _item_for(service, db, user, Action.READ.value, item_id)
    rows = await service.history(item_id, limit=limit)
    return [
        ChecklistHistoryEntry(id=log.id, action=log.action, user_id=log.user_id, user_name=name,
                              details=json.loads(log.details) if log.details else None, created_at=log.created_at)
        for log, name in rows
    ]
