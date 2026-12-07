"""Shared test helpers for creating buildings.

There is no HTTP endpoint for creating a building in stage 1 (buildings are
created from a parent project, which arrives in stage 2), so tests create them
through ``BuildingService`` — the same service path that endpoint will use —
inside an existing, active parent project. The returned value is the
``BuildingOut`` JSON fetched over HTTP, like the old POST response.
"""
from __future__ import annotations

import itertools

from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.models.project import Project
from backend.schemas.building import BuildingCreate
from backend.services.building_service import BuildingService

BASE = "/api/v1/building-reception"
DEFAULT_PARENT_PROJECT_NAME = "פרויקט על לבדיקה"
_names = itertools.count(1)


async def db_from_client(client: AsyncClient) -> AsyncSession:
    """The test DB session the client's app is wired to (conftest override)."""
    from backend.db.session import get_db

    app = client._transport.app  # ASGITransport
    return await app.dependency_overrides[get_db]().__anext__()


async def create_project(
    db: AsyncSession,
    *,
    name: str,
    is_parent_project: bool = True,
    is_active: bool = True,
    relation_project: int | None = None,
) -> Project:
    project = Project(
        name=name,
        is_parent_project=is_parent_project,
        is_active=is_active,
        relation_project=relation_project,
    )
    db.add(project)
    await db.commit()
    await db.refresh(project)
    return project


async def default_parent_project(db: AsyncSession) -> Project:
    existing = (
        await db.execute(select(Project).where(Project.name == DEFAULT_PARENT_PROJECT_NAME))
    ).scalar_one_or_none()
    if existing is not None:
        return existing
    return await create_project(db, name=DEFAULT_PARENT_PROJECT_NAME)


async def create_building(
    client: AsyncClient,
    token: str,
    *,
    project_id: int | None = None,
    name: str | None = None,
    address: str | None = "יערות ישראל, מודיעין",
    compound_name: str | None = "מתחם יערות",
    floors_count: int = 2,
    units_per_floor: int = 3,
    has_common_areas: bool = True,
    first_unit_number: int = 1,
    show_in_reception_desk: bool = False,
) -> dict:
    """Create a building inside a parent project and return its BuildingOut JSON.

    Like the real system, a new building is NOT shown at the reception desk by
    default; desk tests pass ``show_in_reception_desk=True`` explicitly. The JSON
    comes from the project-area endpoint, so it is available for hidden buildings too.
    """
    if name is None:
        name = f"בניין {next(_names)}"  # unique: names are unique per project
    db = await db_from_client(client)
    if project_id is None:
        project_id = (await default_parent_project(db)).id
    building = await BuildingService(db).create_building(
        BuildingCreate(
            name=name,
            address=address,
            compound_name=compound_name,
            project_id=project_id,
            floors_count=floors_count,
            units_per_floor=units_per_floor,
            has_common_areas=has_common_areas,
            first_unit_number=first_unit_number,
            show_in_reception_desk=show_in_reception_desk,
        )
    )
    response = await client.get(
        f"/api/v1/projects/{project_id}/buildings/{building.id}", headers={"Authorization": f"Bearer {token}"}
    )
    assert response.status_code == 200, response.text
    return response.json()
