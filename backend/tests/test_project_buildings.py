"""Building management inside a parent project: /projects/{project_id}/buildings.

Covers creation (active parent project only, project from the URL, hidden at the
desk by default), editing (also when archived; project and layout immutable),
the unique normalized name per project, permissions, and that no building can be
deleted through any API.
"""
from __future__ import annotations

import pytest
from httpx import AsyncClient

from backend.services.building_service import clean_building_name, normalize_building_name
from backend.tests.building_helpers import create_building, create_project, db_from_client

pytestmark = pytest.mark.asyncio


def _auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def _url(project_id: int, building_id: int | None = None) -> str:
    base = f"/api/v1/projects/{project_id}/buildings"
    return base if building_id is None else f"{base}/{building_id}"


BODY = {"name": "אזור צפוני", "floors_count": 2, "units_per_floor": 2, "has_common_areas": False}


async def _parent(client, **kwargs):
    return await create_project(await db_from_client(client), **kwargs)


# ── creation ──────────────────────────────────────────────────────────────────

async def test_create_in_active_parent_project(test_client: AsyncClient, admin_token: str):
    project = await _parent(test_client, name="על פעיל")
    response = await test_client.post(_url(project.id), headers=_auth(admin_token), json=BODY)
    assert response.status_code == 201, response.text
    building = response.json()
    assert building["project_id"] == project.id
    assert building["show_in_reception_desk"] is False          # hidden at the desk by default
    assert len(building["apartments"]) == 4


async def test_create_can_opt_in_to_the_desk(test_client: AsyncClient, admin_token: str):
    project = await _parent(test_client, name="על לדלפק")
    response = await test_client.post(_url(project.id), headers=_auth(admin_token),
                                      json={**BODY, "show_in_reception_desk": True})
    assert response.status_code == 201 and response.json()["show_in_reception_desk"] is True


@pytest.mark.parametrize("kind", ["regular", "subproject", "archived"])
async def test_create_refused_outside_an_active_parent_project(test_client, admin_token, kind):
    db = await db_from_client(test_client)
    parent = await create_project(db, name=f"אב {kind}")
    target = {
        "regular": lambda: create_project(db, name="רגיל", is_parent_project=False),
        "subproject": lambda: create_project(db, name="תת", is_parent_project=False, relation_project=parent.id),
        "archived": lambda: create_project(db, name="בארכיון", is_active=False),
    }[kind]
    project = await target()
    response = await test_client.post(_url(project.id), headers=_auth(admin_token), json=BODY)
    assert response.status_code == 400, response.text
    listed = await test_client.get(_url(project.id), headers=_auth(admin_token))
    assert listed.json() == []


async def test_create_in_unknown_project_is_404(test_client, admin_token):
    response = await test_client.post(_url(999999), headers=_auth(admin_token), json=BODY)
    assert response.status_code == 404, response.text


async def test_project_id_in_body_is_rejected(test_client, admin_token):
    project = await _parent(test_client, name="על לגוף")
    other = await _parent(test_client, name="על אחר לגוף")
    response = await test_client.post(_url(project.id), headers=_auth(admin_token),
                                      json={**BODY, "project_id": other.id})
    assert response.status_code == 422, response.text
    assert (await test_client.get(_url(other.id), headers=_auth(admin_token))).json() == []


# ── editing ───────────────────────────────────────────────────────────────────

async def test_edit_details_and_desk_flag(test_client, admin_token):
    building = await create_building(test_client, admin_token, name="ישן")
    response = await test_client.put(_url(building["project_id"], building["id"]), headers=_auth(admin_token),
                                     json={"name": "חדש", "compound_name": "מתחם", "has_common_areas": True,
                                           "show_in_reception_desk": True})
    assert response.status_code == 200, response.text
    body = response.json()
    assert (body["name"], body["compound_name"], body["has_common_areas"], body["show_in_reception_desk"]) == \
        ("חדש", "מתחם", True, True)


async def test_edit_allowed_when_project_archived(test_client, admin_token):
    db = await db_from_client(test_client)
    project = await create_project(db, name="יעבור לארכיון")
    building = await create_building(test_client, admin_token, project_id=project.id)
    project.is_active = False
    await db.commit()
    response = await test_client.put(_url(project.id, building["id"]), headers=_auth(admin_token),
                                     json={"name": "אחרי ארכיון", "show_in_reception_desk": True})
    assert response.status_code == 200, response.text
    # …but no new building in an archived project.
    assert (await test_client.post(_url(project.id), headers=_auth(admin_token), json=BODY)).status_code == 400


@pytest.mark.parametrize("field,value", [("project_id", 1), ("floors_count", 5), ("units_per_floor", 5)])
async def test_edit_refuses_immutable_fields(test_client, admin_token, field, value):
    building = await create_building(test_client, admin_token)
    response = await test_client.put(_url(building["project_id"], building["id"]), headers=_auth(admin_token),
                                     json={field: value})
    assert response.status_code == 422, response.text


async def test_building_of_another_project_is_404(test_client, admin_token):
    building = await create_building(test_client, admin_token)
    other = await _parent(test_client, name="על זר")
    assert (await test_client.get(_url(other.id, building["id"]), headers=_auth(admin_token))).status_code == 404
    assert (await test_client.put(_url(other.id, building["id"]), headers=_auth(admin_token),
                                  json={"name": "x"})).status_code == 404


async def test_list_shows_hidden_and_shown_buildings(test_client, admin_token):
    project = await _parent(test_client, name="על לרשימה")
    hidden = await create_building(test_client, admin_token, project_id=project.id, show_in_reception_desk=False)
    shown = await create_building(test_client, admin_token, project_id=project.id, show_in_reception_desk=True)
    listed = {b["id"]: b["show_in_reception_desk"]
              for b in (await test_client.get(_url(project.id), headers=_auth(admin_token))).json()}
    assert listed == {hidden["id"]: False, shown["id"]: True}


# ── unique normalized name per project ────────────────────────────────────────

@pytest.mark.parametrize("variant", ["אזור א", "  אזור א", "אזור א  ", "אזור   א", "אזור\tא", " אזור \t א "])
async def test_duplicate_name_in_same_project_is_409(test_client, admin_token, variant):
    project = await _parent(test_client, name="על כפילויות")
    first = await test_client.post(_url(project.id), headers=_auth(admin_token), json={**BODY, "name": "אזור א"})
    assert first.status_code == 201, first.text
    again = await test_client.post(_url(project.id), headers=_auth(admin_token), json={**BODY, "name": variant})
    assert again.status_code == 409, again.text
    assert "כבר קיים" in again.json()["detail"]


async def test_duplicate_name_ignores_case_for_latin_names(test_client, admin_token):
    project = await _parent(test_client, name="על אנגלית")
    assert (await test_client.post(_url(project.id), headers=_auth(admin_token), json={**BODY, "name": "Area A"})).status_code == 201
    assert (await test_client.post(_url(project.id), headers=_auth(admin_token), json={**BODY, "name": " area   A "})).status_code == 409


async def test_same_name_in_another_project_is_allowed(test_client, admin_token):
    p1 = await _parent(test_client, name="על 1")
    p2 = await _parent(test_client, name="על 2")
    for project in (p1, p2):
        response = await test_client.post(_url(project.id), headers=_auth(admin_token), json={**BODY, "name": "אזור א"})
        assert response.status_code == 201, response.text


async def test_rename_onto_existing_name_is_409_but_keeping_own_name_is_ok(test_client, admin_token):
    project = await _parent(test_client, name="על שינוי שם")
    a = await create_building(test_client, admin_token, project_id=project.id, name="אזור א")
    b = await create_building(test_client, admin_token, project_id=project.id, name="אזור ב")
    clash = await test_client.put(_url(project.id, b["id"]), headers=_auth(admin_token), json={"name": " אזור  א "})
    assert clash.status_code == 409, clash.text
    same = await test_client.put(_url(project.id, a["id"]), headers=_auth(admin_token), json={"name": "  אזור   א"})
    assert same.status_code == 200 and same.json()["name"] == "אזור א"   # stored cleaned


async def test_name_is_stored_cleaned(test_client, admin_token):
    project = await _parent(test_client, name="על ניקוי")
    response = await test_client.post(_url(project.id), headers=_auth(admin_token), json={**BODY, "name": "  אזור \t  דרומי "})
    assert response.json()["name"] == "אזור דרומי"


@pytest.mark.parametrize("raw,clean", [
    ("אזור א", "אזור א"), ("  אזור  א ", "אזור א"), ("a\t\n b", "a b"), ("Area A", "Area A"),
    ("x y", "x y"),  # NBSP is NOT whitespace for PostgreSQL's \s — kept as-is on both sides
])
def test_normalization_functions(raw, clean):
    assert clean_building_name(raw) == clean
    assert normalize_building_name(raw) == clean.lower()


# ── permissions ───────────────────────────────────────────────────────────────

async def test_member_without_building_permission_is_refused(test_client, admin_token, member_token):
    project = await _parent(test_client, name="על הרשאות")
    building = await create_building(test_client, admin_token, project_id=project.id)
    assert (await test_client.get(_url(project.id), headers=_auth(member_token))).status_code == 403
    assert (await test_client.get(_url(project.id, building["id"]), headers=_auth(member_token))).status_code == 403
    assert (await test_client.post(_url(project.id), headers=_auth(member_token), json=BODY)).status_code == 403
    assert (await test_client.put(_url(project.id, building["id"]), headers=_auth(member_token),
                                  json={"name": "x"})).status_code == 403


async def test_desk_permission_does_not_grant_building_management(
    test_client, admin_token, member_token, member_user
):
    project = await _parent(test_client, name="על דלפק בלבד")
    building = await create_building(test_client, admin_token, project_id=project.id, show_in_reception_desk=True)
    granted = await test_client.post(f"/api/v1/iam/users/{member_user.id}/building-reception",
                                     headers=_auth(admin_token),
                                     json={"building_id": building["id"], "actions": ["read", "write", "update"]})
    assert granted.status_code in (200, 201), granted.text
    assert (await test_client.get(_url(project.id), headers=_auth(member_token))).status_code == 403
    assert (await test_client.put(_url(project.id, building["id"]), headers=_auth(member_token),
                                  json={"show_in_reception_desk": False})).status_code == 403


# ── no deletion anywhere ──────────────────────────────────────────────────────

async def test_no_api_deletes_a_building(test_client, admin_token):
    building = await create_building(test_client, admin_token, show_in_reception_desk=True)
    for url in (_url(building["project_id"], building["id"]),
                f"/api/v1/building-reception/buildings/{building['id']}"):
        assert (await test_client.delete(url, headers=_auth(admin_token))).status_code == 405, url
    assert (await test_client.get(_url(building["project_id"], building["id"]),
                                  headers=_auth(admin_token))).status_code == 200


def test_no_delete_operation_in_service_or_repository():
    from backend.repositories.building_repository import BuildingRepository
    from backend.services.building_service import BuildingService
    assert not any("delete" in name for name in dir(BuildingService))
    assert not hasattr(BuildingRepository, "delete")
