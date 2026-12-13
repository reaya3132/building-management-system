"""Reports module, stage 1: the checklist catalog (קטלוג צ'קליסטים).

One table holds every catalog item. ``checklist_type`` says what the item is
(today a folder type or a report type). The list of types lives in code only
(``CHECKLIST_TYPES`` below): adding a type is a code change, never a migration,
so the database does not restrict the value to a fixed list.

Spec: Reports Module - Version 8, sections 2.1 and 3, decisions 19 and 20.
- Report-type defaults (primary assignee, reminder days, additional default
  assignees) are optional and exist only on types that declare them; a CHECK keeps
  the two columns NULL on every other type.
- No ``process_key`` (decision 20): it is added with the process engine.
- Items are never deleted, only archived (``archived_at`` NULL = active).
- One name per type, compared normalized (trim, collapsed whitespace, lower case,
  the same rule as building names), archived items included.
- A report type may belong to several folder types (many-to-many, managed from
  the report type): ChecklistFolderTypeReportType. Creating a report in a folder
  offers only the active report types linked to the folder's type. The two sides'
  types are enforced in the database by composite foreign keys onto
  (id, checklist_type); the same-module rule is checked by the service.

History goes to ``audit_logs`` (entity='checklist_item') through AuditService.
Schema in PostgreSQL: backend/migrations/add_report_checklist_catalog.sql and
add_checklist_folder_report_links.sql.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone

from sqlalchemy import (
    CheckConstraint, DateTime, ForeignKey, ForeignKeyConstraint, Index, Integer, String, Text, UniqueConstraint, text,
)
from sqlalchemy.orm import Mapped, mapped_column

from backend.db.base import Base

CHECKLIST_ITEM_AUDIT_ENTITY = "checklist_item"


class ChecklistModule:
    """The system module a checklist type belongs to. Defined in code only: an item's
    module follows from its type, so it is never stored on the row."""
    REPORTS = "reports"


@dataclass(frozen=True)
class ChecklistModuleSpec:
    """A module of checklists. Each module has its own permission (an IAM resource
    type): read = view its checklists, update = manage them. Add a module by adding
    an entry to CHECKLIST_MODULES and its resource type to backend.iam.enums.ResourceType."""
    key: str
    label: str
    # IAM resource type that guards this module's checklists.
    resource_type: str
    # Display color name; the client maps it to its palette (blue, teal, violet, amber, rose).
    color: str


CHECKLIST_MODULES: dict[str, ChecklistModuleSpec] = {
    spec.key: spec
    for spec in (
        ChecklistModuleSpec(ChecklistModule.REPORTS, "דוחות", "checklists_reports", "blue"),
    )
}

CHECKLIST_MODULE_LABELS: dict[str, str] = {k: m.label for k, m in CHECKLIST_MODULES.items()}


@dataclass(frozen=True)
class ChecklistTypeSpec:
    """What a checklist type allows. Add a type by adding an entry to CHECKLIST_TYPES."""
    key: str
    label: str
    # Plural, for list headings ("סוגי תיקיות").
    plural_label: str
    # One of ChecklistModule; must be a key of CHECKLIST_MODULES.
    module: str
    # The name cannot change after creation (folder types: spec 2.1).
    name_locked: bool
    # The type may hold report defaults (primary assignee, reminder days, default
    # assignees). The DB CHECK ck_checklist_items_defaults_type allows them only on
    # 'report_type': a new type that needs them also needs that CHECK widened.
    has_report_defaults: bool
    # The checklist type whose items this type's items can be linked to, managed from
    # this side (report types -> folder types, ChecklistFolderTypeReportType). None = no links.
    links_to: str | None = None


class ChecklistType:
    FOLDER_TYPE = "folder_type"
    REPORT_TYPE = "report_type"


CHECKLIST_TYPES: dict[str, ChecklistTypeSpec] = {
    spec.key: spec
    for spec in (
        ChecklistTypeSpec(ChecklistType.FOLDER_TYPE, "סוג תיקייה", "סוגי תיקיות", ChecklistModule.REPORTS,
                          name_locked=True, has_report_defaults=False),
        ChecklistTypeSpec(ChecklistType.REPORT_TYPE, "סוג דוח", "סוגי דוחות", ChecklistModule.REPORTS,
                          name_locked=False, has_report_defaults=True, links_to=ChecklistType.FOLDER_TYPE),
    )
}


class ChecklistEvent:
    """``audit_logs.action`` values for checklist items."""
    CREATED = "created"
    UPDATED = "updated"
    REORDERED = "reordered"
    ARCHIVED = "archived"
    RESTORED = "restored"


# The normalized-name expression: same as buildings (ux_buildings_project_name_norm)
# and backend.services.building_service.normalize_building_name.
NAME_NORM_SQL = r"lower(btrim(regexp_replace(name, '\s+', ' ', 'g')))"


# Reminder days, in the catalog and in reports (decided 2026-12-10): 1-180, also in the DB.
REMINDER_DAYS_MIN = 1
REMINDER_DAYS_MAX = 180


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


class ChecklistItem(Base):
    __tablename__ = "checklist_items"
    __table_args__ = (
        CheckConstraint("trim(name) <> ''", name="ck_checklist_items_name_not_blank"),
        CheckConstraint("trim(checklist_type) <> ''", name="ck_checklist_items_type_not_blank"),
        CheckConstraint(
            "default_reminder_days IS NULL OR default_reminder_days BETWEEN 1 AND 180",
            name="ck_checklist_items_reminder_days_range",  # checklist_reminder_days_limit.sql
        ),
        CheckConstraint(
            "checklist_type = 'report_type' "
            "OR (default_primary_assignee_id IS NULL AND default_reminder_days IS NULL)",
            name="ck_checklist_items_defaults_type",
        ),
        CheckConstraint(
            "(archived_at IS NULL) = (archived_by_user_id IS NULL)",
            name="ck_checklist_items_archive_pair",
        ),
        # Target of the composite foreign keys that pin each side of a link to its type.
        UniqueConstraint("id", "checklist_type", name="uq_checklist_items_id_type"),
        Index("ix_checklist_items_type_sort", "checklist_type", "sort_order", "id"),
        # PostgreSQL only: SQLite has no regexp_replace (the service check still applies).
        Index("ux_checklist_items_type_name_norm", "checklist_type", text(NAME_NORM_SQL),
              unique=True).ddl_if(dialect="postgresql"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    checklist_type: Mapped[str] = mapped_column(String(30), nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default=text("0"))

    default_primary_assignee_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=True)
    default_reminder_days: Mapped[int | None] = mapped_column(Integer, nullable=True)

    archived_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    archived_by_user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=_now)
    created_by_user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"), nullable=False)

    @property
    def is_archived(self) -> bool:
        return self.archived_at is not None


class ChecklistItemDefaultAssignee(Base):
    """Optional additional default assignees of a report type (checked by the service)."""
    __tablename__ = "checklist_item_default_assignees"
    __table_args__ = (
        Index("ix_checklist_item_default_assignees_user", "user_id"),
    )

    item_id: Mapped[int] = mapped_column(
        ForeignKey("checklist_items.id", ondelete="RESTRICT"), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"), primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=_now)
    created_by_user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"), nullable=False)


class ChecklistFolderTypeReportType(Base):
    """A report type allowed in a folder type (many-to-many, managed from the report type).

    ``folder_kind`` / ``report_kind`` are fixed columns that, with the composite foreign
    keys onto checklist_items (id, checklist_type), make the database refuse a link
    whose sides are not a folder type and a report type. Removing a link deletes the
    row; the history is in audit_logs on the report type. Links are kept when either
    item is archived.
    """
    __tablename__ = "checklist_folder_type_report_types"
    __table_args__ = (
        CheckConstraint("folder_kind = 'folder_type'", name="ck_cftrt_folder_kind"),
        CheckConstraint("report_kind = 'report_type'", name="ck_cftrt_report_kind"),
        ForeignKeyConstraint(["folder_type_item_id", "folder_kind"],
                             ["checklist_items.id", "checklist_items.checklist_type"],
                             name="fk_cftrt_folder_type", ondelete="RESTRICT"),
        ForeignKeyConstraint(["report_type_item_id", "report_kind"],
                             ["checklist_items.id", "checklist_items.checklist_type"],
                             name="fk_cftrt_report_type", ondelete="RESTRICT"),
        Index("ix_cftrt_report_type", "report_type_item_id"),
    )

    folder_type_item_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    report_type_item_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    folder_kind: Mapped[str] = mapped_column(String(30), nullable=False, default=ChecklistType.FOLDER_TYPE,
                                             server_default=text("'folder_type'"))
    report_kind: Mapped[str] = mapped_column(String(30), nullable=False, default=ChecklistType.REPORT_TYPE,
                                             server_default=text("'report_type'"))
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=_now)
    created_by_user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"), nullable=False)

