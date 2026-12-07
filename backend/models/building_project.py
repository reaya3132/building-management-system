from __future__ import annotations
from datetime import datetime, timezone
from sqlalchemy import String, DateTime, Text
from sqlalchemy.orm import Mapped, mapped_column

from backend.db.base import Base


class BuildingProject(Base):
    """LEGACY reception-desk project table — no longer used by the application.

    Buildings now belong directly to a parent project in ``projects``
    (migration buildings_link_to_projects.sql). The table and this model are
    kept only as a backup until that migration is fully verified; they are
    removed together in the later cleanup step (create_all would otherwise
    recreate a dropped table while this model is still registered).
    """
    __tablename__ = "building_projects"

    id: Mapped[int] = mapped_column(primary_key=True, index=True)
    name: Mapped[str] = mapped_column(String(255), index=True)
    description: Mapped[str | None] = mapped_column(Text, default=None)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, default=lambda: datetime.now(timezone.utc).replace(tzinfo=None)
    )
