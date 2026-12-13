"""Periodic reports, their cycles and assignees - Reports Module V8, stage 4.

Created only by add_periodic_reports.sql on an existing database (migration-owned,
see backend/db/migration_owned.py). The business logic (creating reports from a
folder, Complete Setup, cycles, assignee copies) is a later stage; these are the
tables and the rules the database itself keeps.

- A report belongs to one folder for life, has a report type from the catalog
  (``report_kind`` + composite FK: the DB refuses a type that is not a report type)
  and one building or none (``address_building_id``): none only in a folder without
  buildings. The building is chosen when the report is created and never changes.
- Duplicates, archived rows included: at most one report of a type WITHOUT a
  building per folder, and a building at most once per report type in a folder
  (two partial unique indexes).
- ``name`` is the report's own editable name (default: the report type's name), not
  unique; ``details`` is free text (at most 5,000 characters).
- Lifecycle: preparation / active / inactive. Active needs a periodicity, inactive
  has none. Activation fields are set exactly when the report left preparation.
- Periodicity = value 1-30 + unit day / week / month, both or neither; each cycle keeps
  a snapshot of both. Reminder days 1-180.
- Archive: archived_at / archived_by / archive_source (self or folder) together.
  Stop tracking (``tracking_stopped_at`` / ``_by``, together) only on an active report.
- Assignees: a primary column plus an additional-assignees table, on the report and
  on each cycle. Each cycle gets an independent copy of the report's assignees (no FK
  between the levels). A report's assignee rows are deleted with the report (only a
  preparation report is ever deleted); cycles are RESTRICT.
- The current cycle is the one with the highest ``cycle_no`` (unique per report).
  ``supplier_id`` stays empty until the supplier-selection mechanism exists.
"""
from __future__ import annotations

from datetime import date, datetime, timezone

from sqlalchemy import (
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from backend.db.base import Base
from backend.models.checklist_item import REMINDER_DAYS_MAX, REMINDER_DAYS_MIN, ChecklistType

REPORT_NAME_MAX_LENGTH = 255
REPORT_DETAILS_MAX_LENGTH = 5_000
PERIODICITY_VALUE_MAX = 30


class LifecycleState:
    PREPARATION = "preparation"
    ACTIVE = "active"
    INACTIVE = "inactive"


class PeriodicityUnit:
    DAY = "day"
    WEEK = "week"
    MONTH = "month"


class ArchiveSource:
    SELF = "self"
    FOLDER = "folder"


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


_PERIODICITY_PAIR = ("(periodicity_value IS NULL) = (periodicity_unit IS NULL)")
_PERIODICITY_VALUE = f"periodicity_value IS NULL OR periodicity_value BETWEEN 1 AND {PERIODICITY_VALUE_MAX}"
_PERIODICITY_UNIT = "periodicity_unit IS NULL OR periodicity_unit IN ('day', 'week', 'month')"


class PeriodicReport(Base):
    __tablename__ = "periodic_reports"
    __table_args__ = (
        CheckConstraint("report_kind = 'report_type'", name="ck_periodic_reports_report_kind"),
        CheckConstraint("trim(name) <> ''", name="ck_periodic_reports_name_not_blank"),
        CheckConstraint(f"details IS NULL OR length(details) <= {REPORT_DETAILS_MAX_LENGTH}",
                        name="ck_periodic_reports_details_length"),
        CheckConstraint(f"description IS NULL OR length(description) <= {REPORT_DETAILS_MAX_LENGTH}",
                        name="ck_periodic_reports_description_length"),
        CheckConstraint("lifecycle_state IN ('preparation', 'active', 'inactive')",
                        name="ck_periodic_reports_lifecycle_state"),
        CheckConstraint(_PERIODICITY_PAIR, name="ck_periodic_reports_periodicity_pair"),
        CheckConstraint(_PERIODICITY_VALUE, name="ck_periodic_reports_periodicity_value"),
        CheckConstraint(_PERIODICITY_UNIT, name="ck_periodic_reports_periodicity_unit"),
        CheckConstraint("lifecycle_state <> 'active' OR periodicity_value IS NOT NULL",
                        name="ck_periodic_reports_active_has_periodicity"),
        CheckConstraint("lifecycle_state <> 'inactive' OR periodicity_value IS NULL",
                        name="ck_periodic_reports_inactive_no_periodicity"),
        CheckConstraint(f"reminder_days IS NULL OR reminder_days BETWEEN {REMINDER_DAYS_MIN} AND {REMINDER_DAYS_MAX}",
                        name="ck_periodic_reports_reminder_days_range"),
        CheckConstraint("(activated_at IS NULL) = (activated_by_user_id IS NULL)",
                        name="ck_periodic_reports_activation_pair"),
        CheckConstraint("(activated_at IS NULL) = (lifecycle_state = 'preparation')",
                        name="ck_periodic_reports_activation_state"),
        CheckConstraint("(archived_at IS NULL) = (archived_by_user_id IS NULL) "
                        "AND (archived_at IS NULL) = (archive_source IS NULL)",
                        name="ck_periodic_reports_archive_fields"),
        CheckConstraint("archive_source IS NULL OR archive_source IN ('self', 'folder')",
                        name="ck_periodic_reports_archive_source"),
        CheckConstraint("(tracking_stopped_at IS NULL) = (tracking_stopped_by_user_id IS NULL)",
                        name="ck_periodic_reports_tracking_stopped_pair"),
        CheckConstraint("tracking_stopped_at IS NULL OR lifecycle_state = 'active'",
                        name="ck_periodic_reports_tracking_stopped_active"),
        ForeignKeyConstraint(["report_type_item_id", "report_kind"],
                             ["checklist_items.id", "checklist_items.checklist_type"],
                             name="fk_periodic_reports_type", ondelete="RESTRICT"),
        # Duplicates, archived rows included (two partial unique indexes).
        Index("ux_periodic_reports_type_no_building", "folder_id", "report_type_item_id", unique=True,
              postgresql_where=text("address_building_id IS NULL"),
              sqlite_where=text("address_building_id IS NULL")),
        Index("ux_periodic_reports_type_building", "folder_id", "report_type_item_id", "address_building_id",
              unique=True, postgresql_where=text("address_building_id IS NOT NULL"),
              sqlite_where=text("address_building_id IS NOT NULL")),
        Index("ix_periodic_reports_building", "address_building_id"),
        Index("ix_periodic_reports_primary_assignee", "primary_assignee_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    folder_id: Mapped[int] = mapped_column(ForeignKey("report_folders.id", ondelete="RESTRICT"), nullable=False)
    report_type_item_id: Mapped[int] = mapped_column(Integer, nullable=False)
    report_kind: Mapped[str] = mapped_column(String(30), nullable=False, default=ChecklistType.REPORT_TYPE,
                                             server_default=text("'report_type'"))
    address_building_id: Mapped[int | None] = mapped_column(
        ForeignKey("buildings.id", ondelete="RESTRICT"), nullable=True)
    name: Mapped[str] = mapped_column(String(REPORT_NAME_MAX_LENGTH), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    details: Mapped[str | None] = mapped_column(Text, nullable=True)
    lifecycle_state: Mapped[str] = mapped_column(String(20), nullable=False, default=LifecycleState.PREPARATION,
                                                 server_default=text("'preparation'"))
    periodicity_value: Mapped[int | None] = mapped_column(Integer, nullable=True)
    periodicity_unit: Mapped[str | None] = mapped_column(String(10), nullable=True)
    reminder_days: Mapped[int | None] = mapped_column(Integer, nullable=True)
    primary_assignee_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=True)
    activated_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    activated_by_user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=True)
    archived_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    archived_by_user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=True)
    archive_source: Mapped[str | None] = mapped_column(String(10), nullable=True)
    tracking_stopped_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    tracking_stopped_by_user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=_now)
    created_by_user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"), nullable=False)


class PeriodicReportAssignee(Base):
    """An additional assignee of a report (the primary one is a column of the report)."""
    __tablename__ = "periodic_report_assignees"
    __table_args__ = (
        Index("ix_periodic_report_assignees_user", "user_id"),
    )

    report_id: Mapped[int] = mapped_column(
        ForeignKey("periodic_reports.id", ondelete="CASCADE"), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"), primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=_now)
    created_by_user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"), nullable=False)


class ReportCycle(Base):
    __tablename__ = "report_cycles"
    __table_args__ = (
        UniqueConstraint("report_id", "cycle_no", name="uq_report_cycles_report_no"),
        CheckConstraint("cycle_no > 0", name="ck_report_cycles_cycle_no_positive"),
        CheckConstraint("end_date IS NULL OR start_date IS NULL OR end_date >= start_date",
                        name="ck_report_cycles_dates_order"),
        CheckConstraint(_PERIODICITY_PAIR, name="ck_report_cycles_periodicity_pair"),
        CheckConstraint(_PERIODICITY_VALUE, name="ck_report_cycles_periodicity_value"),
        CheckConstraint(_PERIODICITY_UNIT, name="ck_report_cycles_periodicity_unit"),
        CheckConstraint("periodicity_value IS NULL OR start_date IS NOT NULL",
                        name="ck_report_cycles_periodic_has_start"),
        Index("ix_report_cycles_supplier", "supplier_id"),
        Index("ix_report_cycles_primary_assignee", "primary_assignee_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    report_id: Mapped[int] = mapped_column(ForeignKey("periodic_reports.id", ondelete="RESTRICT"), nullable=False)
    cycle_no: Mapped[int] = mapped_column(Integer, nullable=False)
    start_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    end_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    periodicity_value: Mapped[int | None] = mapped_column(Integer, nullable=True)
    periodicity_unit: Mapped[str | None] = mapped_column(String(10), nullable=True)
    supplier_id: Mapped[int | None] = mapped_column(ForeignKey("suppliers.id", ondelete="RESTRICT"), nullable=True)
    primary_assignee_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=_now)
    created_by_user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"), nullable=False)


class ReportCycleAssignee(Base):
    """An additional assignee of a cycle: an independent copy, no FK to the report level."""
    __tablename__ = "report_cycle_assignees"
    __table_args__ = (
        Index("ix_report_cycle_assignees_user", "user_id"),
    )

    cycle_id: Mapped[int] = mapped_column(ForeignKey("report_cycles.id", ondelete="RESTRICT"), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"), primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=_now)
    created_by_user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"), nullable=False)
