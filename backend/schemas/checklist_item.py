"""Schemas for the reports checklist catalog (folder types and report types)."""
from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, field_serializer, model_validator

from backend.models.checklist_item import REMINDER_DAYS_MAX, REMINDER_DAYS_MIN
from backend.schemas.task import to_utc_z

DESCRIPTION_MAX_LENGTH = 5_000
MAX_DEFAULT_ASSIGNEES = 50
MAX_LINKS = 1000


def _strip(value: Any) -> Any:
    return value.strip() if isinstance(value, str) else value


def _blank_to_none(value: Any) -> Any:
    value = _strip(value)
    return None if value == "" else value


ItemName = Annotated[str, BeforeValidator(_strip), Field(min_length=1, max_length=255)]
# The length limit sits on the text type only: on the whole ``str | None`` pydantic
# would apply it to None too and raise a TypeError (HTTP 500) for an empty description.
ItemDescription = Annotated[
    Annotated[str, Field(max_length=DESCRIPTION_MAX_LENGTH)] | None, BeforeValidator(_blank_to_none),
]
ReminderDays = Annotated[int, Field(ge=REMINDER_DAYS_MIN, le=REMINDER_DAYS_MAX)]
AssigneeIds = Annotated[list[int], Field(max_length=MAX_DEFAULT_ASSIGNEES)]
LinkIds = Annotated[list[int], Field(max_length=MAX_LINKS)]


class ChecklistTypeOut(BaseModel):
    """One checklist type as defined in code (the client builds its tabs and forms from it)."""
    key: str
    label: str
    plural_label: str
    module: str
    module_label: str
    # Display color name of the module (blue, teal, violet, amber, rose).
    module_color: str
    # The current user may manage this type (update permission on its module).
    can_manage: bool
    name_locked: bool
    has_report_defaults: bool
    # The type whose items this type links to (report types -> folder types), or None.
    links_to: str | None = None


class ChecklistItemCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    checklist_type: str = Field(min_length=1, max_length=30)
    name: ItemName
    description: ItemDescription = None
    # Report defaults: allowed only on a type with has_report_defaults (checked by the service).
    default_primary_assignee_id: int | None = None
    default_reminder_days: ReminderDays | None = None
    default_assignee_ids: AssigneeIds = Field(default_factory=list)
    # Items of the type's links_to type (a report type's folder types); checked by the service.
    linked_item_ids: LinkIds = Field(default_factory=list)


class ChecklistItemUpdate(BaseModel):
    """Partial update: a field left out is kept; null clears an optional field."""
    model_config = ConfigDict(extra="forbid")

    name: ItemName | None = None
    description: ItemDescription = None
    default_primary_assignee_id: int | None = None
    default_reminder_days: ReminderDays | None = None
    default_assignee_ids: AssigneeIds | None = None
    # The full new set of linked items (replaces the current one); null = none.
    linked_item_ids: LinkIds | None = None

    @model_validator(mode="after")
    def _check(self):
        if not self.model_fields_set:
            raise ValueError("at least one field must be provided")
        if "name" in self.model_fields_set and self.name is None:
            raise ValueError("name cannot be null")
        if "default_assignee_ids" in self.model_fields_set and self.default_assignee_ids is None:
            self.default_assignee_ids = []
        if "linked_item_ids" in self.model_fields_set and self.linked_item_ids is None:
            self.linked_item_ids = []
        return self


class ChecklistReorder(BaseModel):
    """The full new order of the ACTIVE items of one type, first to last."""
    model_config = ConfigDict(extra="forbid")

    checklist_type: str = Field(min_length=1, max_length=30)
    item_ids: list[int] = Field(min_length=1, max_length=1000)


class CatalogUser(BaseModel):
    id: int
    full_name: str


class LinkedItem(BaseModel):
    """An item on the other side of a folder type / report type link."""
    id: int
    checklist_type: str
    name: str
    is_archived: bool


class ChecklistItemOut(BaseModel):
    id: int
    checklist_type: str
    name: str
    description: str | None = None
    sort_order: int
    default_primary_assignee: CatalogUser | None = None
    default_reminder_days: int | None = None
    default_assignees: list[CatalogUser] = Field(default_factory=list)
    # Folder types of a report type, or report types of a folder type, by sort order.
    linked_items: list[LinkedItem] = Field(default_factory=list)
    is_archived: bool
    archived_at: datetime | None = None
    archived_by: CatalogUser | None = None
    created_at: datetime
    created_by: CatalogUser | None = None

    _serialize_archived_at = field_serializer("archived_at")(staticmethod(to_utc_z))
    _serialize_created_at = field_serializer("created_at")(staticmethod(to_utc_z))


class ChecklistHistoryEntry(BaseModel):
    id: int
    action: str
    user_id: int | None = None
    user_name: str | None = None
    details: dict | None = None
    created_at: datetime

    _serialize_created_at = field_serializer("created_at")(staticmethod(to_utc_z))
