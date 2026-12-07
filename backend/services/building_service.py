from __future__ import annotations
import re
from typing import List
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from backend.models.building import Building
from backend.models.apartment import Apartment
from backend.repositories.building_repository import BuildingRepository
from backend.repositories.apartment_repository import ApartmentRepository
from backend.repositories.project_repository import ProjectRepository
from backend.schemas.building import BuildingCreate, BuildingUpdate
from backend.messages.building_reception.errors import BuildingReceptionErrorMessages


# Common-area labels generated when a building has shared areas (לובי / חניון / מחסן).
COMMON_AREA_LABELS = ("לובי", "חניון", "מחסן")
# Floor counting starts at 1; common areas live on the conceptual ground floor.
FIRST_FLOOR = 1
COMMON_AREA_FLOOR = 0

# ── Building name normalization ──────────────────────────────────────────────
# A building name (an area inside the project) is unique per project after
# normalization. This MUST equal the database index expression
#     lower(btrim(regexp_replace(name, '\s+', ' ', 'g')))
# (backend/migrations/buildings_add_show_in_reception_desk.sql). PostgreSQL's \s
# is the ASCII whitespace set below; Python's \s would also match Unicode spaces,
# so the class is spelled out explicitly.
UNIQUE_NAME_INDEX = "ux_buildings_project_name_norm"
_WHITESPACE_RUN = re.compile(r"[ \t\n\r\f\v]+")


def clean_building_name(name: str) -> str:
    """The name as stored: whitespace runs collapsed to one space, trimmed (case kept)."""
    return _WHITESPACE_RUN.sub(" ", name or "").strip(" ")


def normalize_building_name(name: str) -> str:
    """The comparison key for uniqueness: the cleaned name, lower-cased."""
    return clean_building_name(name).lower()


class BuildingNotFound(ValueError):
    """The building / project does not exist (or is not in the given project)."""


class BuildingRuleViolation(ValueError):
    """A business rule refuses the request (wrong project type, archived, immutable field…)."""


class DuplicateBuildingName(ValueError):
    """Another building of the same project already has this (normalized) name."""


class BuildingService:
    """Business logic for buildings (בניינים), including apartment auto-generation.

    Rules enforced here (the single write path for buildings):
      * a building is created only inside an existing, active parent project;
      * a building's project is fixed at creation and can never be changed;
      * the other building fields stay editable even when the project is archived.
    """

    def __init__(self, db: AsyncSession):
        self.db = db
        self.building_repository = BuildingRepository(db)
        self.apartment_repository = ApartmentRepository(db)
        self.project_repository = ProjectRepository(db)

    async def get_building(self, building_id: int) -> Building:
        building = await self.building_repository.get(building_id)
        if not building:
            raise BuildingNotFound(
                BuildingReceptionErrorMessages.building_not_found_by_id(building_id)
            )
        return building

    async def list_buildings(self) -> List[Building]:
        return await self.building_repository.list()

    async def list_project_buildings(self, project_id: int) -> List[Building]:
        """All buildings of a project, shown at the desk or not (project-area management)."""
        await self._get_project(project_id)
        return await self.building_repository.list_by_project(project_id)

    async def get_project_building(self, project_id: int, building_id: int) -> Building:
        """A building, only when it belongs to ``project_id`` (404 otherwise)."""
        building = await self.building_repository.get(building_id)
        if not building or building.project_id != project_id:
            raise BuildingNotFound(
                BuildingReceptionErrorMessages.building_not_found_by_id(building_id)
            )
        return building

    async def create_building(self, data: BuildingCreate) -> Building:
        """Create a building inside an active parent project and generate its apartments."""
        self._validate_building_input(data)
        await self._ensure_active_parent_project(data.project_id)
        name = clean_building_name(data.name)
        await self._ensure_name_free(data.project_id, name)
        building = Building(
            name=name,
            address=(data.address or "").strip() or None,
            compound_name=(data.compound_name or "").strip() or None,
            project_id=data.project_id,
            floors_count=data.floors_count,
            units_per_floor=data.units_per_floor,
            has_common_areas=data.has_common_areas,
            show_in_reception_desk=data.show_in_reception_desk,
        )
        created = await self._save(self.building_repository.create(building))

        apartments = self._build_apartments(created.id, data)
        if apartments:
            await self.apartment_repository.create_many(apartments)

        return await self.building_repository.get(created.id)

    async def update_building(self, building_id: int, data: BuildingUpdate) -> Building:
        """Edit a building's details. Allowed even when its project is archived;
        the project itself and the floor layout can never change here."""
        update_data = data.model_dump(exclude_unset=True)
        # Defence in depth: BuildingUpdate has no project_id and forbids unknown
        # fields, but refuse it here too so no caller can move a building.
        if "project_id" in update_data:
            raise BuildingRuleViolation(BuildingReceptionErrorMessages.BUILDING_PROJECT_IMMUTABLE)
        building = await self.get_building(building_id)
        if update_data.get("name"):
            name = clean_building_name(update_data["name"])
            if not name:
                raise BuildingRuleViolation(BuildingReceptionErrorMessages.BUILDING_NAME_REQUIRED)
            await self._ensure_name_free(building.project_id, name, exclude_building_id=building.id)
            building.name = name
        if "address" in update_data:
            building.address = (update_data["address"] or "").strip() or None
        if "compound_name" in update_data:
            building.compound_name = (update_data["compound_name"] or "").strip() or None
        if update_data.get("has_common_areas") is not None:
            building.has_common_areas = update_data["has_common_areas"]
        if update_data.get("show_in_reception_desk") is not None:
            building.show_in_reception_desk = update_data["show_in_reception_desk"]
        await self._save(self.building_repository.update(building))
        return await self.building_repository.get(building_id)

    async def _get_project(self, project_id: int):
        project = await self.project_repository.get_by_id(project_id)
        if not project:
            raise BuildingNotFound(BuildingReceptionErrorMessages.project_not_found_by_id(project_id))
        return project

    async def _ensure_name_free(
        self, project_id: int, name: str, exclude_building_id: int | None = None
    ) -> None:
        """Refuse a name already used in the project (after normalization)."""
        wanted = normalize_building_name(name)
        for other_id, other_name in await self.building_repository.names_in_project(project_id):
            if other_id != exclude_building_id and normalize_building_name(other_name) == wanted:
                raise DuplicateBuildingName(BuildingReceptionErrorMessages.BUILDING_NAME_TAKEN)

    async def _save(self, operation):
        """Run a write; a race that hits the DB unique index becomes the same business error."""
        try:
            return await operation
        except IntegrityError as exc:
            await self.db.rollback()
            if UNIQUE_NAME_INDEX in str(exc.orig):
                raise DuplicateBuildingName(BuildingReceptionErrorMessages.BUILDING_NAME_TAKEN) from exc
            raise

    async def _ensure_active_parent_project(self, project_id: int) -> None:
        """A new building may only be attached to an existing, active parent project."""
        project = await self._get_project(project_id)
        if not project.is_parent_project:
            raise BuildingRuleViolation(BuildingReceptionErrorMessages.PROJECT_NOT_PARENT)
        if not project.is_active:
            raise BuildingRuleViolation(BuildingReceptionErrorMessages.PROJECT_ARCHIVED)

    # --- private helpers -----------------------------------------------

    def _validate_building_input(self, data: BuildingCreate) -> None:
        if not clean_building_name(data.name):
            raise BuildingRuleViolation(BuildingReceptionErrorMessages.BUILDING_NAME_REQUIRED)
        if data.floors_count < 0:
            raise BuildingRuleViolation(BuildingReceptionErrorMessages.INVALID_FLOORS_COUNT)
        if data.units_per_floor < 0:
            raise BuildingRuleViolation(BuildingReceptionErrorMessages.INVALID_UNITS_PER_FLOOR)

    def _build_apartments(self, building_id: int, data: BuildingCreate) -> List[Apartment]:
        """Generate the apartment rows for a freshly created building.

        Residential units: floors_count × units_per_floor, numbered
        sequentially in ascending order across all floors starting from
        ``first_unit_number`` (e.g. first=1 → 1, 2, 3, …). Common areas are
        appended on the ground floor when ``has_common_areas`` is set.
        """
        apartments = self._build_residential_units(building_id, data)
        if data.has_common_areas:
            apartments.extend(self._build_common_areas(building_id))
        return apartments

    def _build_residential_units(
        self, building_id: int, data: BuildingCreate
    ) -> List[Apartment]:
        apartments: List[Apartment] = []
        last_floor = FIRST_FLOOR + data.floors_count - 1
        next_unit_number = data.first_unit_number
        for floor in range(FIRST_FLOOR, last_floor + 1):
            for _ in range(1, data.units_per_floor + 1):
                apartments.append(
                    Apartment(
                        building_id=building_id,
                        floor=floor,
                        unit_number=str(next_unit_number),
                        is_common_area=False,
                    )
                )
                next_unit_number += 1
        return apartments

    def _build_common_areas(self, building_id: int) -> List[Apartment]:
        return [
            Apartment(
                building_id=building_id,
                floor=COMMON_AREA_FLOOR,
                unit_number=label,
                label=label,
                is_common_area=True,
            )
            for label in COMMON_AREA_LABELS
        ]
