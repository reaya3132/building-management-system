"""Periodic reports - request and response bodies (Reports Module V8, stage 4)."""
from __future__ import annotations

from datetime import date, datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_serializer

from backend.models.checklist_item import REMINDER_DAYS_MAX, REMINDER_DAYS_MIN
from backend.models.periodic_report import PERIODICITY_VALUE_MAX, REPORT_DETAILS_MAX_LENGTH, REPORT_NAME_MAX_LENGTH
from backend.schemas.task import to_utc_z

MAX_REPORT_ASSIGNEES = 50
MAX_CREATE_ITEMS = 100

ReminderDays = Annotated[int, Field(ge=REMINDER_DAYS_MIN, le=REMINDER_DAYS_MAX)]
AssigneeIds = Annotated[list[int], Field(max_length=MAX_REPORT_ASSIGNEES)]
LongText = Annotated[str, Field(max_length=REPORT_DETAILS_MAX_LENGTH)]
ReportState = Literal["preparation", "active", "inactive", "archived"]
StartOption = Literal["today", "date", "previous_end"]


class Periodicity(BaseModel):
    value: int = Field(ge=1, le=PERIODICITY_VALUE_MAX)
    unit: Literal["day", "week", "month"]


# ── requests ────────────────────────────────────────────────────────────────────

class ReportCreateItem(BaseModel):
    """One report to create. Several items may have the same type and building (e.g. one per
    elevator). ``building_id`` is empty only in a folder without buildings; an empty or
    missing ``name`` means the report type's name."""
    model_config = ConfigDict(extra="forbid")

    report_type_item_id: int
    building_id: int | None = None
    name: str | None = Field(default=None, max_length=REPORT_NAME_MAX_LENGTH)


class ReportsCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[ReportCreateItem] = Field(min_length=1, max_length=MAX_CREATE_ITEMS)


class ReportUpdate(BaseModel):
    """Every detail except the building, the report type and the folder (an unknown field
    is refused). Only the fields sent are changed; sending null clears a nullable field."""
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, max_length=REPORT_NAME_MAX_LENGTH)
    description: LongText | None = None
    details: LongText | None = None
    periodicity: Periodicity | None = None
    reminder_days: ReminderDays | None = None
    primary_assignee_id: int | None = None
    assignee_ids: AssigneeIds | None = None


class CompleteSetup(BaseModel):
    """With a periodicity on the report the start date is required (the report becomes
    active); without one it is optional and stays empty when not sent (the report becomes
    inactive)."""
    model_config = ConfigDict(extra="forbid")

    start_date: date | None = None


class NewCycle(BaseModel):
    model_config = ConfigDict(extra="forbid")

    start_option: StartOption = "previous_end"
    start_date: date | None = None   # required with start_option = "date"


class ResumeTracking(BaseModel):
    """``new_cycle``: a new cycle (start options as for a manual new cycle; the previous
    cycle is kept). ``reopen``: the current cycle gets the new ``end_date``."""
    model_config = ConfigDict(extra="forbid")

    mode: Literal["new_cycle", "reopen"]
    start_option: StartOption = "previous_end"
    start_date: date | None = None
    end_date: date | None = None


class CycleUpdate(BaseModel):
    """The current cycle only: dates and assignees. Only the fields sent are changed."""
    model_config = ConfigDict(extra="forbid")

    start_date: date | None = None
    end_date: date | None = None
    primary_assignee_id: int | None = None
    assignee_ids: AssigneeIds | None = None


# ── responses ───────────────────────────────────────────────────────────────────

class ReportUser(BaseModel):
    id: int
    full_name: str


class ReportBuilding(BaseModel):
    id: int
    name: str


class ReportTypeRef(BaseModel):
    id: int
    name: str
    is_archived: bool


class CycleOut(BaseModel):
    id: int
    cycle_no: int
    start_date: date | None = None
    end_date: date | None = None
    periodicity: Periodicity | None = None
    supplier_id: int | None = None
    primary_assignee: ReportUser | None = None
    assignees: list[ReportUser]
    is_current: bool
    document_count: int
    missing_document: bool       # an active periodic report, and no document in this cycle
    created_at: datetime
    created_by: ReportUser | None = None

    _serialize_created_at = field_serializer("created_at")(staticmethod(to_utc_z))


class ReportOut(BaseModel):
    id: int
    project_id: int
    folder_id: int
    name: str
    description: str | None = None
    details: str | None = None
    report_type: ReportTypeRef
    building: ReportBuilding | None = None
    lifecycle_state: str
    periodicity: Periodicity | None = None
    reminder_days: int | None = None
    primary_assignee: ReportUser | None = None
    assignees: list[ReportUser]
    current_cycle: CycleOut | None = None
    # Active with a periodicity, and no document in the current cycle (display only).
    missing_document: bool
    past_cycles_missing_documents: int
    validity_color: str | None = None
    is_archived: bool
    archived_at: datetime | None = None
    archived_by: ReportUser | None = None
    archive_source: str | None = None
    tracking_stopped_at: datetime | None = None
    tracking_stopped_by: ReportUser | None = None
    activated_at: datetime | None = None
    activated_by: ReportUser | None = None
    # True while the folder is archived: the report can be viewed but not changed.
    read_only: bool
    created_at: datetime
    created_by: ReportUser | None = None

    _serialize_archived_at = field_serializer("archived_at")(staticmethod(to_utc_z))
    _serialize_stopped_at = field_serializer("tracking_stopped_at")(staticmethod(to_utc_z))
    _serialize_activated_at = field_serializer("activated_at")(staticmethod(to_utc_z))
    _serialize_created_at = field_serializer("created_at")(staticmethod(to_utc_z))


class ExistingReport(BaseModel):
    """A report the building already has of that type: information only, it blocks nothing."""
    report_id: int
    name: str
    state: ReportState


class BuildingOption(BaseModel):
    id: int | None   # None = a report without a building (a folder without buildings)
    name: str | None
    existing: list[ExistingReport]


class ReportTypeOption(BaseModel):
    report_type: ReportTypeRef
    buildings: list[BuildingOption]


class ReportHistoryEntry(BaseModel):
    id: int
    action: str
    user_id: int | None = None
    user_name: str | None = None
    details: dict | None = None
    created_at: datetime

    _serialize_created_at = field_serializer("created_at")(staticmethod(to_utc_z))
