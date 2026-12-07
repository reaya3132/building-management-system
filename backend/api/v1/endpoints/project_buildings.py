"""Building management inside a parent project (ניהול בניינים בפרויקט העל).

This is the ONLY place where buildings are created and edited. It is separate
from the reception desk (/building-reception): the desk filters out buildings
that are not shown there, but a manager with the ``building`` permission sees
and manages every building of the project here.

There is deliberately no DELETE: buildings cannot be deleted anywhere.
"""
from fastapi import APIRouter, Depends, HTTPException

from backend.core.deps import DBSessionDep
from backend.iam.decorators import require_permission
from backend.iam.enums import Action, ResourceType
from backend.schemas.building import (
    BuildingCreate,
    BuildingCreateInProject,
    BuildingListItem,
    BuildingOut,
    BuildingUpdate,
)
from backend.services.building_service import (
    BuildingNotFound,
    BuildingRuleViolation,
    BuildingService,
    DuplicateBuildingName,
)
from backend.api.v1.endpoints.building_reception import (
    _building_to_list_item as _building_list_item,
    _building_out_with_open_tasks,
)

router = APIRouter()

_BUILDING = ResourceType.BUILDING.value


def _building_permission(action: str):
    # Building management is a global (admin) resource, not scoped to the
    # project: viewing a project does NOT grant building management.
    return Depends(require_permission(action, _BUILDING, project_id_param=None))


def _http_error(exc: ValueError) -> HTTPException:
    if isinstance(exc, BuildingNotFound):
        return HTTPException(status_code=404, detail=str(exc))
    if isinstance(exc, DuplicateBuildingName):
        return HTTPException(status_code=409, detail=str(exc))
    return HTTPException(status_code=400, detail=str(exc))


@router.get("/{project_id}/buildings", response_model=list[BuildingListItem])
async def list_project_buildings(project_id: int, db: DBSessionDep, user=_building_permission(Action.READ.value)):
    try:
        buildings = await BuildingService(db).list_project_buildings(project_id)
    except ValueError as exc:
        raise _http_error(exc)
    return [_building_list_item(building) for building in buildings]


@router.get("/{project_id}/buildings/{building_id}", response_model=BuildingOut)
async def get_project_building(
    project_id: int, building_id: int, db: DBSessionDep, user=_building_permission(Action.READ.value)
):
    try:
        building = await BuildingService(db).get_project_building(project_id, building_id)
    except ValueError as exc:
        raise _http_error(exc)
    return await _building_out_with_open_tasks(building, db)


@router.post("/{project_id}/buildings", response_model=BuildingOut, status_code=201)
async def create_project_building(
    project_id: int,
    data: BuildingCreateInProject,
    db: DBSessionDep,
    user=_building_permission(Action.WRITE.value),
):
    """Create a building in an active parent project. The project comes from the URL only."""
    try:
        building = await BuildingService(db).create_building(
            BuildingCreate(project_id=project_id, **data.model_dump())
        )
    except ValueError as exc:
        raise _http_error(exc)
    return await _building_out_with_open_tasks(building, db)


@router.put("/{project_id}/buildings/{building_id}", response_model=BuildingOut)
async def update_project_building(
    project_id: int,
    building_id: int,
    data: BuildingUpdate,
    db: DBSessionDep,
    user=_building_permission(Action.UPDATE.value),
):
    """Edit a building's details (name, address, compound, common areas, desk visibility).
    Allowed when the project is archived; the project itself can never change."""
    service = BuildingService(db)
    try:
        await service.get_project_building(project_id, building_id)
        building = await service.update_building(building_id, data)
    except ValueError as exc:
        raise _http_error(exc)
    return await _building_out_with_open_tasks(building, db)
