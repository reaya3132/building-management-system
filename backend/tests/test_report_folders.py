"""Report folders (Reports Module V8, stage 3): temporary access, default name, buildings,
duplicates (archived restored on create), archive / restore, archived folders read-only,
history, and atomicity of refused requests."""
from __future__ import annotations

import pytest
import pytest_asyncio
from sqlalchemy import func, select

from backend.core.security import create_access_token, hash_password
from backend.iam.engine import PermissionsEngine
from backend.models.audit_log import AuditLog
from backend.models.building import Building
from backend.models.checklist_item import ChecklistItem
from backend.models.project import Project
from backend.models.report_folder import ReportFolder, ReportFolderAddress
from backend.models.user import User, UserRole

pytestmark = pytest.mark.asyncio


def _auth(user: User) -> dict:
    return {"Authorization": f"Bearer {create_access_token(user.id)}"}


def _base(project_id: int) -> str:
    return f"/api/v1/projects/{project_id}/report-folders"


async def _user(db, email: str, role: str = UserRole.MEMBER.value) -> User:
    user = User(email=email, password_hash=hash_password("x"), full_name=email.split("@")[0],
                role=role, is_active=True, email_verified=True)
    db.add(user)
    await db.commit()
    return user


async def _project(db, name: str, *, manager_id: int | None = None, active: bool = True) -> Project:
    project = Project(name=name, is_parent_project=True, is_active=active, manager_id=manager_id)
    db.add(project)
    await db.commit()
    return project


async def _building(db, project: Project, name: str) -> Building:
    building = Building(name=name, project_id=project.id)
    db.add(building)
    await db.commit()
    return building


async def _item(db, admin: User, name: str, checklist_type: str = "folder_type", *,
                archived: bool = False) -> ChecklistItem:
    from datetime import datetime
    item = ChecklistItem(checklist_type=checklist_type, name=name, created_by_user_id=admin.id)
    if archived:
        item.archived_at = datetime.utcnow()
        item.archived_by_user_id = admin.id
    db.add(item)
    await db.commit()
    return item


async def _events(db, folder_id: int) -> list[str]:
    rows = await db.execute(select(AuditLog.action).where(
        AuditLog.entity == "report_folder", AuditLog.entity_id == str(folder_id)).order_by(AuditLog.id))
    return list(rows.scalars())


async def _count(db, model) -> int:
    return (await db.execute(select(func.count()).select_from(model))).scalar_one()


@pytest_asyncio.fixture
async def env(test_db, admin_user):
    """A project with a manager, two buildings of its own, a building of another
    project, an active and an archived folder type, a report type, and a viewer."""
    pm = await _user(test_db, "pm@test.com")
    viewer = await _user(test_db, "viewer@test.com")
    outsider = await _user(test_db, "outsider@test.com")
    project = await _project(test_db, "פרויקט א", manager_id=pm.id)
    other = await _project(test_db, "פרויקט ב")
    engine = PermissionsEngine(test_db)
    await engine.grant_resource_permission(viewer.id, "report_folder", "*", "read")  # global view
    await test_db.commit()
    b1 = await _building(test_db, project, "בניין ב")
    b2 = await _building(test_db, project, "בניין א")
    foreign = await _building(test_db, other, "זר")
    ft = await _item(test_db, admin_user, "מעליות")
    ft_archived = await _item(test_db, admin_user, "גנרטור", archived=True)
    rt = await _item(test_db, admin_user, "בדיקת מעלית", "report_type")

    class E:
        pass
    e = E()
    e.admin, e.pm, e.viewer, e.outsider = admin_user, pm, viewer, outsider
    e.project, e.other = project, other
    e.b1, e.b2, e.foreign = b1, b2, foreign
    e.ft, e.ft_archived, e.rt = ft, ft_archived, rt
    e.url = _base(project.id)
    return e


async def _create(client, user, url, **body):
    return await client.post(url, headers=_auth(user), json=body)


async def _created(client, user, url, **body) -> dict:
    response = await _create(client, user, url, **body)
    assert response.status_code == 201, response.text
    return response.json()


# ── access ────────────────────────────────────────────────────────────────────

class TestAccess:
    async def test_admin_and_project_manager_manage(self, test_client, env):
        await _created(test_client, env.admin, env.url, folder_type_item_id=env.ft.id, name="א")
        await _created(test_client, env.pm, env.url, folder_type_item_id=env.ft.id, name="ב")

    async def test_super_admin_manages(self, test_client, test_db, env):
        sa = await _user(test_db, "sa@test.com", role="SuperAdmin")
        await _created(test_client, sa, env.url, folder_type_item_id=env.ft.id)

    async def test_viewer_reads_but_cannot_manage(self, test_client, env):
        folder = await _created(test_client, env.admin, env.url, folder_type_item_id=env.ft.id)
        h = _auth(env.viewer)
        assert (await test_client.get(env.url, headers=h)).status_code == 200
        assert (await test_client.get(f"{env.url}/{folder['id']}", headers=h)).status_code == 200
        assert (await test_client.get(f"{env.url}/{folder['id']}/history", headers=h)).status_code == 200
        for method, path, body in (
            ("post", env.url, {"folder_type_item_id": env.ft.id, "name": "x"}),
            ("put", f"{env.url}/{folder['id']}", {"name": "x"}),
            ("post", f"{env.url}/{folder['id']}/archive", None),
            ("post", f"{env.url}/{folder['id']}/restore", None),
            ("get", f"{env.url}/folder-types", None),
        ):
            response = await test_client.request(method, path, headers=h, json=body)
            assert response.status_code == 403, (method, path, response.text)

    async def test_user_without_project_view_is_refused(self, test_client, env):
        assert (await test_client.get(env.url, headers=_auth(env.outsider))).status_code == 403

    async def test_manager_of_another_project_cannot_manage(self, test_client, test_db, env):
        await PermissionsEngine(test_db).grant_resource_permission(env.pm.id, "project", str(env.other.id), "read")
        await test_db.commit()
        response = await _create(test_client, env.pm, _base(env.other.id), folder_type_item_id=env.ft.id)
        assert response.status_code == 403

    async def test_unauthenticated(self, test_client, env):
        assert (await test_client.get(env.url)).status_code == 401


# ── create and name ───────────────────────────────────────────────────────────

class TestCreate:
    async def test_default_name_is_the_folder_type_name(self, test_client, env):
        for name in (None, "", "   \t "):
            body = {"folder_type_item_id": env.ft.id, "building_ids": []}
            if name is not None:
                body["name"] = name
            # each differs by buildings so none is a duplicate of the previous
            body["building_ids"] = {None: [], "": [env.b1.id], "   \t ": [env.b2.id]}[name]
            folder = await _created(test_client, env.admin, env.url, **body)
            assert folder["name"] == "מעליות"
            assert folder["folder_type"] == {"id": env.ft.id, "name": "מעליות", "is_archived": False}

    async def test_custom_name_is_cleaned_and_kept(self, test_client, env):
        folder = await _created(test_client, env.admin, env.url, folder_type_item_id=env.ft.id,
                                name="  מעליות   בניין  צפוני ")
        assert folder["name"] == "מעליות בניין צפוני"

    async def test_name_is_independent_of_the_type(self, test_client, test_db, env):
        folder = await _created(test_client, env.admin, env.url, folder_type_item_id=env.ft.id)
        env.ft.name = "מעליות חדש"
        await test_db.commit()
        got = (await test_client.get(f"{env.url}/{folder['id']}", headers=_auth(env.admin))).json()
        assert got["name"] == "מעליות"
        assert got["folder_type"]["name"] == "מעליות חדש"

    async def test_buildings_sorted_by_name_and_not_in_the_name(self, test_client, env):
        folder = await _created(test_client, env.admin, env.url, folder_type_item_id=env.ft.id,
                                building_ids=[env.b1.id, env.b2.id])
        assert [b["name"] for b in folder["buildings"]] == ["בניין א", "בניין ב"]
        assert folder["name"] == "מעליות"
        assert folder["restored_existing"] is False

    async def test_name_too_long(self, test_client, env):
        response = await _create(test_client, env.admin, env.url, folder_type_item_id=env.ft.id, name="א" * 256)
        assert response.status_code == 422

    @pytest.mark.parametrize("case, code, status", [
        ("unknown_type", "unknown_folder_type", 422),
        ("report_type", "wrong_folder_type", 422),
        ("archived_type", "archived_folder_type", 409),
        ("foreign_building", "building_not_in_project", 422),
        ("unknown_building", "unknown_building", 422),
        ("duplicate_building", "duplicate_building", 422),
    ])
    async def test_refusals_leave_nothing(self, test_client, test_db, env, case, code, status):
        body = {"folder_type_item_id": env.ft.id, "building_ids": [env.b1.id]}
        if case == "unknown_type":
            body["folder_type_item_id"] = 999999
        elif case == "report_type":
            body["folder_type_item_id"] = env.rt.id
        elif case == "archived_type":
            body["folder_type_item_id"] = env.ft_archived.id
        elif case == "foreign_building":
            body["building_ids"] = [env.b1.id, env.foreign.id]
        elif case == "unknown_building":
            body["building_ids"] = [999999]
        elif case == "duplicate_building":
            body["building_ids"] = [env.b1.id, env.b1.id]
        response = await _create(test_client, env.admin, env.url, **body)
        assert response.status_code == status, response.text
        assert response.json()["detail"]["code"] == code
        assert await _count(test_db, ReportFolder) == 0
        assert await _count(test_db, ReportFolderAddress) == 0
        assert (await test_db.execute(select(func.count()).select_from(AuditLog)
                                      .where(AuditLog.entity == "report_folder"))).scalar_one() == 0

    async def test_archived_project(self, test_client, test_db, env):
        env.project.is_active = False
        await test_db.commit()
        response = await _create(test_client, env.admin, env.url, folder_type_item_id=env.ft.id)
        assert response.status_code == 409 and response.json()["detail"]["code"] == "project_archived"

    async def test_unknown_project(self, test_client, env):
        response = await _create(test_client, env.admin, _base(999999), folder_type_item_id=env.ft.id)
        assert response.status_code in (403, 404)

    async def test_project_and_type_cannot_be_sent_on_update(self, test_client, env):
        folder = await _created(test_client, env.admin, env.url, folder_type_item_id=env.ft.id)
        for body in ({"folder_type_item_id": env.ft.id}, {"project_id": env.other.id}):
            response = await test_client.put(f"{env.url}/{folder['id']}", headers=_auth(env.admin), json=body)
            assert response.status_code == 422

    async def test_unknown_field_on_create(self, test_client, env):
        response = await _create(test_client, env.admin, env.url, folder_type_item_id=env.ft.id, project_id=1)
        assert response.status_code == 422

    async def test_folder_types_lists_active_only(self, test_client, env):
        response = await test_client.get(f"{env.url}/folder-types", headers=_auth(env.pm))
        assert response.status_code == 200
        assert [t["name"] for t in response.json()] == ["מעליות"]


# ── duplicates ────────────────────────────────────────────────────────────────

class TestDuplicates:
    async def test_same_name_same_buildings_refused(self, test_client, env):
        await _created(test_client, env.admin, env.url, folder_type_item_id=env.ft.id,
                       name="מעליות", building_ids=[env.b1.id, env.b2.id])
        response = await _create(test_client, env.admin, env.url, folder_type_item_id=env.ft.id,
                                 name="  מעליות ", building_ids=[env.b2.id, env.b1.id])  # order ignored
        assert response.status_code == 409 and response.json()["detail"]["code"] == "duplicate_folder"

    async def test_name_compared_case_insensitively(self, test_client, env):
        await _created(test_client, env.admin, env.url, folder_type_item_id=env.ft.id, name="Lifts")
        response = await _create(test_client, env.admin, env.url, folder_type_item_id=env.ft.id, name="LIFTS")
        assert response.status_code == 409

    async def test_same_name_other_buildings_allowed(self, test_client, env):
        await _created(test_client, env.admin, env.url, folder_type_item_id=env.ft.id, building_ids=[env.b1.id])
        await _created(test_client, env.admin, env.url, folder_type_item_id=env.ft.id, building_ids=[env.b2.id])
        await _created(test_client, env.admin, env.url, folder_type_item_id=env.ft.id, building_ids=[])

    async def test_same_name_in_another_project_allowed(self, test_client, env):
        await _created(test_client, env.admin, env.url, folder_type_item_id=env.ft.id)
        await _created(test_client, env.admin, _base(env.other.id), folder_type_item_id=env.ft.id)

    async def test_create_restores_an_identical_archived_folder(self, test_client, test_db, env):
        h = _auth(env.admin)
        folder = await _created(test_client, env.admin, env.url, folder_type_item_id=env.ft.id,
                                building_ids=[env.b1.id])
        assert (await test_client.post(f"{env.url}/{folder['id']}/archive", headers=h)).status_code == 200
        response = await _create(test_client, env.admin, env.url, folder_type_item_id=env.ft.id,
                                 building_ids=[env.b1.id])
        assert response.status_code == 200
        body = response.json()
        assert body["id"] == folder["id"] and body["restored_existing"] is True and body["is_archived"] is False
        assert await _count(test_db, ReportFolder) == 1
        assert await _events(test_db, folder["id"]) == ["created", "archived", "restored_existing"]

    async def test_rename_into_duplicate_refused(self, test_client, test_db, env):
        await _created(test_client, env.admin, env.url, folder_type_item_id=env.ft.id, name="א")
        b = await _created(test_client, env.admin, env.url, folder_type_item_id=env.ft.id, name="ב")
        response = await test_client.put(f"{env.url}/{b['id']}", headers=_auth(env.admin), json={"name": "א"})
        assert response.status_code == 409 and response.json()["detail"]["code"] == "duplicate_folder"
        assert (await test_db.get(ReportFolder, b["id"])).name == "ב"

    async def test_building_change_into_duplicate_of_archived_refused(self, test_client, env):
        h = _auth(env.admin)
        a = await _created(test_client, env.admin, env.url, folder_type_item_id=env.ft.id, building_ids=[env.b1.id])
        await test_client.post(f"{env.url}/{a['id']}/archive", headers=h)
        b = await _created(test_client, env.admin, env.url, folder_type_item_id=env.ft.id, building_ids=[])
        response = await test_client.put(f"{env.url}/{b['id']}", headers=h, json={"building_ids": [env.b1.id]})
        assert response.status_code == 409


# ── update ────────────────────────────────────────────────────────────────────

class TestUpdate:
    async def test_rename_and_change_buildings(self, test_client, test_db, env):
        h = _auth(env.pm)
        folder = await _created(test_client, env.pm, env.url, folder_type_item_id=env.ft.id,
                                building_ids=[env.b1.id])
        response = await test_client.put(f"{env.url}/{folder['id']}", headers=h,
                                         json={"name": "שם חדש", "building_ids": [env.b2.id]})
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["name"] == "שם חדש" and [b["id"] for b in body["buildings"]] == [env.b2.id]
        assert body["folder_type"]["id"] == env.ft.id
        assert await _events(test_db, folder["id"]) == ["created", "renamed", "buildings_changed"]
        log = (await test_db.execute(select(AuditLog).where(AuditLog.action == "buildings_changed"))).scalar_one()
        assert '"added": [%d]' % env.b2.id in log.details and '"removed": [%d]' % env.b1.id in log.details

    async def test_removing_a_building_keeps_the_building(self, test_client, test_db, env):
        folder = await _created(test_client, env.admin, env.url, folder_type_item_id=env.ft.id,
                                building_ids=[env.b1.id, env.b2.id])
        await test_client.put(f"{env.url}/{folder['id']}", headers=_auth(env.admin), json={"building_ids": []})
        assert await _count(test_db, ReportFolderAddress) == 0
        assert await test_db.get(Building, env.b1.id) is not None

    async def test_no_change_logs_nothing(self, test_client, test_db, env):
        folder = await _created(test_client, env.admin, env.url, folder_type_item_id=env.ft.id)
        response = await test_client.put(f"{env.url}/{folder['id']}", headers=_auth(env.admin),
                                         json={"name": " מעליות "})
        assert response.status_code == 200
        assert await _events(test_db, folder["id"]) == ["created"]

    async def test_blank_name_on_update_refused(self, test_client, env):
        folder = await _created(test_client, env.admin, env.url, folder_type_item_id=env.ft.id)
        response = await test_client.put(f"{env.url}/{folder['id']}", headers=_auth(env.admin), json={"name": "  "})
        assert response.status_code == 422 and response.json()["detail"]["code"] == "blank_name"

    async def test_foreign_building_on_update_changes_nothing(self, test_client, test_db, env):
        folder = await _created(test_client, env.admin, env.url, folder_type_item_id=env.ft.id,
                                building_ids=[env.b1.id])
        response = await test_client.put(f"{env.url}/{folder['id']}", headers=_auth(env.admin),
                                         json={"name": "אחר", "building_ids": [env.foreign.id]})
        assert response.status_code == 422
        assert (await test_db.get(ReportFolder, folder["id"])).name == "מעליות"
        assert await _count(test_db, ReportFolderAddress) == 1

    async def test_folder_of_another_project_is_404(self, test_client, env):
        folder = await _created(test_client, env.admin, env.url, folder_type_item_id=env.ft.id)
        other_url = _base(env.other.id)
        h = _auth(env.admin)
        assert (await test_client.get(f"{other_url}/{folder['id']}", headers=h)).status_code == 404
        assert (await test_client.put(f"{other_url}/{folder['id']}", headers=h, json={"name": "x"})).status_code == 404

    async def test_no_delete_route(self, test_client, env):
        folder = await _created(test_client, env.admin, env.url, folder_type_item_id=env.ft.id)
        response = await test_client.delete(f"{env.url}/{folder['id']}", headers=_auth(env.admin))
        assert response.status_code == 405


# ── archive / restore ─────────────────────────────────────────────────────────

class TestArchive:
    async def test_archive_restore_cycle(self, test_client, test_db, env):
        h = _auth(env.pm)
        folder = await _created(test_client, env.pm, env.url, folder_type_item_id=env.ft.id)
        archived = (await test_client.post(f"{env.url}/{folder['id']}/archive", headers=h)).json()
        assert archived["is_archived"] is True and archived["archived_by"]["id"] == env.pm.id
        assert (await test_client.get(env.url, headers=h)).json() == []
        assert [f["id"] for f in (await test_client.get(env.url, headers=h, params={"archived": True})).json()] \
            == [folder["id"]]
        restored = (await test_client.post(f"{env.url}/{folder['id']}/restore", headers=h)).json()
        assert restored["is_archived"] is False and restored["archived_by"] is None
        assert await _events(test_db, folder["id"]) == ["created", "archived", "restored"]

    async def test_archived_folder_is_read_only_but_visible(self, test_client, env):
        h = _auth(env.admin)
        folder = await _created(test_client, env.admin, env.url, folder_type_item_id=env.ft.id)
        await test_client.post(f"{env.url}/{folder['id']}/archive", headers=h)
        response = await test_client.put(f"{env.url}/{folder['id']}", headers=h, json={"name": "x"})
        assert response.status_code == 409 and response.json()["detail"]["code"] == "folder_archived"
        vh = _auth(env.viewer)
        assert (await test_client.get(f"{env.url}/{folder['id']}", headers=vh)).json()["is_archived"] is True
        assert len((await test_client.get(f"{env.url}/{folder['id']}/history", headers=vh)).json()) == 2

    async def test_double_archive_and_restore_of_active(self, test_client, env):
        h = _auth(env.admin)
        folder = await _created(test_client, env.admin, env.url, folder_type_item_id=env.ft.id)
        r = await test_client.post(f"{env.url}/{folder['id']}/restore", headers=h)
        assert r.status_code == 409 and r.json()["detail"]["code"] == "not_archived"
        await test_client.post(f"{env.url}/{folder['id']}/archive", headers=h)
        r = await test_client.post(f"{env.url}/{folder['id']}/archive", headers=h)
        assert r.status_code == 409 and r.json()["detail"]["code"] == "already_archived"

    async def test_restore_needs_active_project(self, test_client, test_db, env):
        h = _auth(env.admin)
        folder = await _created(test_client, env.admin, env.url, folder_type_item_id=env.ft.id)
        await test_client.post(f"{env.url}/{folder['id']}/archive", headers=h)
        env.project.is_active = False
        await test_db.commit()
        r = await test_client.post(f"{env.url}/{folder['id']}/restore", headers=h)
        assert r.status_code == 409 and r.json()["detail"]["code"] == "project_archived"

    async def test_history_newest_first_with_users(self, test_client, env):
        folder = await _created(test_client, env.pm, env.url, folder_type_item_id=env.ft.id)
        await test_client.post(f"{env.url}/{folder['id']}/archive", headers=_auth(env.admin))
        history = (await test_client.get(f"{env.url}/{folder['id']}/history", headers=_auth(env.pm))).json()
        assert [(h["action"], h["user_id"]) for h in history] == [("archived", env.admin.id),
                                                                  ("created", env.pm.id)]
        assert history[1]["details"]["name"] == "מעליות"


# ── parent projects only ──────────────────────────────────────────────────────

async def _non_parent(db, env, kind: str) -> Project:
    """A subproject of env.project, or a regular project; env.pm manages it (env.viewer
    views every folder through the global grant)."""
    project = Project(name=f"{kind} project", is_parent_project=False, is_active=True, manager_id=env.pm.id,
                      relation_project=env.project.id if kind == "sub" else None)
    db.add(project)
    await db.commit()
    return project


async def _folder_in(db, env, project: Project) -> ReportFolder:
    """A folder written straight to the DB (the API cannot create one there)."""
    folder = ReportFolder(project_id=project.id, folder_type_item_id=env.ft.id, name="ישנה",
                          created_by_user_id=env.admin.id)
    db.add(folder)
    await db.commit()
    return folder


@pytest.mark.parametrize("kind", ["sub", "regular"])
class TestParentProjectsOnly:
    async def test_create_refused(self, test_client, test_db, env, kind):
        project = await _non_parent(test_db, env, kind)
        for user in (env.admin, env.pm):
            response = await _create(test_client, user, _base(project.id), folder_type_item_id=env.ft.id)
            assert response.status_code == 422, response.text
            assert response.json()["detail"]["code"] == "project_not_parent"
        assert await _count(test_db, ReportFolder) == 0

    async def test_folder_types_refused(self, test_client, test_db, env, kind):
        project = await _non_parent(test_db, env, kind)
        response = await test_client.get(f"{_base(project.id)}/folder-types", headers=_auth(env.admin))
        assert response.status_code == 422

    async def test_changes_refused_even_on_an_existing_folder(self, test_client, test_db, env, kind):
        project = await _non_parent(test_db, env, kind)
        folder = await _folder_in(test_db, env, project)
        url, h = f"{_base(project.id)}/{folder.id}", _auth(env.admin)
        for method, path, body in (("put", url, {"name": "x"}), ("post", f"{url}/archive", None),
                                   ("post", f"{url}/restore", None)):
            response = await test_client.request(method, path, headers=h, json=body)
            assert response.status_code == 422, (method, path, response.text)
        assert await _events(test_db, folder.id) == []

    async def test_reads_are_404(self, test_client, test_db, env, kind):
        project = await _non_parent(test_db, env, kind)
        folder = await _folder_in(test_db, env, project)
        h = _auth(env.viewer)
        for path in (_base(project.id), f"{_base(project.id)}/{folder.id}",
                     f"{_base(project.id)}/{folder.id}/history"):
            assert (await test_client.get(path, headers=h)).status_code == 404, path

    async def test_permission_is_checked_before_the_rule(self, test_client, test_db, env, kind):
        project = await _non_parent(test_db, env, kind)
        response = await _create(test_client, env.viewer, _base(project.id), folder_type_item_id=env.ft.id)
        assert response.status_code == 403




# ── temporary global permission report_folder ─────────────────────────────────

class TestGlobalPermission:
    async def test_project_view_alone_is_not_enough(self, test_client, test_db, env):
        project_viewer = await _user(test_db, "project.viewer@test.com")
        await PermissionsEngine(test_db).grant_resource_permission(project_viewer.id, "project",
                                                                   str(env.project.id), "read")
        await test_db.commit()
        assert (await test_client.get(env.url, headers=_auth(project_viewer))).status_code == 403

    async def test_global_read_views_every_parent_project(self, test_client, env):
        await _created(test_client, env.admin, _base(env.other.id), folder_type_item_id=env.ft.id)
        h = _auth(env.viewer)
        for project in (env.project, env.other):
            assert (await test_client.get(_base(project.id), headers=h)).status_code == 200

    async def test_global_update_manages_every_parent_project(self, test_client, test_db, env):
        editor = await _user(test_db, "folders.editor@test.com")
        await PermissionsEngine(test_db).grant_resource_permission(editor.id, "report_folder", "*", "update")
        await test_db.commit()
        for project in (env.project, env.other):
            url = _base(project.id)
            folder = await _created(test_client, editor, url, folder_type_item_id=env.ft.id)
            h = _auth(editor)
            assert (await test_client.put(f"{url}/{folder['id']}", headers=h, json={"name": "x"})).status_code == 200
            assert (await test_client.post(f"{url}/{folder['id']}/archive", headers=h)).status_code == 200
            assert (await test_client.post(f"{url}/{folder['id']}/restore", headers=h)).status_code == 200
            assert (await test_client.get(url, headers=h)).status_code == 200  # update allows viewing

    async def test_project_manager_without_grant_only_on_own_project(self, test_client, env):
        await _created(test_client, env.pm, env.url, folder_type_item_id=env.ft.id)
        other = _base(env.other.id)
        h = _auth(env.pm)
        assert (await test_client.get(env.url, headers=h)).status_code == 200
        assert (await test_client.get(other, headers=h)).status_code == 403
        assert (await _create(test_client, env.pm, other, folder_type_item_id=env.ft.id)).status_code == 403

    async def test_report_folder_is_a_resource_type_admins_hold(self, test_db, env):
        engine = PermissionsEngine(test_db)
        for action in ("read", "update"):
            assert await engine.has_permission(user_id=env.admin.id, action=action, resource_type="report_folder")
            assert not await engine.has_permission(user_id=env.outsider.id, action=action,
                                                   resource_type="report_folder")


class TestProjectChoices:
    URL = "/api/v1/report-folders/projects"

    async def test_every_parent_project_for_every_user_id_and_name_only(self, test_client, test_db, env):
        await _non_parent(test_db, env, "sub")
        await _non_parent(test_db, env, "regular")
        for user in (env.admin, env.viewer, env.outsider):
            body = (await test_client.get(self.URL, headers=_auth(user))).json()
            assert body == [{"id": env.project.id, "name": "פרויקט א", "is_active": True},
                            {"id": env.other.id, "name": "פרויקט ב", "is_active": True}]

    async def test_archived_projects_only_on_request(self, test_client, test_db, env):
        env.other.is_active = False
        await test_db.commit()
        h = _auth(env.outsider)
        assert [p["id"] for p in (await test_client.get(self.URL, headers=h)).json()] == [env.project.id]
        listed = (await test_client.get(self.URL, headers=h, params={"include_archived": True})).json()
        assert {p["id"]: p["is_active"] for p in listed} == {env.project.id: True, env.other.id: False}

    async def test_unauthenticated(self, test_client, env):
        assert (await test_client.get(self.URL)).status_code == 401


class TestProjectManagerRole:
    """A project manager is anyone the IAM sees as ProjectManager: manager_id or an explicit role."""

    async def test_explicit_project_manager_role_manages_that_project_only(self, test_client, test_db, env):
        lead = await _user(test_db, "lead@test.com")
        engine = PermissionsEngine(test_db)
        await engine.grant_project_role(lead.id, env.project.id, "ProjectManager")
        await test_db.commit()
        folder = await _created(test_client, lead, env.url, folder_type_item_id=env.ft.id)
        assert (await test_client.get(env.url, headers=_auth(lead))).status_code == 200
        assert (await test_client.get(_base(env.other.id), headers=_auth(lead))).status_code == 403
        await engine.revoke_project_role(lead.id, env.project.id, "ProjectManager")
        await test_db.commit()
        response = await test_client.put(f"{env.url}/{folder['id']}", headers=_auth(lead), json={"name": "x"})
        assert response.status_code == 403

    async def test_other_project_roles_do_not_manage(self, test_client, test_db, env):
        member = await _user(test_db, "contributor@test.com")
        await PermissionsEngine(test_db).grant_project_role(member.id, env.project.id, "ProjectContributor")
        await test_db.commit()
        assert (await test_client.get(env.url, headers=_auth(member))).status_code == 403


class TestBuildingChoices:
    async def test_editors_see_the_project_buildings_by_name(self, test_client, test_db, env):
        url = f"{env.url}/buildings"
        for user in (env.admin, env.pm):
            response = await test_client.get(url, headers=_auth(user))
            assert response.status_code == 200
            assert response.json() == [{"id": env.b2.id, "name": "בניין א"}, {"id": env.b1.id, "name": "בניין ב"}]
        editor = await _user(test_db, "editor.buildings@test.com")
        await PermissionsEngine(test_db).grant_resource_permission(editor.id, "report_folder", "*", "update")
        await test_db.commit()
        assert (await test_client.get(url, headers=_auth(editor))).status_code == 200

    async def test_viewers_and_others_cannot(self, test_client, env):
        for user in (env.viewer, env.outsider):
            assert (await test_client.get(f"{env.url}/buildings", headers=_auth(user))).status_code == 403
        assert (await test_client.get(f"{_base(env.other.id)}/buildings", headers=_auth(env.pm))).status_code == 403
