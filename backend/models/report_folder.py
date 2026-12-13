"""Report folders and the buildings (addresses) linked to them - Reports Module V8, stage 3.

A folder belongs to a project and has a folder type from the checklist catalog.
Created only by add_report_folders.sql on an existing database (migration-owned,
see backend/db/migration_owned.py).

- ``name`` is the folder's own editable name. Default at creation: the folder type
  name only. Addresses are never stored in, or added to, the name; the screen shows
  them on a secondary line, read from ``buildings.name`` through the links below,
  sorted alphabetically. There is no manual order (no ``sort_order``).
- The folder type and the project are fixed after creation (checked by the service).
  ``type_kind`` is a fixed column that, with the composite foreign key onto
  checklist_items (id, checklist_type), makes the database refuse a folder whose
  type is not a folder type.
- Folders are never deleted, only archived (``archived_at`` NULL = active).
- Duplicate folders (same project, normalized name, identical building set, archived
  included) are refused by the service under a project lock, not by an index.
- A linked building must belong to the folder's project (checked by the service;
  ``buildings`` is unchanged). Removing a building deletes only its link row.
"""
from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from backend.db.base import Base
from backend.models.checklist_item import ChecklistType

FOLDER_NAME_MAX_LENGTH = 255


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


class ReportFolder(Base):
    """A folder of periodic reports inside a project."""
    __tablename__ = "report_folders"
    __table_args__ = (
        CheckConstraint("type_kind = 'folder_type'", name="ck_report_folders_type_kind"),
        CheckConstraint("trim(name) <> ''", name="ck_report_folders_name_not_blank"),
        CheckConstraint("(archived_at IS NULL) = (archived_by_user_id IS NULL)",
                        name="ck_report_folders_archive_pair"),
        ForeignKeyConstraint(["folder_type_item_id", "type_kind"],
                             ["checklist_items.id", "checklist_items.checklist_type"],
                             name="fk_report_folders_type", ondelete="RESTRICT"),
        Index("ix_report_folders_project", "project_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id", ondelete="RESTRICT"), nullable=False)
    folder_type_item_id: Mapped[int] = mapped_column(Integer, nullable=False)
    type_kind: Mapped[str] = mapped_column(String(30), nullable=False, default=ChecklistType.FOLDER_TYPE,
                                           server_default=text("'folder_type'"))
    name: Mapped[str] = mapped_column(String(FOLDER_NAME_MAX_LENGTH), nullable=False)
    archived_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    archived_by_user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=_now)
    created_by_user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"), nullable=False)


class ReportFolderAddress(Base):
    """A building linked to a folder. No order column: listed by ``buildings.name``."""
    __tablename__ = "report_folder_addresses"
    __table_args__ = (
        Index("ix_report_folder_addresses_building", "building_id"),
    )

    folder_id: Mapped[int] = mapped_column(
        ForeignKey("report_folders.id", ondelete="RESTRICT"), primary_key=True)
    building_id: Mapped[int] = mapped_column(
        ForeignKey("buildings.id", ondelete="RESTRICT"), primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=_now)
    created_by_user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"), nullable=False)
