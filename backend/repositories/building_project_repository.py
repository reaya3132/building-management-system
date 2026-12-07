from __future__ import annotations
from dataclasses import dataclass, field
from datetime import datetime
from typing import List
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from backend.models.building import Building
from backend.models.project import Project


@dataclass
class DeskProject:
    """A parent project (פרויקט על) as shown at the reception desk, with its buildings.

    Read-only view over ``projects`` + ``buildings``. Only identity fields of the
    project are exposed — never financial data.
    """
    id: int
    name: str
    description: str | None
    created_at: datetime
    buildings: List[Building] = field(default_factory=list)


class BuildingProjectRepository:
    """Read-only access to the parent projects that own buildings.

    Buildings belong directly to a parent project in ``projects``; the legacy
    ``building_projects`` table is no longer read or written by the app.
    """

    def __init__(self, db: AsyncSession):
        self.db = db

    async def _buildings_by_project(self, project_id: int | None = None) -> dict[int, List[Building]]:
        # Eager-load apartments so the serializer's per-building counts don't
        # trigger async lazy IO.
        stmt = (
            select(Building)
            .options(selectinload(Building.apartments))
            # The desk only ever sees buildings shown there.
            .where(Building.show_in_reception_desk.is_(True))
            .order_by(Building.name, Building.id)
        )
        if project_id is not None:
            stmt = stmt.where(Building.project_id == project_id)
        result = await self.db.execute(stmt)
        grouped: dict[int, List[Building]] = {}
        for building in result.scalars().all():
            grouped.setdefault(building.project_id, []).append(building)
        return grouped

    @staticmethod
    def _to_desk_project(project: Project, buildings: List[Building]) -> DeskProject:
        return DeskProject(
            id=project.id,
            name=project.name,
            description=project.description,
            created_at=project.created_at,
            buildings=buildings,
        )

    async def get(self, project_id: int) -> DeskProject | None:
        """The parent project with its buildings, or None if it owns no buildings."""
        grouped = await self._buildings_by_project(project_id)
        buildings = grouped.get(project_id)
        if not buildings:
            return None
        project = await self.db.get(Project, project_id)
        if project is None:
            return None
        return self._to_desk_project(project, buildings)

    async def list(self) -> List[DeskProject]:
        """Every project that owns at least one building, ordered by name."""
        grouped = await self._buildings_by_project()
        if not grouped:
            return []
        result = await self.db.execute(
            select(Project)
            .where(Project.id.in_(grouped.keys()))
            .order_by(Project.name, Project.id)
        )
        return [
            self._to_desk_project(project, grouped[project.id])
            for project in result.scalars().all()
        ]
