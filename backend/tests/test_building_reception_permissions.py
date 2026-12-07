"""Tests for per-building reception permissions (הרשאות דלפק לפי בניין).

These verify the building-scoped access model added on top of the reception
desk: an operator can be granted a single building's desk and is then confined
to it, while Admins and the legacy ``building_reception:*`` wildcard keep access
to every building.
"""
import pytest
import pytest_asyncio
from httpx import AsyncClient

from backend.models.user import User
from backend.core.security import hash_password
from backend.tests.building_helpers import create_building, create_project, db_from_client

BASE = "/api/v1/building-reception"
IAM = "/api/v1/iam"


def _auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


@pytest_asyncio.fixture
async def superadmin_user(test_db) -> User:
    user = User(
        email="superadmin@test.com",
        password_hash=hash_password("testpass123"),
        full_name="Test SuperAdmin",
        role="SuperAdmin",
        is_active=True,
        email_verified=True,
    )
    test_db.add(user)
    await test_db.commit()
    await test_db.refresh(user)
    return user


@pytest_asyncio.fixture
async def superadmin_token(test_client: AsyncClient, superadmin_user: User) -> str:
    response = await test_client.post(
        "/api/v1/auth/login",
        json={"email": "superadmin@test.com", "password": "testpass123"},
    )
    assert response.status_code == 200, response.text
    return response.json()["access_token"]


async def _create_building(
    client: AsyncClient, token: str, *, name: str, project_id: int | None = None
) -> dict:
    return await create_building(
        client,
        token,
        show_in_reception_desk=True,  # desk tests: shown at the desk explicitly
        project_id=project_id,
        name=name,
        address=None,
        compound_name=None,
        floors_count=1,
        units_per_floor=2,
        has_common_areas=False,
    )


@pytest.mark.asyncio
@pytest.mark.api
class TestPerBuildingReception:
    async def test_grant_confines_operator_to_one_building(
        self,
        test_client: AsyncClient,
        admin_token: str,
        member_token: str,
        member_user: User,
    ):
        """A member granted desk access to building A sees/acts on A only."""
        building_a = await _create_building(test_client, admin_token, name="בניין א")
        building_b = await _create_building(test_client, admin_token, name="בניין ב")

        # No grant yet -> the buildings list is denied for the member.
        denied = await test_client.get(f"{BASE}/buildings", headers=_auth(member_token))
        assert denied.status_code == 403, denied.text

        # Admin grants the member read+write on building A only, via the IAM API.
        grant = await test_client.post(
            f"{IAM}/users/{member_user.id}/building-reception",
            headers=_auth(admin_token),
            json={"building_id": building_a["id"], "actions": ["read", "write"]},
        )
        assert grant.status_code == 201, grant.text

        # The list is now allowed and contains ONLY building A.
        listed = await test_client.get(f"{BASE}/buildings", headers=_auth(member_token))
        assert listed.status_code == 200, listed.text
        ids = {b["id"] for b in listed.json()}
        assert ids == {building_a["id"]}

        # Reading building A is allowed; building B is forbidden.
        read_a = await test_client.get(
            f"{BASE}/buildings/{building_a['id']}", headers=_auth(member_token)
        )
        assert read_a.status_code == 200, read_a.text
        read_b = await test_client.get(
            f"{BASE}/buildings/{building_b['id']}", headers=_auth(member_token)
        )
        assert read_b.status_code == 403, read_b.text

        # Writing an apartment into A is allowed; into B is forbidden.
        write_a = await test_client.post(
            f"{BASE}/apartments",
            headers=_auth(member_token),
            json={"building_id": building_a["id"], "floor": 2, "unit_number": "A1"},
        )
        assert write_a.status_code == 200, write_a.text
        write_b = await test_client.post(
            f"{BASE}/apartments",
            headers=_auth(member_token),
            json={"building_id": building_b["id"], "floor": 2, "unit_number": "B1"},
        )
        assert write_b.status_code == 403, write_b.text

    async def test_scoped_operator_cannot_touch_other_building_apartment(
        self,
        test_client: AsyncClient,
        admin_token: str,
        member_token: str,
        member_user: User,
    ):
        """Grants are resolved through the apartment -> building chain, so a
        member scoped to A cannot update an apartment that belongs to B."""
        building_a = await _create_building(test_client, admin_token, name="בניין א")
        building_b = await _create_building(test_client, admin_token, name="בניין ב")
        apartment_b_id = building_b["apartments"][0]["id"]

        await test_client.post(
            f"{IAM}/users/{member_user.id}/building-reception",
            headers=_auth(admin_token),
            json={"building_id": building_a["id"], "actions": ["read", "write", "update"]},
        )

        # Updating an apartment in B is denied even though the member has update
        # on A (building is resolved from the apartment).
        update_b = await test_client.put(
            f"{BASE}/apartments/{apartment_b_id}",
            headers=_auth(member_token),
            json={"notes": "אסור"},
        )
        assert update_b.status_code == 403, update_b.text

    async def test_grant_list_and_revoke_roundtrip(
        self,
        test_client: AsyncClient,
        admin_token: str,
        member_user: User,
    ):
        """The IAM listing reflects grants and revocation removes access."""
        building = await _create_building(test_client, admin_token, name="בניין א")

        await test_client.post(
            f"{IAM}/users/{member_user.id}/building-reception",
            headers=_auth(admin_token),
            json={"building_id": building["id"], "actions": ["read", "write"]},
        )

        listed = await test_client.get(
            f"{IAM}/users/{member_user.id}/building-reception",
            headers=_auth(admin_token),
        )
        assert listed.status_code == 200, listed.text
        payload = listed.json()
        assert len(payload) == 1
        assert payload[0]["building_id"] == building["id"]
        assert payload[0]["building_name"] == "בניין א"
        assert sorted(payload[0]["actions"]) == ["read", "write"]

        revoke = await test_client.delete(
            f"{IAM}/users/{member_user.id}/building-reception/{building['id']}",
            headers=_auth(admin_token),
        )
        assert revoke.status_code == 200, revoke.text

        after = await test_client.get(
            f"{IAM}/users/{member_user.id}/building-reception",
            headers=_auth(admin_token),
        )
        assert after.json() == []

    async def test_invalid_action_is_rejected(
        self,
        test_client: AsyncClient,
        admin_token: str,
        member_user: User,
    ):
        building = await _create_building(test_client, admin_token, name="בניין א")
        bad = await test_client.post(
            f"{IAM}/users/{member_user.id}/building-reception",
            headers=_auth(admin_token),
            json={"building_id": building["id"], "actions": ["approve"]},
        )
        assert bad.status_code == 400, bad.text

    async def test_admin_still_sees_all_buildings(
        self,
        test_client: AsyncClient,
        admin_token: str,
    ):
        """Admins keep unrestricted access to every building's desk."""
        building_a = await _create_building(test_client, admin_token, name="בניין א")
        building_b = await _create_building(test_client, admin_token, name="בניין ב")

        listed = await test_client.get(f"{BASE}/buildings", headers=_auth(admin_token))
        assert listed.status_code == 200
        ids = {b["id"] for b in listed.json()}
        assert {building_a["id"], building_b["id"]} <= ids

    async def test_wildcard_policy_grants_every_building(
        self,
        test_client: AsyncClient,
        test_db,
        admin_token: str,
        member_token: str,
        member_user: User,
    ):
        """The legacy ``building_reception:*`` wildcard keeps whole-desk access."""
        from backend.iam.models import ResourcePolicy

        building_a = await _create_building(test_client, admin_token, name="בניין א")
        building_b = await _create_building(test_client, admin_token, name="בניין ב")

        for action in ("read", "write"):
            test_db.add(
                ResourcePolicy(
                    user_id=member_user.id,
                    resource_type="building_reception",
                    resource_id="*",
                    action=action,
                    effect="allow",
                )
            )
        await test_db.commit()

        listed = await test_client.get(f"{BASE}/buildings", headers=_auth(member_token))
        assert listed.status_code == 200
        ids = {b["id"] for b in listed.json()}
        assert {building_a["id"], building_b["id"]} <= ids

    async def test_grant_always_includes_read_so_it_is_usable(
        self,
        test_client: AsyncClient,
        admin_token: str,
        member_token: str,
        member_user: User,
    ):
        """A write-only grant would be inert (visibility is gated on read), so
        the server forces read in and the building becomes visible/openable."""
        building = await _create_building(test_client, admin_token, name="בניין א")

        grant = await test_client.post(
            f"{IAM}/users/{member_user.id}/building-reception",
            headers=_auth(admin_token),
            json={"building_id": building["id"], "actions": ["write"]},
        )
        assert grant.status_code == 201, grant.text
        assert "read" in grant.json()["actions"]

        # The building is now visible and openable by the member.
        listed = await test_client.get(f"{BASE}/buildings", headers=_auth(member_token))
        assert listed.status_code == 200
        assert building["id"] in {b["id"] for b in listed.json()}
        opened = await test_client.get(
            f"{BASE}/buildings/{building['id']}", headers=_auth(member_token)
        )
        assert opened.status_code == 200, opened.text

    async def test_scoped_operator_cannot_read_unrelated_project(
        self,
        test_client: AsyncClient,
        admin_token: str,
        member_token: str,
        member_user: User,
    ):
        """A member scoped to a building in project X gets 404 for a project Y
        that holds no building they can access (no name/description leak)."""
        db = await db_from_client(test_client)
        project_x = await create_project(db, name="מתחם X")
        project_y = await create_project(db, name="מתחם Y")

        building_x = await _create_building(
            test_client, admin_token, name="בניין ב-X", project_id=project_x.id
        )
        # Project Y holds a building the member is NOT granted.
        await _create_building(test_client, admin_token, name="בניין ב-Y", project_id=project_y.id)

        await test_client.post(
            f"{IAM}/users/{member_user.id}/building-reception",
            headers=_auth(admin_token),
            json={"building_id": building_x["id"], "actions": ["read"]},
        )

        # Project X (contains an accessible building) is readable.
        ok = await test_client.get(
            f"{BASE}/projects/{project_x.id}", headers=_auth(member_token)
        )
        assert ok.status_code == 200, ok.text
        # Project Y (no accessible building) is hidden as 404.
        hidden = await test_client.get(
            f"{BASE}/projects/{project_y.id}", headers=_auth(member_token)
        )
        assert hidden.status_code == 404, hidden.text

    async def test_superadmin_can_manage_building_reception(
        self,
        test_client: AsyncClient,
        admin_token: str,
        superadmin_token: str,
        member_user: User,
    ):
        """SuperAdmin (top tier) may administer per-building reception grants."""
        building = await _create_building(test_client, admin_token, name="בניין א")

        grant = await test_client.post(
            f"{IAM}/users/{member_user.id}/building-reception",
            headers=_auth(superadmin_token),
            json={"building_id": building["id"], "actions": ["read", "write"]},
        )
        assert grant.status_code == 201, grant.text

        listed = await test_client.get(
            f"{IAM}/users/{member_user.id}/building-reception",
            headers=_auth(superadmin_token),
        )
        assert listed.status_code == 200, listed.text
        assert len(listed.json()) == 1
