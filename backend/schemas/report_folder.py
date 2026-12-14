"""Report folders - request and response bodies (Reports Module V8, stage 3).

The folder name is a field of its own. On create it is optional: when it is missing,
empty or only whitespace, the server uses the folder type's name. Addresses are never
part of the name; ``buildings`` lists the linked buildings by ``buildings.name``,
sorted alphabetically, for the client to show under the name.
"""
from __future__ import annotations

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_serializer

from backend.models.report_folder import FOLDER_NAME_MAX_LENGTH
from backend.schemas.task import to_utc_z


class ReportFolderCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    folder_type_item_id: int
    name: str | None = Field(default=None, max_length=FOLDER_NAME_MAX_LENGTH)
    building_ids: list[int] = Field(default_factory=list)


class ReportFolderUpdate(BaseModel):
    """Only the name and the buildings can change. ``building_ids`` is the full new set.
    The folder type and the project are fixed (an unknown field is refused)."""
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, max_length=FOLDER_NAME_MAX_LENGTH)
    building_ids: list[int] | None = None


class FolderUser(BaseModel):
    id: int
    full_name: str


class FolderTypeRef(BaseModel):
    id: int
    name: str
    is_archived: bool


class FolderBuilding(BaseModel):
    id: int
    name: str


class ReportFolderOut(BaseModel):
    id: int
    project_id: int
    name: str
    folder_type: FolderTypeRef
    buildings: list[FolderBuilding]
    is_archived: bool
    archived_at: datetime | None = None
    archived_by: FolderUser | None = None
    created_at: datetime
    created_by: FolderUser | None = None
    # True only on a create that found an identical archived folder and restored it.
    restored_existing: bool = False

    _serialize_archived_at = field_serializer("archived_at")(staticmethod(to_utc_z))
    _serialize_created_at = field_serializer("created_at")(staticmethod(to_utc_z))


class FolderTypeOption(BaseModel):
    """An active folder type to choose on create; its name prefills the folder name."""
    id: int
    name: str
    description: str | None = None


class ReportFolderHistoryEntry(BaseModel):
    id: int
    action: str
    user_id: int | None = None
    user_name: str | None = None
    details: dict | None = None
    created_at: datetime

    _serialize_created_at = field_serializer("created_at")(staticmethod(to_utc_z))


class ReportFolderProject(BaseModel):
    """A parent project to choose (id and name only, no project details)."""
    id: int
    name: str
    is_active: bool


# ── All-reports view (section 9.6) ──────────────────────────────────────────────

ValidityBucket = Literal["expired", "due_soon", "valid", "preparation", "no_end_date"]


class OverviewRef(BaseModel):
    id: int
    name: str


class BucketCounts(BaseModel):
    expired: int = 0
    due_soon: int = 0
    valid: int = 0
    preparation: int = 0
    no_end_date: int = 0


class ReportOverviewRow(BaseModel):
    id: int
    name: str
    report_type: OverviewRef
    project: OverviewRef
    building: OverviewRef | None
    folder: OverviewRef
    lifecycle_state: Literal["preparation", "active", "inactive", "archived"]
    tracking_stopped: bool
    cycle_start_date: date | None
    cycle_end_date: date | None
    bucket: ValidityBucket | None
    days_to_end: int | None
    periodicity_value: int | None
    periodicity_unit: Literal["day", "week", "month"] | None
    cycle_count: int
    missing_document: bool       # in the current cycle
    past_cycles_missing_documents: int


class ReportOverviewPage(BaseModel):
    items: list[ReportOverviewRow]
    total: int
    page: int
    page_size: int
    counts: BucketCounts
    report_types: list[OverviewRef]
    buildings: list[OverviewRef]


class ReportProjectSummary(BaseModel):
    id: int
    name: str
    is_active: bool
    folder_count: int
    report_count: int
    counts: BucketCounts
