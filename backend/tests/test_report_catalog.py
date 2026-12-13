"""Reports checklist catalog: permissions, types from code, names, report defaults,
reorder, archive / restore and history (spec: Reports Module - Version 8)."""
from __future__ import annotations

import pytest
import pytest_asyncio
from sqlalchemy import select

from backend.core.security import create_access_token, hash_password
from backend.iam.engine import PermissionsEngine
from backend.models.audit_log import AuditLog
from backend.models.checklist_item import CHECKLIST_TYPES, ChecklistItem
from backend.models.user import User, UserRole

BASE = "/api/v1/report-catalog"


def _auth(user: User) -> dict:
    return {"Authorization": f"Bearer {create_access_token(user.id)}"}


async def _user(db, email: str, *, active: bool = True, role: str = UserRole.MEMBER.value) -> User:
    user = User(email=email, password_hash=hash_password("x"), full_name=email.split("@")[0],
                role=role, is_active=active, email_verified=True)
    db.add(user)
    await db.commit()
    return user


async def _grant(db, user: User, *actions: str) -> None:
    engine = PermissionsEngine(db)
    for action in actions:
        await engine.grant_resource_permission(user.id, "checklists_reports", "*", action)
    await db.commit()


async def _create(client, user, **body):
    body.setdefault("checklist_type", "folder_type")
    body.setdefault("name", "מעליות")
    response = await client.post(f"{BASE}/items", headers=_auth(user), json=body)
    assert response.status_code == 201, response.text
    return response.json()


async def _list(client, user, checklist_type="folder_type", include_archived=False):
    response = await client.get(f"{BASE}/items", headers=_auth(user),
                                params={"checklist_type": checklist_type, "include_archived": include_archived})
    assert response.status_code == 200, response.text
    return response.json()


async def _events(db, item_id: int) -> list[str]:
    rows = await db.execute(select(AuditLog.action).where(
        AuditLog.entity == "checklist_item", AuditLog.entity_id == str(item_id)).order_by(AuditLog.id))
    return list(rows.scalars())


@pytest_asyncio.fixture
async def manager(test_db) -> User:
    user = await _user(test_db, "catalog.manager@test.com")
    await _grant(test_db, user, "read", "update")
    return user


@pytest.mark.asyncio
class TestPermissions:
    async def test_member_without_grant_is_refused(self, test_client, member_user):
        assert (await test_client.get(f"{BASE}/types", headers=_auth(member_user))).status_code == 403
        response = await test_client.post(f"{BASE}/items", headers=_auth(member_user),
                                          json={"checklist_type": "folder_type", "name": "x"})
        assert response.status_code == 403

    async def test_read_grant_views_but_cannot_change(self, test_client, test_db, admin_user):
        viewer = await _user(test_db, "catalog.viewer@test.com")
        await _grant(test_db, viewer, "read")
        item = await _create(test_client, admin_user)
        assert [i["id"] for i in await _list(test_client, viewer)] == [item["id"]]
        response = await test_client.patch(f"{BASE}/items/{item['id']}", headers=_auth(viewer),
                                           json={"description": "x"})
        assert response.status_code == 403

    async def test_granted_member_manages(self, test_client, manager):
        item = await _create(test_client, manager, name="גז")
        assert item["created_by"]["id"] == manager.id

    async def test_admin_manages_without_grant(self, test_client, admin_user):
        await _create(test_client, admin_user)

    async def test_types_report_manage_per_module(self, test_client, test_db, admin_user, manager):
        viewer = await _user(test_db, "catalog.viewer2@test.com")
        await _grant(test_db, viewer, "read")
        for user, can in ((viewer, False), (manager, True), (admin_user, True)):
            types = (await test_client.get(f"{BASE}/types", headers=_auth(user))).json()
            assert types and all(t["can_manage"] is can for t in types)

    async def test_item_routes_check_the_items_module(self, test_client, test_db, admin_user, member_user):
        item = await _create(test_client, admin_user)
        for method, path in (("get", f"/items/{item['id']}"), ("get", f"/items/{item['id']}/history"),
                             ("post", f"/items/{item['id']}/archive"), ("post", f"/items/{item['id']}/restore")):
            response = await getattr(test_client, method)(f"{BASE}{path}", headers=_auth(member_user))
            assert response.status_code == 403, path
        response = await test_client.put(f"{BASE}/order", headers=_auth(member_user),
                                         json={"checklist_type": "folder_type", "item_ids": [item["id"]]})
        assert response.status_code == 403


@pytest.mark.asyncio
class TestTypes:
    async def test_types_come_from_code(self, test_client, admin_user):
        response = await test_client.get(f"{BASE}/types", headers=_auth(admin_user))
        assert [t["key"] for t in response.json()] == list(CHECKLIST_TYPES)
        by_key = {t["key"]: t for t in response.json()}
        assert by_key["folder_type"]["name_locked"] and not by_key["folder_type"]["has_report_defaults"]
        assert by_key["report_type"]["has_report_defaults"] and not by_key["report_type"]["name_locked"]
        assert {(t["module"], t["module_label"], t["module_color"]) for t in response.json()} == {("reports", "דוחות", "blue")}

    async def test_every_type_has_a_module_with_its_own_permission(self):
        from backend.iam.enums import ResourceType
        from backend.models.checklist_item import CHECKLIST_MODULES
        assert all(spec.module in CHECKLIST_MODULES for spec in CHECKLIST_TYPES.values())
        resources = [m.resource_type for m in CHECKLIST_MODULES.values()]
        assert len(set(resources)) == len(resources)
        assert all(r in {rt.value for rt in ResourceType} for r in resources)

    async def test_unknown_type_is_refused(self, test_client, admin_user):
        response = await test_client.post(f"{BASE}/items", headers=_auth(admin_user),
                                          json={"checklist_type": "other", "name": "x"})
        assert response.status_code == 422 and response.json()["detail"]["code"] == "unknown_type"
        response = await test_client.get(f"{BASE}/items", headers=_auth(admin_user), params={"checklist_type": "other"})
        assert response.status_code == 422

    async def test_types_are_separate_lists(self, test_client, admin_user):
        folder = await _create(test_client, admin_user, checklist_type="folder_type", name="בטיחות")
        report = await _create(test_client, admin_user, checklist_type="report_type", name="בטיחות")
        assert [i["id"] for i in await _list(test_client, admin_user, "folder_type")] == [folder["id"]]
        assert [i["id"] for i in await _list(test_client, admin_user, "report_type")] == [report["id"]]


@pytest.mark.asyncio
class TestNames:
    async def test_name_is_cleaned(self, test_client, admin_user):
        item = await _create(test_client, admin_user, name="  בדיקת   מעליות  ")
        assert item["name"] == "בדיקת מעליות"

    async def test_duplicate_name_in_type_is_refused_including_archived(self, test_client, admin_user):
        item = await _create(test_client, admin_user, name="Fire Safety")
        await test_client.post(f"{BASE}/items/{item['id']}/archive", headers=_auth(admin_user))
        response = await test_client.post(f"{BASE}/items", headers=_auth(admin_user),
                                          json={"checklist_type": "folder_type", "name": "  fire   SAFETY "})
        assert response.status_code == 409 and response.json()["detail"]["code"] == "name_taken"

    async def test_blank_name_is_refused(self, test_client, admin_user):
        response = await test_client.post(f"{BASE}/items", headers=_auth(admin_user),
                                          json={"checklist_type": "folder_type", "name": "   "})
        assert response.status_code == 422

    async def test_folder_type_name_is_locked(self, test_client, admin_user):
        item = await _create(test_client, admin_user, name="מעליות")
        response = await test_client.patch(f"{BASE}/items/{item['id']}", headers=_auth(admin_user),
                                           json={"name": "מעליות חדש"})
        assert response.status_code == 409 and response.json()["detail"]["code"] == "name_locked"
        # Sending the same name is not a change.
        response = await test_client.patch(f"{BASE}/items/{item['id']}", headers=_auth(admin_user),
                                           json={"name": "מעליות", "description": "תיאור"})
        assert response.status_code == 200 and response.json()["description"] == "תיאור"

    async def test_report_type_name_can_change_but_not_to_a_taken_one(self, test_client, admin_user):
        a = await _create(test_client, admin_user, checklist_type="report_type", name="בדיקה א")
        await _create(test_client, admin_user, checklist_type="report_type", name="בדיקה ב")
        response = await test_client.patch(f"{BASE}/items/{a['id']}", headers=_auth(admin_user),
                                           json={"name": "בדיקה ב"})
        assert response.status_code == 409
        response = await test_client.patch(f"{BASE}/items/{a['id']}", headers=_auth(admin_user),
                                           json={"name": "בדיקה ג"})
        assert response.status_code == 200 and response.json()["name"] == "בדיקה ג"


@pytest.mark.asyncio
class TestReportDefaults:
    async def test_report_type_takes_defaults(self, test_client, test_db, admin_user, manager):
        other = await _user(test_db, "assignee2@test.com")
        item = await _create(test_client, admin_user, checklist_type="report_type", name="גז",
                             default_primary_assignee_id=manager.id, default_reminder_days=30,
                             default_assignee_ids=[other.id, other.id])
        assert item["default_primary_assignee"]["id"] == manager.id
        assert item["default_reminder_days"] == 30
        assert [u["id"] for u in item["default_assignees"]] == [other.id]

    async def test_defaults_are_optional(self, test_client, admin_user):
        item = await _create(test_client, admin_user, checklist_type="report_type", name="ריק")
        assert item["default_primary_assignee"] is None and item["default_reminder_days"] is None
        assert item["default_assignees"] == []

    @pytest.mark.parametrize("field,value", [
        ("default_primary_assignee_id", "admin"),
        ("default_reminder_days", 10),
        ("default_assignee_ids", "admin_list"),
    ])
    async def test_folder_type_refuses_defaults(self, test_client, admin_user, field, value):
        value = {"admin": admin_user.id, "admin_list": [admin_user.id]}.get(value, value)
        response = await test_client.post(f"{BASE}/items", headers=_auth(admin_user),
                                          json={"checklist_type": "folder_type", "name": "x", field: value})
        assert response.status_code == 422 and response.json()["detail"]["code"] == "defaults_not_allowed"
        folder = await _create(test_client, admin_user, name="y")
        response = await test_client.patch(f"{BASE}/items/{folder['id']}", headers=_auth(admin_user),
                                           json={field: value})
        assert response.status_code == 422

    async def test_zero_reminder_days_refused(self, test_client, admin_user):
        response = await test_client.post(f"{BASE}/items", headers=_auth(admin_user),
                                          json={"checklist_type": "report_type", "name": "x", "default_reminder_days": 0})
        assert response.status_code == 422

    async def test_reminder_days_limited_to_180(self, test_client, admin_user):
        url, h = f"{BASE}/items", _auth(admin_user)
        response = await test_client.post(url, headers=h, json={"checklist_type": "report_type", "name": "x",
                                                                "default_reminder_days": 181})
        assert response.status_code == 422
        item = await _create(test_client, admin_user, checklist_type="report_type", name="y",
                             default_reminder_days=180)
        assert item["default_reminder_days"] == 180
        response = await test_client.patch(f"{url}/{item['id']}", headers=h, json={"default_reminder_days": 181})
        assert response.status_code == 422

    async def test_inactive_user_refused(self, test_client, test_db, admin_user):
        gone = await _user(test_db, "gone@test.com", active=False)
        response = await test_client.post(f"{BASE}/items", headers=_auth(admin_user),
                                          json={"checklist_type": "report_type", "name": "x",
                                                "default_assignee_ids": [gone.id]})
        assert response.status_code == 422 and response.json()["detail"]["code"] == "inactive_user"

    async def test_update_and_clear_defaults_with_history(self, test_client, test_db, admin_user, manager):
        item = await _create(test_client, admin_user, checklist_type="report_type", name="גז",
                             default_reminder_days=30, default_assignee_ids=[manager.id])
        response = await test_client.patch(f"{BASE}/items/{item['id']}", headers=_auth(admin_user),
                                           json={"default_reminder_days": None, "default_assignee_ids": [],
                                                 "default_primary_assignee_id": manager.id})
        body = response.json()
        assert response.status_code == 200
        assert body["default_reminder_days"] is None and body["default_assignees"] == []
        assert body["default_primary_assignee"]["id"] == manager.id
        history = (await test_client.get(f"{BASE}/items/{item['id']}/history", headers=_auth(admin_user))).json()
        assert [h["action"] for h in history] == ["updated", "created"]
        assert history[0]["details"]["before"]["default_reminder_days"] == 30
        assert history[0]["details"]["after"]["default_assignee_ids"] == []

    async def test_no_change_writes_no_history(self, test_client, test_db, admin_user):
        item = await _create(test_client, admin_user, description="א")
        await test_client.patch(f"{BASE}/items/{item['id']}", headers=_auth(admin_user), json={"description": "א"})
        assert await _events(test_db, item["id"]) == ["created"]


@pytest.mark.asyncio
class TestOrderAndArchive:
    async def test_new_items_go_last_and_reorder(self, test_client, test_db, admin_user):
        a = await _create(test_client, admin_user, name="א")
        b = await _create(test_client, admin_user, name="ב")
        c = await _create(test_client, admin_user, name="ג")
        assert [i["id"] for i in await _list(test_client, admin_user)] == [a["id"], b["id"], c["id"]]
        response = await test_client.put(f"{BASE}/order", headers=_auth(admin_user),
                                         json={"checklist_type": "folder_type", "item_ids": [c["id"], a["id"], b["id"]]})
        assert response.status_code == 204
        assert [i["id"] for i in await _list(test_client, admin_user)] == [c["id"], a["id"], b["id"]]
        assert await _events(test_db, c["id"]) == ["created", "reordered"]

    async def test_reorder_must_list_every_active_item_once(self, test_client, admin_user):
        a = await _create(test_client, admin_user, name="א")
        b = await _create(test_client, admin_user, name="ב")
        for ids in ([a["id"]], [a["id"], a["id"]], [a["id"], b["id"], 999999]):
            response = await test_client.put(f"{BASE}/order", headers=_auth(admin_user),
                                             json={"checklist_type": "folder_type", "item_ids": ids})
            assert response.status_code == 409, ids

    async def test_archive_hides_and_restore_returns_last(self, test_client, admin_user):
        a = await _create(test_client, admin_user, name="א")
        b = await _create(test_client, admin_user, name="ב")
        archived = (await test_client.post(f"{BASE}/items/{a['id']}/archive", headers=_auth(admin_user))).json()
        assert archived["is_archived"] and archived["archived_by"]["id"] == admin_user.id
        assert [i["id"] for i in await _list(test_client, admin_user)] == [b["id"]]
        assert [i["id"] for i in await _list(test_client, admin_user, include_archived=True)] == [b["id"], a["id"]]
        assert (await test_client.post(f"{BASE}/items/{a['id']}/archive", headers=_auth(admin_user))).status_code == 409
        restored = (await test_client.post(f"{BASE}/items/{a['id']}/restore", headers=_auth(admin_user))).json()
        assert not restored["is_archived"] and restored["archived_by"] is None
        assert [i["id"] for i in await _list(test_client, admin_user)] == [b["id"], a["id"]]
        assert (await test_client.post(f"{BASE}/items/{a['id']}/restore", headers=_auth(admin_user))).status_code == 409

    async def test_archive_needs_manage(self, test_client, test_db, admin_user):
        viewer = await _user(test_db, "viewer2@test.com")
        await _grant(test_db, viewer, "read")
        item = await _create(test_client, admin_user)
        assert (await test_client.post(f"{BASE}/items/{item['id']}/archive", headers=_auth(viewer))).status_code == 403

    async def test_items_are_never_deleted(self, test_client, admin_user):
        item = await _create(test_client, admin_user)
        response = await test_client.delete(f"{BASE}/items/{item['id']}", headers=_auth(admin_user))
        assert response.status_code == 405

    async def test_unknown_item(self, test_client, admin_user):
        assert (await test_client.get(f"{BASE}/items/999999", headers=_auth(admin_user))).status_code == 404


@pytest.mark.asyncio
async def test_no_process_key_column():
    """Decision 20: the catalog has no process field in this scope."""
    assert "process_key" not in ChecklistItem.__table__.columns


async def _patch(client, user, item_id: int, **body):
    return await client.patch(f"{BASE}/items/{item_id}", headers=_auth(user), json=body)


def _code(response) -> str | None:
    detail = response.json().get("detail")
    return detail.get("code") if isinstance(detail, dict) else None


@pytest.mark.asyncio
class TestFolderTypeLinks:
    """A report type belongs to several folder types; managed from the report type."""

    async def _setup(self, client, user):
        f1 = await _create(client, user, name="מעליות")
        f2 = await _create(client, user, name="גז")
        return f1, f2

    async def test_report_type_links_to_several_folder_types(self, test_client, test_db, admin_user):
        f1, f2 = await self._setup(test_client, admin_user)
        r = await _create(test_client, admin_user, checklist_type="report_type", name="בדיקה",
                          linked_item_ids=[f2["id"], f1["id"], f1["id"]])
        assert [i["id"] for i in r["linked_items"]] == [f1["id"], f2["id"]]  # by sort order, de-duplicated
        folders = {i["id"]: i for i in await _list(test_client, admin_user)}
        assert [i["id"] for i in folders[f1["id"]]["linked_items"]] == [r["id"]]  # shown from the other side
        logs = await test_db.execute(select(AuditLog.details).where(
            AuditLog.entity == "checklist_item", AuditLog.entity_id == str(r["id"])))
        assert '"linked_item_ids"' in logs.scalar_one()

    async def test_replace_logs_added_and_removed(self, test_client, test_db, admin_user):
        import json
        f1, f2 = await self._setup(test_client, admin_user)
        r = await _create(test_client, admin_user, checklist_type="report_type", name="בדיקה", linked_item_ids=[f1["id"]])
        response = await _patch(test_client, admin_user, r["id"], linked_item_ids=[f2["id"]])
        assert response.status_code == 200, response.text
        assert [i["id"] for i in response.json()["linked_items"]] == [f2["id"]]
        row = (await test_db.execute(select(AuditLog.details).where(
            AuditLog.entity_id == str(r["id"]), AuditLog.action == "updated"))).scalar_one()
        assert json.loads(row)["links"] == {"added": [f2["id"]], "removed": [f1["id"]]}
        # Same set again: no change, no history.
        await _patch(test_client, admin_user, r["id"], linked_item_ids=[f2["id"]])
        assert await _events(test_db, r["id"]) == ["created", "updated"]
        # null clears.
        cleared = await _patch(test_client, admin_user, r["id"], linked_item_ids=None)
        assert cleared.json()["linked_items"] == []

    async def test_report_type_without_folder_is_allowed(self, test_client, admin_user):
        r = await _create(test_client, admin_user, checklist_type="report_type", name="כללי")
        assert r["linked_items"] == []

    async def test_folder_type_takes_no_links(self, test_client, admin_user):
        f1, f2 = await self._setup(test_client, admin_user)
        response = await _patch(test_client, admin_user, f1["id"], linked_item_ids=[f2["id"]])
        assert response.status_code == 422 and _code(response) == "links_not_allowed"

    async def test_wrong_and_missing_items_are_refused(self, test_client, admin_user):
        f1, _ = await self._setup(test_client, admin_user)
        other = await _create(test_client, admin_user, checklist_type="report_type", name="אחר")
        r = await _create(test_client, admin_user, checklist_type="report_type", name="בדיקה")
        response = await _patch(test_client, admin_user, r["id"], linked_item_ids=[other["id"]])
        assert response.status_code == 422 and _code(response) == "wrong_link_type"
        response = await _patch(test_client, admin_user, r["id"], linked_item_ids=[f1["id"], 999999])
        assert response.status_code == 422 and _code(response) == "unknown_link_item"

    async def test_archive_rules(self, test_client, admin_user):
        f1, f2 = await self._setup(test_client, admin_user)
        r = await _create(test_client, admin_user, checklist_type="report_type", name="בדיקה", linked_item_ids=[f1["id"]])
        await test_client.post(f"{BASE}/items/{f1['id']}/archive", headers=_auth(admin_user))
        # The existing link to an archived folder type is kept and can be removed, not re-added.
        kept = await _patch(test_client, admin_user, r["id"], linked_item_ids=[f1["id"], f2["id"]])
        assert kept.status_code == 200 and {i["id"] for i in kept.json()["linked_items"]} == {f1["id"], f2["id"]}
        assert (await _patch(test_client, admin_user, r["id"], linked_item_ids=[f2["id"]])).status_code == 200
        response = await _patch(test_client, admin_user, r["id"], linked_item_ids=[f1["id"], f2["id"]])
        assert response.status_code == 409 and _code(response) == "archived_item"
        # An archived report type keeps its links (for restore) and gets no new ones.
        archived = (await test_client.post(f"{BASE}/items/{r['id']}/archive", headers=_auth(admin_user))).json()
        assert [i["id"] for i in archived["linked_items"]] == [f2["id"]]
        await test_client.post(f"{BASE}/items/{f1['id']}/restore", headers=_auth(admin_user))
        response = await _patch(test_client, admin_user, r["id"], linked_item_ids=[f1["id"], f2["id"]])
        assert response.status_code == 409 and _code(response) == "archived_item"
        restored = (await test_client.post(f"{BASE}/items/{r['id']}/restore", headers=_auth(admin_user))).json()
        assert [i["id"] for i in restored["linked_items"]] == [f2["id"]]

    async def test_allowed_report_types_of_a_folder_type(self, test_client, admin_user):
        f1, f2 = await self._setup(test_client, admin_user)
        r1 = await _create(test_client, admin_user, checklist_type="report_type", name="א", linked_item_ids=[f1["id"]])
        r2 = await _create(test_client, admin_user, checklist_type="report_type", name="ב", linked_item_ids=[f1["id"], f2["id"]])
        await test_client.post(f"{BASE}/items/{r2['id']}/archive", headers=_auth(admin_user))
        url = f"{BASE}/items/{f1['id']}/report-types"
        active = (await test_client.get(url, headers=_auth(admin_user))).json()
        assert [i["id"] for i in active] == [r1["id"]]  # archived report types are not offered
        every = (await test_client.get(url, headers=_auth(admin_user), params={"active_only": False})).json()
        assert [i["id"] for i in every] == [r1["id"], r2["id"]]
        response = await test_client.get(f"{BASE}/items/{r1['id']}/report-types", headers=_auth(admin_user))
        assert response.status_code == 422 and _code(response) == "wrong_link_type"

    async def test_links_need_manage_and_read(self, test_client, test_db, admin_user, member_user):
        f1, _ = await self._setup(test_client, admin_user)
        r = await _create(test_client, admin_user, checklist_type="report_type", name="בדיקה")
        viewer = await _user(test_db, "links.viewer@test.com")
        await _grant(test_db, viewer, "read")
        assert (await _patch(test_client, viewer, r["id"], linked_item_ids=[f1["id"]])).status_code == 403
        assert (await test_client.get(f"{BASE}/items/{f1['id']}/report-types", headers=_auth(viewer))).status_code == 200
        assert (await test_client.get(f"{BASE}/items/{f1['id']}/report-types",
                                      headers=_auth(member_user))).status_code == 403

    async def test_links_stay_within_one_module(self):
        from backend.models.checklist_item import CHECKLIST_TYPES as TYPES
        for spec in TYPES.values():
            if spec.links_to:
                assert TYPES[spec.links_to].module == spec.module


@pytest.mark.asyncio
class TestArchivedLinksThroughTheApi:
    """Archive rules hold for direct API calls, not only through the screen."""

    async def test_create_refuses_an_archived_folder_type(self, test_client, admin_user):
        folder = await _create(test_client, admin_user, name="ארכיון")
        await test_client.post(f"{BASE}/items/{folder['id']}/archive", headers=_auth(admin_user))
        response = await test_client.post(f"{BASE}/items", headers=_auth(admin_user), json={
            "checklist_type": "report_type", "name": "חדש", "linked_item_ids": [folder["id"]]})
        assert response.status_code == 409 and _code(response) == "archived_item"
        names = [i["name"] for i in await _list(test_client, admin_user, "report_type", include_archived=True)]
        assert "חדש" not in names  # nothing was created

    async def test_folder_side_has_no_link_write(self, test_client, admin_user):
        folder = await _create(test_client, admin_user, name="תיקייה")
        report = await _create(test_client, admin_user, checklist_type="report_type", name="דוח")
        response = await test_client.post(f"{BASE}/items", headers=_auth(admin_user), json={
            "checklist_type": "folder_type", "name": "עם שיוך", "linked_item_ids": [report["id"]]})
        assert response.status_code == 422 and _code(response) == "links_not_allowed"
        response = await _patch(test_client, admin_user, folder["id"], linked_item_ids=[report["id"]])
        assert response.status_code == 422 and _code(response) == "links_not_allowed"


@pytest.mark.asyncio
class TestEmptyDescription:
    """The screen sends description null when it is empty (it used to raise a 500)."""

    @pytest.mark.parametrize("value", [None, "", "   "])
    async def test_create_and_clear_with_empty_description(self, test_client, admin_user, value):
        item = await _create(test_client, admin_user, name=f"ריק {value!r}", description=value)
        assert item["description"] is None
        filled = await _patch(test_client, admin_user, item["id"], description="תיאור")
        assert filled.status_code == 200 and filled.json()["description"] == "תיאור"
        cleared = await _patch(test_client, admin_user, item["id"], description=value)
        assert cleared.status_code == 200, cleared.text
        assert cleared.json()["description"] is None

    async def test_too_long_description_is_still_refused(self, test_client, admin_user):
        from backend.schemas.checklist_item import DESCRIPTION_MAX_LENGTH
        body = {"checklist_type": "folder_type", "name": "ארוך", "description": "x" * (DESCRIPTION_MAX_LENGTH + 1)}
        assert (await test_client.post(f"{BASE}/items", headers=_auth(admin_user), json=body)).status_code == 422
        body["description"] = "x" * DESCRIPTION_MAX_LENGTH
        assert (await test_client.post(f"{BASE}/items", headers=_auth(admin_user), json=body)).status_code == 201
