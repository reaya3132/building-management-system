from __future__ import annotations
from typing import List
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func
from sqlalchemy.orm import selectinload

from backend.models.building import Building
from backend.models.apartment import Apartment


class BuildingRepository:
    """Data access for buildings (בניינים) and their apartments."""

    def __init__(self, db: AsyncSession):
        self.db = db

    async def get(self, building_id: int) -> Building | None:
        # Eager-load every apartment collection the building-overview serializer
        # reads (current tenant + key/vehicle/delivery/client/technician counts),
        # so no lazy IO is triggered during async response serialization.
        result = await self.db.execute(
            select(Building)
            .options(
                selectinload(Building.apartments).selectinload(Apartment.tenants),
                selectinload(Building.apartments).selectinload(Apartment.keys),
                selectinload(Building.apartments).selectinload(Apartment.vehicles),
                selectinload(Building.apartments).selectinload(Apartment.deliveries),
                selectinload(Building.apartments).selectinload(Apartment.client_visits),
                selectinload(Building.apartments).selectinload(Apartment.technician_visits),
            )
            .where(Building.id == building_id)
        )
        return result.scalar_one_or_none()

    async def list(self) -> List[Building]:
        result = await self.db.execute(
            select(Building)
            .options(selectinload(Building.apartments))
            .order_by(Building.name, Building.id)
        )
        return list(result.scalars().all())

    async def count_apartments(self, building_id: int) -> int:
        result = await self.db.execute(
            select(func.count(Apartment.id)).where(Apartment.building_id == building_id)
        )
        return int(result.scalar_one() or 0)

    async def create(self, building: Building) -> Building:
        self.db.add(building)
        await self.db.commit()
        await self.db.refresh(building)
        return building

    async def update(self, building: Building) -> Building:
        await self.db.commit()
        await self.db.refresh(building)
        return building

    # No delete: buildings cannot be deleted anywhere in the system.

    async def list_by_project(self, project_id: int) -> List[Building]:
        """Every building of a project (shown at the desk or not), for project-area management."""
        result = await self.db.execute(
            select(Building)
            .options(selectinload(Building.apartments))
            .where(Building.project_id == project_id)
            .order_by(Building.name, Building.id)
        )
        return list(result.scalars().all())

    async def names_in_project(self, project_id: int) -> list[tuple[int, str]]:
        result = await self.db.execute(
            select(Building.id, Building.name).where(Building.project_id == project_id)
        )
        return [(row.id, row.name) for row in result.all()]

    async def is_shown_in_reception_desk(self, building_id: int) -> bool | None:
        """True/False for an existing building, None when it does not exist."""
        result = await self.db.execute(
            select(Building.show_in_reception_desk).where(Building.id == building_id)
        )
        return result.scalar_one_or_none()
