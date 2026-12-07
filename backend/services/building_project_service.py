from __future__ import annotations
from typing import List
from sqlalchemy.ext.asyncio import AsyncSession

from backend.repositories.building_project_repository import BuildingProjectRepository, DeskProject
from backend.messages.building_reception.errors import BuildingReceptionErrorMessages


class BuildingProjectService:
    """Read-only access to the parent projects shown at the reception desk.

    Projects are managed in the main projects area only; the desk cannot create,
    edit or delete them.
    """

    def __init__(self, db: AsyncSession):
        self.db = db
        self.project_repository = BuildingProjectRepository(db)

    async def get_project(self, project_id: int) -> DeskProject:
        project = await self.project_repository.get(project_id)
        if not project:
            raise ValueError(
                BuildingReceptionErrorMessages.project_not_found_by_id(project_id)
            )
        return project

    async def list_projects(self) -> List[DeskProject]:
        return await self.project_repository.list()
