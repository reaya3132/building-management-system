from datetime import datetime
from pydantic import BaseModel, Field, ConfigDict

from backend.schemas.apartment import ApartmentOut


class BuildingBase(BaseModel):
    # The area (אזור) inside the project; unique per project after normalization.
    name: str = Field(min_length=1, max_length=255)
    address: str | None = None
    compound_name: str | None = None
    # The parent project (פרויקט על) the building belongs to; fixed at creation.
    project_id: int
    floors_count: int = Field(default=0, ge=0)
    units_per_floor: int = Field(default=0, ge=0)
    has_common_areas: bool = False
    show_in_reception_desk: bool = False


class BuildingCreate(BuildingBase):
    """Internal create command (the project comes from the URL, never the client)."""
    # Number assigned to the first residential unit. Subsequent units are
    # numbered sequentially in ascending order across all floors (1, 2, 3, …).
    first_unit_number: int = Field(default=1, ge=1)


class BuildingCreateInProject(BaseModel):
    """Body of POST /projects/{project_id}/buildings.

    There is no ``project_id``: the building belongs to the project in the URL.
    Unknown fields (including ``project_id``) are rejected with 422.
    """
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=255)
    address: str | None = None
    compound_name: str | None = None
    floors_count: int = Field(default=0, ge=0)
    units_per_floor: int = Field(default=0, ge=0)
    first_unit_number: int = Field(default=1, ge=1)
    has_common_areas: bool = False
    show_in_reception_desk: bool = False


class BuildingUpdate(BaseModel):
    """Editable building fields.

    Neither ``project_id`` (fixed at creation) nor the floor layout can be
    edited; unknown fields are rejected with 422.
    """
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=255)
    address: str | None = None
    compound_name: str | None = None
    has_common_areas: bool | None = None
    show_in_reception_desk: bool | None = None


class BuildingListItem(BuildingBase):
    """Building summary used in list views (no nested apartments)."""
    id: int
    created_at: datetime
    apartments_count: int = 0

    model_config = ConfigDict(from_attributes=True)


class BuildingOut(BuildingBase):
    """Full building overview – nests its apartments (floors + units)."""
    id: int
    created_at: datetime
    apartments: list[ApartmentOut] = Field(default_factory=list)

    model_config = ConfigDict(from_attributes=True)
