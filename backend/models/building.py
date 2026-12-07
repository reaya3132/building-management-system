from __future__ import annotations
from datetime import datetime, timezone
from sqlalchemy import String, DateTime, Integer, Boolean, ForeignKey, Index, false, text
from sqlalchemy.orm import Mapped, mapped_column, relationship, validates

from backend.db.base import Base


class BuildingProjectAssignmentImmutable(ValueError):
    """Raised when code tries to move an existing building to another project.

    A building's project is fixed at creation. Correcting a wrong assignment is
    a controlled data-fix operation, never a regular edit.
    """


class Building(Base):
    """Building (בניין) managed by the reception desk – holds apartments and common areas."""
    __tablename__ = "buildings"
    __table_args__ = (
        # A building name (an area inside the project) is unique per project after
        # normalization. Same expression as migration buildings_add_show_in_reception_desk.sql
        # and as building_service.normalize_building_name. PostgreSQL only: SQLite has no
        # regexp_replace (there the service-level check still applies).
        Index(
            "ux_buildings_project_name_norm",
            "project_id",
            text(r"lower(btrim(regexp_replace(name, '\s+', ' ', 'g')))"),
            unique=True,
        ).ddl_if(dialect="postgresql"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, index=True)
    name: Mapped[str] = mapped_column(String(255), index=True)
    address: Mapped[str | None] = mapped_column(String(255), default=None)
    compound_name: Mapped[str | None] = mapped_column(String(255), default=None)  # שם המתחם
    # The parent project (פרויקט על) this building belongs to. Set once at
    # creation and never changed (see ``_project_id_is_immutable``). Deleting a
    # project that still owns buildings is refused by the database (RESTRICT).
    project_id: Mapped[int] = mapped_column(
        ForeignKey("projects.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    # Backup of the pre-migration building_projects.id, kept only until the
    # buildings_link_to_projects migration is fully verified. Not used by the app.
    legacy_building_project_id: Mapped[int | None] = mapped_column(Integer, default=None)
    floors_count: Mapped[int] = mapped_column(Integer, default=0)
    units_per_floor: Mapped[int] = mapped_column(Integer, default=0)
    has_common_areas: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    # Shown at the reception desk. NOT a permission: desk access still needs a
    # building_reception grant. New buildings are hidden unless set (DB default false).
    show_in_reception_desk: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=false(), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime, default=lambda: datetime.now(timezone.utc).replace(tzinfo=None)
    )

    # One-way link: the project side has no ``buildings`` collection, so the ORM
    # never tries to null this column when a project is deleted.
    project: Mapped["Project"] = relationship("Project", foreign_keys=[project_id])
    apartments: Mapped[list["Apartment"]] = relationship(
        "Apartment", back_populates="building", cascade="all, delete-orphan"
    )

    @validates("project_id")
    def _project_id_is_immutable(self, _key: str, value: int) -> int:
        """Allow setting the project once; refuse any later change through the ORM."""
        current = self.project_id
        if current is not None and value != current:
            raise BuildingProjectAssignmentImmutable(
                "לא ניתן לשנות את שיוך הבניין לפרויקט לאחר יצירתו"
            )
        return value
