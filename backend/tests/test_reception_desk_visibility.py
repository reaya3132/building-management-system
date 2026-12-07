"""Reception desk visibility (show_in_reception_desk) and route-guard coverage.

Rules under test:
  * the desk serves a building only when it is shown there AND the user has the
    reception permission on it — the flag is never a permission;
  * a hidden building (and everything under it) is a 404 at every desk endpoint,
    for every user including admins;
  * every desk route is guarded by ``require_reception`` unless it is one of the
    explicitly listed list endpoints (which filter instead), and every guarded
    route has a behaviour case below — a new route cannot slip through untested.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

import pytest
from fastapi.routing import APIRoute
from httpx import AsyncClient
from sqlalchemy import func, select

from backend.api.v1.endpoints import building_reception
from backend.models.apartment import Apartment
from backend.models.apartment_key import ApartmentKey
from backend.models.authorized_vehicle import AuthorizedVehicle
from backend.models.client_visit import ClientVisit
from backend.models.delivery import Delivery
from backend.models.technician_visit import TechnicianVisit
from backend.models.tenant import Tenant
from backend.models.task import Task
from backend.models.user import User
from backend.tests.building_helpers import create_building, create_project, db_from_client

BASE = "/api/v1/building-reception"
IAM = "/api/v1/iam"

# Desk routes that are not tied to one building: they filter (shown + permitted) instead of guarding.
LIST_ROUTES = {
    ("GET", "/projects"),
    ("GET", "/projects/{project_id}"),
    ("GET", "/buildings"),
}


def _auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


# ── fixtures: one building with one of every desk entity ──────────────────────

async def _building_with_everything(client: AsyncClient, token: str, *, shown: bool, project_id: int | None = None) -> dict:
    building = await create_building(
        client, token, project_id=project_id, floors_count=1, units_per_floor=1,
        has_common_areas=False, show_in_reception_desk=shown,
    )
    db = await db_from_client(client)
    apartment_id = building["apartments"][0]["id"]
    rows = {
        "tenant": Tenant(apartment_id=apartment_id, name="דייר", is_current=True),
        "key": ApartmentKey(apartment_id=apartment_id, label="מפתח"),
        "vehicle": AuthorizedVehicle(apartment_id=apartment_id, plate="12-345-67", owner_name="בעלים"),
        "delivery": Delivery(apartment_id=apartment_id, title="חבילה"),
        "technician_visit": TechnicianVisit(apartment_id=apartment_id, name="טכנאי"),
        "client_visit": ClientVisit(apartment_id=apartment_id, name="לקוח", arrived_at=datetime(2026, 1, 1, 9, 0)),
    }
    db.add_all(rows.values())
    await db.commit()
    ids = {name: row.id for name, row in rows.items()}
    return {"building_id": building["id"], "project_id": building["project_id"], "apartment_id": apartment_id, **ids}


# ── behaviour cases: one per guarded desk route, with a body fit for that route ─

@dataclass(frozen=True)
class Case:
    body: dict | None = None
    upload: bool = False


ARRIVED = "2026-01-01T09:00:00"
CASES: dict[tuple[str, str], Case] = {
    ("GET", "/buildings/{building_id}"): Case(),
    # apartment by id
    ("GET", "/apartments/{apartment_id}"): Case(),
    ("PUT", "/apartments/{apartment_id}"): Case({"notes": "x"}),
    ("DELETE", "/apartments/{apartment_id}"): Case(),
    ("POST", "/apartments/{apartment_id}/personal-area"): Case({"password": "testpass123"}),
    ("PUT", "/apartments/{apartment_id}/personal-area"): Case({"password": "testpass123", "private_notes": "x"}),
    ("POST", "/apartments/{apartment_id}/personal-area/documents"): Case({"password": "testpass123"}, upload=True),
    ("DELETE", "/apartments/{apartment_id}/personal-area/documents/{document_id}"): Case({"password": "testpass123"}),
    ("GET", "/apartments/{apartment_id}/tasks"): Case(),
    ("GET", "/apartments/{apartment_id}/shared-documents"): Case(),
    ("POST", "/apartments/{apartment_id}/shared-documents"): Case(upload=True),
    ("DELETE", "/apartments/{apartment_id}/shared-documents/{document_id}"): Case(),
    ("POST", "/apartments/{apartment_id}/tenant"): Case({"name": "דייר חדש"}),
    ("GET", "/apartments/{apartment_id}/keys"): Case(),
    ("GET", "/apartments/{apartment_id}/vehicles"): Case(),
    ("GET", "/apartments/{apartment_id}/deliveries"): Case(),
    ("GET", "/apartments/{apartment_id}/technician-visits"): Case(),
    ("GET", "/apartments/{apartment_id}/client-visits"): Case(),
    # create by body
    ("POST", "/apartments"): Case({"building_id": "{building_id}", "floor": 2, "unit_number": "201"}),
    ("POST", "/keys"): Case({"apartment_id": "{apartment_id}", "label": "חדש"}),
    ("POST", "/vehicles"): Case({"apartment_id": "{apartment_id}", "plate": "99-999-99", "owner_name": "x"}),
    ("POST", "/deliveries"): Case({"apartment_id": "{apartment_id}", "title": "x"}),
    ("POST", "/technician-visits"): Case({"apartment_id": "{apartment_id}", "name": "x"}),
    ("POST", "/client-visits"): Case({"apartment_id": "{apartment_id}", "arrived_at": ARRIVED}),
    # sub-entity by id
    ("PUT", "/tenants/{tenant_id}"): Case({"name": "x"}),
    ("DELETE", "/tenants/{tenant_id}"): Case(),
    ("POST", "/keys/{key_id}/transfer"): Case({"direction": "out", "counterparty_name": "x"}),
    ("PUT", "/keys/{key_id}"): Case({"label": "x"}),
    ("DELETE", "/keys/{key_id}"): Case(),
    ("PUT", "/vehicles/{vehicle_id}"): Case({"owner_name": "x"}),
    ("DELETE", "/vehicles/{vehicle_id}"): Case(),
    ("POST", "/deliveries/{delivery_id}/deliver"): Case(),
    ("PUT", "/deliveries/{delivery_id}"): Case({"title": "x"}),
    ("DELETE", "/deliveries/{delivery_id}"): Case(),
    ("POST", "/technician-visits/{visit_id}/exit"): Case(),
    ("PUT", "/technician-visits/{visit_id}"): Case({"name": "x"}),
    ("DELETE", "/technician-visits/{visit_id}"): Case(),
    ("POST", "/client-visits/{visit_id}/exit"): Case(),
    ("PUT", "/client-visits/{visit_id}"): Case({"note": "x"}),
    ("DELETE", "/client-visits/{visit_id}"): Case(),
}

# Which fixture id fills {visit_id} for each route family.
_VISIT_OWNER = {"/technician-visits": "technician_visit", "/client-visits": "client_visit"}


def _desk_routes() -> list[tuple[str, str, APIRoute]]:
    out = []
    for route in building_reception.router.routes:
        if isinstance(route, APIRoute):
            for method in route.methods:
                out.append((method, route.path, route))
    return out


def _depends_on_reception_guard(route: APIRoute) -> bool:
    """True when require_reception's inner dependency appears anywhere in the route's dependency tree."""
    def walk(dependant) -> bool:
        for sub in dependant.dependencies:
            call = sub.call
            if getattr(call, "__qualname__", "").startswith("require_reception."):
                return True
            if walk(sub):
                return True
        return False
    return walk(route.dependant)


def _fill(method: str, path: str, ids: dict) -> str:
    visit_key = next((v for prefix, v in _VISIT_OWNER.items() if path.startswith(prefix)), None)
    values = {
        "building_id": ids["building_id"], "apartment_id": ids["apartment_id"],
        "tenant_id": ids["tenant"], "key_id": ids["key"], "vehicle_id": ids["vehicle"],
        "delivery_id": ids["delivery"], "visit_id": ids[visit_key] if visit_key else 0,
        "document_id": 999999,
    }
    return path.format(**values)


async def _send(client: AsyncClient, token: str, method: str, path: str, ids: dict):
    case = CASES[(method, path)]
    url = BASE + _fill(method, path, ids)
    body = None
    if case.body is not None:
        body = {k: (ids["building_id"] if v == "{building_id}" else ids["apartment_id"] if v == "{apartment_id}" else v)
                for k, v in case.body.items()}
    if case.upload:
        return await client.request(method, url, headers=_auth(token), data=body or {},
                                    files={"file": ("a.txt", b"x", "text/plain")})
    return await client.request(method, url, headers=_auth(token), json=body)


async def _desk_data_snapshot(client: AsyncClient):
    db = await db_from_client(client)
    db.expire_all()
    counts = []
    for model in (Apartment, Tenant, ApartmentKey, AuthorizedVehicle, Delivery, TechnicianVisit, ClientVisit):
        counts.append((await db.execute(select(func.count()).select_from(model))).scalar_one())
    rows = (await db.execute(
        select(Tenant.name, ApartmentKey.label, ApartmentKey.holder)
        .select_from(Tenant).join(ApartmentKey, ApartmentKey.apartment_id == Tenant.apartment_id)
    )).all()
    return counts, [tuple(r) for r in rows]


# ── 1. structure: every desk route is guarded or an explicit list ─────────────

def test_every_desk_route_is_guarded_or_an_explicit_list():
    unguarded = [
        (method, path) for method, path, route in _desk_routes()
        if not _depends_on_reception_guard(route) and (method, path) not in LIST_ROUTES
    ]
    assert unguarded == [], (
        "Desk routes without require_reception (add the guard, or list the route in LIST_ROUTES "
        f"if it only filters): {unguarded}"
    )


def test_every_guarded_desk_route_has_a_behaviour_case():
    guarded = {(m, p) for m, p, route in _desk_routes() if _depends_on_reception_guard(route)}
    missing = sorted(guarded - set(CASES))
    stale = sorted(set(CASES) - guarded)
    assert missing == [], f"Guarded desk routes without a behaviour case in CASES: {missing}"
    assert stale == [], f"CASES entries for routes that are no longer guarded: {stale}"


def test_the_desk_has_no_building_or_project_management_routes():
    paths = {(m, p) for m, p, _ in _desk_routes()}
    for forbidden in [("POST", "/buildings"), ("PUT", "/buildings/{building_id}"), ("DELETE", "/buildings/{building_id}"),
                      ("POST", "/projects"), ("PUT", "/projects/{project_id}"), ("DELETE", "/projects/{project_id}")]:
        assert forbidden not in paths, forbidden


# ── 2. behaviour: hidden building -> 404 everywhere, even for an admin ────────

@pytest.mark.asyncio
@pytest.mark.parametrize("method,path", sorted(CASES), ids=lambda v: v)
async def test_hidden_building_is_404_at_every_guarded_route_for_admin(
    test_client: AsyncClient, admin_token: str, method: str, path: str
):
    ids = await _building_with_everything(test_client, admin_token, shown=False)
    before = await _desk_data_snapshot(test_client)
    response = await _send(test_client, admin_token, method, path, ids)
    assert response.status_code == 404, (method, path, response.status_code, response.text)
    assert await _desk_data_snapshot(test_client) == before, (method, path, "data must not change")


@pytest.mark.asyncio
@pytest.mark.parametrize("method,path", sorted(k for k in CASES if k[0] == "GET"), ids=lambda v: v)
async def test_shown_building_is_served_to_admin(test_client: AsyncClient, admin_token: str, method: str, path: str):
    ids = await _building_with_everything(test_client, admin_token, shown=True)
    response = await _send(test_client, admin_token, method, path, ids)
    assert response.status_code == 200, (method, path, response.text)


# ── 3. the flag is not a permission ──────────────────────────────────────────

async def _grant(client, admin_token, user: User, building_id: int, actions=("read",)):
    response = await client.post(f"{IAM}/users/{user.id}/building-reception", headers=_auth(admin_token),
                                 json={"building_id": building_id, "actions": list(actions)})
    assert response.status_code in (200, 201), response.text


@pytest.mark.asyncio
async def test_shown_building_without_permission_is_403(test_client, admin_token, member_token, member_user):
    granted = await _building_with_everything(test_client, admin_token, shown=True)
    other = await _building_with_everything(test_client, admin_token, shown=True)
    await _grant(test_client, admin_token, member_user, granted["building_id"])

    assert (await test_client.get(f"{BASE}/buildings/{granted['building_id']}", headers=_auth(member_token))).status_code == 200
    assert (await test_client.get(f"{BASE}/buildings/{other['building_id']}", headers=_auth(member_token))).status_code == 403
    assert (await test_client.get(f"{BASE}/apartments/{other['apartment_id']}", headers=_auth(member_token))).status_code == 403


@pytest.mark.asyncio
async def test_permission_without_the_flag_is_404(test_client, admin_token, member_token, member_user):
    hidden = await _building_with_everything(test_client, admin_token, shown=False)
    await _grant(test_client, admin_token, member_user, hidden["building_id"], actions=("read", "write", "update"))
    assert (await test_client.get(f"{BASE}/buildings/{hidden['building_id']}", headers=_auth(member_token))).status_code == 404
    assert (await test_client.get(f"{BASE}/apartments/{hidden['apartment_id']}", headers=_auth(member_token))).status_code == 404


# ── 4. lists ──────────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_lists_only_show_shown_and_permitted_buildings(test_client, admin_token, member_token, member_user):
    db = await db_from_client(test_client)
    p_shown = await create_project(db, name="פרויקט עם מוצג")
    p_hidden = await create_project(db, name="פרויקט נסתר בלבד")
    shown = await _building_with_everything(test_client, admin_token, shown=True, project_id=p_shown.id)
    hidden_same_project = await _building_with_everything(test_client, admin_token, shown=False, project_id=p_shown.id)
    only_hidden = await _building_with_everything(test_client, admin_token, shown=False, project_id=p_hidden.id)

    # Admin: hidden buildings and the project holding only hidden ones never appear.
    buildings = {b["id"] for b in (await test_client.get(f"{BASE}/buildings", headers=_auth(admin_token))).json()}
    assert shown["building_id"] in buildings
    assert hidden_same_project["building_id"] not in buildings and only_hidden["building_id"] not in buildings
    projects = {p["id"]: p for p in (await test_client.get(f"{BASE}/projects", headers=_auth(admin_token))).json()}
    assert p_shown.id in projects and projects[p_shown.id]["buildings_count"] == 1
    assert p_hidden.id not in projects
    assert (await test_client.get(f"{BASE}/projects/{p_hidden.id}", headers=_auth(admin_token))).status_code == 404
    detail = (await test_client.get(f"{BASE}/projects/{p_shown.id}", headers=_auth(admin_token))).json()
    assert [b["id"] for b in detail["buildings"]] == [shown["building_id"]]

    # Member granted only the hidden building: nothing to list, no project.
    await _grant(test_client, admin_token, member_user, only_hidden["building_id"])
    assert (await test_client.get(f"{BASE}/buildings", headers=_auth(member_token))).json() == []
    assert (await test_client.get(f"{BASE}/projects", headers=_auth(member_token))).json() == []


# ── 5. hiding a building changes no data; tasks stay on the general board ─────

@pytest.mark.asyncio
async def test_hiding_a_building_keeps_data_and_tasks(test_client, admin_token, admin_user):
    ids = await _building_with_everything(test_client, admin_token, shown=True)
    db = await db_from_client(test_client)
    task = Task(title="משימת בניין", assigned_to_user_id=admin_user.id,
                building_id=ids["building_id"], apartment_id=ids["apartment_id"])
    db.add(task)
    await db.commit()
    task_id = task.id
    before = await _desk_data_snapshot(test_client)

    hide = await test_client.put(f"/api/v1/projects/{ids['project_id']}/buildings/{ids['building_id']}",
                                 headers=_auth(admin_token), json={"show_in_reception_desk": False})
    assert hide.status_code == 200 and hide.json()["show_in_reception_desk"] is False

    assert await _desk_data_snapshot(test_client) == before
    stored = (await db.execute(
        select(Task.building_id, Task.apartment_id).where(Task.id == task_id)
    )).one()
    assert tuple(stored) == (ids["building_id"], ids["apartment_id"])
    # The desk no longer serves the building's tasks…
    assert (await test_client.get(f"{BASE}/apartments/{ids['apartment_id']}/tasks",
                                  headers=_auth(admin_token))).status_code == 404
    # …but the general task board still returns the task.
    board = await test_client.get(f"/api/v1/tasks/{task_id}", headers=_auth(admin_token))
    assert board.status_code == 200, board.text
