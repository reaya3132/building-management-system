"""Periodic reports (Reports Module V8, stage 4): dates and colours, creation from a folder
(options with disabled buildings, atomic multi-create, catalog defaults), editing, Complete
Setup, cycles, stop / resume tracking, delete in preparation, archive / restore with the
folder, read-only reports in an archived folder, shared access, history."""
from __future__ import annotations

from datetime import date, datetime, timedelta

import pytest
import pytest_asyncio
from sqlalchemy import func, select

from backend.core.security import create_access_token, hash_password
from backend.iam.engine import PermissionsEngine
from backend.models.audit_log import AuditLog
from backend.models.building import Building
from backend.models.checklist_item import ChecklistFolderTypeReportType, ChecklistItem, ChecklistItemDefaultAssignee
from backend.models.periodic_report import PeriodicReport, PeriodicReportAssignee, ReportCycle
from backend.models.project import Project
from backend.models.report_folder import ReportFolder, ReportFolderAddress
from backend.models.user import User, UserRole
from backend.services.report_periods import add_months, end_date_for, validity_color

pytestmark = pytest.mark.asyncio


# ── pure functions ────────────────────────────────────────────────────────────

class TestPeriods:
    @pytest.mark.parametrize("start, value, unit, end", [
        (date(2026, 1, 1), 10, "day", date(2026, 1, 11)),
        (date(2026, 1, 1), 2, "week", date(2026, 1, 15)),
        (date(2026, 1, 31), 1, "month", date(2026, 2, 28)),
        (date(2028, 1, 31), 1, "month", date(2028, 2, 29)),
        (date(2026, 3, 31), 1, "month", date(2026, 4, 30)),
        (date(2026, 11, 15), 3, "month", date(2027, 2, 15)),
        (date(2026, 1, 1), 1, "month", date(2026, 2, 1)),     # inclusive end, nothing subtracted
    ])
    async def test_end_date(self, start, value, unit, end):
        assert end_date_for(start, value, unit) == end

    async def test_add_months_across_years(self):
        assert add_months(date(2026, 12, 31), 2) == date(2027, 2, 28)

    @pytest.mark.parametrize("state, end, days, today, color", [
        ("preparation", date(2026, 5, 1), 10, date(2026, 4, 1), None),
        ("inactive", None, None, date(2026, 4, 1), None),
        ("active", None, 10, date(2026, 4, 1), "gray"),
        ("active", date(2026, 5, 1), None, date(2026, 4, 1), "gray"),
        ("active", date(2026, 5, 1), 10, date(2026, 4, 20), "green"),
        ("active", date(2026, 5, 1), 10, date(2026, 4, 21), "yellow"),
        ("active", date(2026, 5, 1), 10, date(2026, 5, 1), "yellow"),
        ("active", date(2026, 5, 1), 10, date(2026, 5, 2), "red"),
    ])
    async def test_validity_color(self, state, end, days, today, color):
        assert validity_color(state, end, days, today) == color


# ── fixtures ──────────────────────────────────────────────────────────────────

def _auth(user: User) -> dict:
    return {"Authorization": f"Bearer {create_access_token(user.id)}"}


async def _user(db, email: str, *, active: bool = True, role: str = UserRole.MEMBER.value) -> User:
    user = User(email=email, password_hash=hash_password("x"), full_name=email.split("@")[0], role=role,
                is_active=active, email_verified=True)
    db.add(user)
    await db.commit()
    return user


class E:
    pass


@pytest_asyncio.fixture
async def env(test_db, admin_user):
    db = test_db
    e = E()
    e.admin = admin_user
    e.pm = await _user(db, "pm@test.com")
    e.viewer = await _user(db, "viewer@test.com")
    e.outsider = await _user(db, "outsider@test.com")
    e.a1 = await _user(db, "a1@test.com")
    e.a2 = await _user(db, "a2@test.com")
    e.gone = await _user(db, "gone@test.com", active=False)
    await PermissionsEngine(db).grant_resource_permission(e.viewer.id, "report_folder", "*", "read")
    e.project = Project(name="פרויקט", is_parent_project=True, is_active=True, manager_id=e.pm.id)
    db.add(e.project)
    await db.flush()
    e.b1, e.b2 = Building(name="בניין א", project_id=e.project.id), Building(name="בניין ב", project_id=e.project.id)
    e.ft = ChecklistItem(checklist_type="folder_type", name="מעליות", created_by_user_id=admin_user.id)
    e.rt1 = ChecklistItem(checklist_type="report_type", name="בדיקת מעלית", created_by_user_id=admin_user.id,
                          default_reminder_days=30, default_primary_assignee_id=e.a1.id)
    e.rt2 = ChecklistItem(checklist_type="report_type", name="תסקיר", created_by_user_id=admin_user.id)
    e.rt_unlinked = ChecklistItem(checklist_type="report_type", name="לא מקושר", created_by_user_id=admin_user.id)
    db.add_all([e.b1, e.b2, e.ft, e.rt1, e.rt2, e.rt_unlinked])
    await db.flush()
    db.add_all([ChecklistFolderTypeReportType(folder_type_item_id=e.ft.id, report_type_item_id=t.id,
                                              created_by_user_id=admin_user.id) for t in (e.rt1, e.rt2)])
    db.add_all([ChecklistItemDefaultAssignee(item_id=e.rt1.id, user_id=uid, created_by_user_id=admin_user.id)
                for uid in (e.a1.id, e.a2.id, e.gone.id)])   # a1 is also primary; gone is inactive
    e.folder = ReportFolder(project_id=e.project.id, folder_type_item_id=e.ft.id, name="מעליות",
                            created_by_user_id=admin_user.id)
    e.empty = ReportFolder(project_id=e.project.id, folder_type_item_id=e.ft.id, name="ללא בניינים",
                           created_by_user_id=admin_user.id)
    db.add_all([e.folder, e.empty])
    await db.flush()
    db.add_all([ReportFolderAddress(folder_id=e.folder.id, building_id=b.id, created_by_user_id=admin_user.id)
                for b in (e.b1, e.b2)])
    await db.commit()
    e.furl = f"/api/v1/projects/{e.project.id}/report-folders/{e.folder.id}"
    e.eurl = f"/api/v1/projects/{e.project.id}/report-folders/{e.empty.id}"
    e.rurl = f"/api/v1/projects/{e.project.id}/periodic-reports"
    return e


async def _create(client, user, folder_url, *items):
    return await client.post(f"{folder_url}/reports", headers=_auth(user),
                             json={"items": [{"report_type_item_id": t, "building_id": b}
                                             for t, bs in items for b in (bs or [None])]})


async def _created(client, user, folder_url, *items) -> list[dict]:
    response = await _create(client, user, folder_url, *items)
    assert response.status_code == 201, response.text
    return response.json()


async def _one(client, env, building=None, rt=None) -> dict:
    return (await _created(client, env.admin, env.furl, ((rt or env.rt1).id, [(building or env.b1).id])))[0]


async def _call(client, user, method, url, body=None):
    return await client.request(method, url, headers=_auth(user), json=body)


async def _setup(client, env, report, *, periodicity=None, start=None) -> dict:
    h = _auth(env.admin)
    if periodicity:
        r = await client.put(f"{env.rurl}/{report['id']}", headers=h, json={"periodicity": periodicity})
        assert r.status_code == 200, r.text
    r = await client.post(f"{env.rurl}/{report['id']}/complete-setup", headers=h,
                          json={"start_date": start} if start else {})
    assert r.status_code == 200, r.text
    return r.json()


async def _events(db, report_id: int) -> list[str]:
    rows = await db.execute(select(AuditLog.action).where(
        AuditLog.entity == "periodic_report", AuditLog.entity_id == str(report_id)).order_by(AuditLog.id))
    return list(rows.scalars())


async def _count(db, model, *where) -> int:
    return (await db.execute(select(func.count()).select_from(model).where(*where))).scalar_one()


# ── creation ──────────────────────────────────────────────────────────────────

class TestCreate:
    async def test_one_report_per_building_with_catalog_defaults(self, test_client, test_db, env):
        reports = await _created(test_client, env.admin, env.furl, (env.rt1.id, [env.b2.id, env.b1.id]))
        assert sorted(r["building"]["name"] for r in reports) == ["בניין א", "בניין ב"]
        r = reports[0]
        assert r["name"] == "בדיקת מעלית" and r["lifecycle_state"] == "preparation"
        assert r["reminder_days"] == 30 and r["primary_assignee"]["id"] == env.a1.id
        assert [a["id"] for a in r["assignees"]] == [env.a2.id]   # primary not repeated, inactive skipped
        assert r["current_cycle"] is None and r["validity_color"] is None
        assert await _events(test_db, r["id"]) == ["created"]

    async def test_catalog_change_does_not_change_reports(self, test_client, test_db, env):
        r = await _one(test_client, env)
        env.rt1.default_reminder_days, env.rt1.name = 90, "שם חדש"
        await test_db.commit()
        got = (await _call(test_client, env.admin, "get", f"{env.rurl}/{r['id']}")).json()
        assert got["reminder_days"] == 30 and got["name"] == "בדיקת מעלית"

    async def test_folder_without_buildings(self, test_client, env):
        reports = await _created(test_client, env.admin, env.eurl, (env.rt1.id, []), (env.rt2.id, []))
        assert [r["building"] for r in reports] == [None, None]
        await _created(test_client, env.admin, env.eurl, (env.rt1.id, []))     # another one of the type
        r = await _create(test_client, env.admin, env.eurl, (env.rt2.id, [env.b1.id]))
        assert r.status_code == 422 and r.json()["detail"]["code"] == "folder_has_no_buildings"

    @pytest.mark.parametrize("case, code, status", [
        ("no_building", "building_required", 422),
        ("foreign_building", "building_not_in_folder", 422),
        ("unlinked", "report_type_not_linked", 422),
        ("unknown", "unknown_report_type", 422),
        ("folder_type", "wrong_report_type", 422),
        ("archived", "archived_report_type", 409),
    ])
    async def test_refusals_create_nothing(self, test_client, test_db, env, case, code, status):
        other = Building(name="זר", project_id=env.project.id)
        test_db.add(other)
        if case == "archived":
            env.rt2.archived_at, env.rt2.archived_by_user_id = datetime.utcnow(), env.admin.id
        await test_db.commit()
        items = {
            "no_building": [(env.rt1.id, [])],
            "foreign_building": [(env.rt1.id, [env.b1.id, other.id])],
            "unlinked": [(env.rt1.id, [env.b1.id]), (env.rt_unlinked.id, [env.b1.id])],
            "unknown": [(999999, [env.b1.id])],
            "folder_type": [(env.ft.id, [env.b1.id])],
            "archived": [(env.rt2.id, [env.b1.id])],
        }[case]
        r = await _create(test_client, env.admin, env.furl, *items)
        assert r.status_code == status, r.text
        assert r.json()["detail"]["code"] == code
        assert await _count(test_db, PeriodicReport) == 0

    async def test_several_reports_of_a_type_for_one_building(self, test_client, test_db, env):
        def item(name=None, building=env.b1.id):
            return {"report_type_item_id": env.rt1.id, "building_id": building, "name": name}

        body = {"items": [item("  מעלית   צפונית "), item("מעלית דרומית"), item("  "), item(), item(building=env.b2.id)]}
        r = await test_client.post(f"{env.furl}/reports", headers=_auth(env.admin), json=body)
        assert r.status_code == 201, r.text
        got = sorted((x["building"]["name"], x["name"]) for x in r.json())
        assert got == sorted([("בניין א", "מעלית צפונית"), ("בניין א", "מעלית דרומית"),   # cleaned names
                              ("בניין א", "בדיקת מעלית"), ("בניין א", "בדיקת מעלית"),     # default, same name allowed
                              ("בניין ב", "בדיקת מעלית")])
        assert all(x["reminder_days"] == 30 and x["lifecycle_state"] == "preparation" for x in r.json())
        first, second = r.json()[0], r.json()[1]
        await _setup(test_client, env, first, periodicity={"value": 1, "unit": "month"}, start="2026-01-01")
        other = (await _call(test_client, env.admin, "get", f"{env.rurl}/{second['id']}")).json()
        assert other["lifecycle_state"] == "preparation" and other["current_cycle"] is None    # independent

    async def test_existing_reports_in_any_state_do_not_block(self, test_client, test_db, env):
        await _one(test_client, env, env.b1)                                                   # preparation
        await _setup(test_client, env, await _one(test_client, env, env.b1))                   # inactive
        archived = await _one(test_client, env, env.b1)
        await _call(test_client, env.admin, "post", f"{env.rurl}/{archived['id']}/archive")
        await _one(test_client, env, env.b1)
        r = await _call(test_client, env.admin, "post", f"{env.rurl}/{archived['id']}/restore")
        assert r.status_code == 200 and not r.json()["is_archived"]                            # restore still works
        assert await _count(test_db, PeriodicReport) == 4

    async def test_name_too_long(self, test_client, test_db, env):
        r = await test_client.post(f"{env.furl}/reports", headers=_auth(env.admin), json={"items": [
            {"report_type_item_id": env.rt1.id, "building_id": env.b1.id, "name": "x" * 256}]})
        assert r.status_code == 422 and await _count(test_db, PeriodicReport) == 0

    async def test_options_show_every_building_with_its_reports(self, test_client, env):
        r1 = await _one(test_client, env, env.b1)
        archived = await _one(test_client, env, env.b1)
        await _call(test_client, env.admin, "post", f"{env.rurl}/{archived['id']}/archive")
        options = (await _call(test_client, env.viewer, "get", f"{env.furl}/report-options")).json()
        assert [o["report_type"]["id"] for o in options] == [env.rt1.id, env.rt2.id]   # unlinked not offered
        by_type = {o["report_type"]["id"]: {b["name"]: b["existing"] for b in o["buildings"]} for o in options}
        assert by_type[env.rt1.id]["בניין א"] == [
            {"report_id": r1["id"], "name": "בדיקת מעלית", "state": "preparation"},
            {"report_id": archived["id"], "name": "בדיקת מעלית", "state": "archived"}]
        assert by_type[env.rt1.id]["בניין ב"] == [] and by_type[env.rt2.id]["בניין א"] == []
        assert [b["name"] for b in options[0]["buildings"]] == ["בניין א", "בניין ב"]   # one list, by name

    async def test_options_in_folder_without_buildings(self, test_client, env):
        options = (await _call(test_client, env.admin, "get", f"{env.eurl}/report-options")).json()
        assert options[0]["buildings"] == [{"id": None, "name": None, "existing": []}]


# ── access ────────────────────────────────────────────────────────────────────

class TestAccess:
    async def test_viewer_reads_cannot_change(self, test_client, env):
        r = await _one(test_client, env)
        for method, url in (("get", f"{env.furl}/reports"), ("get", f"{env.rurl}/{r['id']}"),
                            ("get", f"{env.rurl}/{r['id']}/cycles"), ("get", f"{env.rurl}/{r['id']}/history")):
            assert (await _call(test_client, env.viewer, method, url)).status_code == 200, url
        for method, url, body in (("post", f"{env.furl}/reports", {"items": [{"report_type_item_id": env.rt2.id,
                                                                              "building_id": env.b1.id}]}),
                                  ("put", f"{env.rurl}/{r['id']}", {"name": "x"}),
                                  ("delete", f"{env.rurl}/{r['id']}", None),
                                  ("post", f"{env.rurl}/{r['id']}/archive", None)):
            assert (await _call(test_client, env.viewer, method, url, body)).status_code == 403, url

    async def test_outsider_and_project_manager(self, test_client, env):
        assert (await _call(test_client, env.outsider, "get", f"{env.furl}/reports")).status_code == 403
        await _created(test_client, env.pm, env.furl, (env.rt1.id, [env.b1.id]))

    async def test_report_of_another_project_is_404(self, test_client, test_db, env):
        r = await _one(test_client, env)
        other = Project(name="אחר", is_parent_project=True, is_active=True)
        test_db.add(other)
        await test_db.commit()
        url = f"/api/v1/projects/{other.id}/periodic-reports/{r['id']}"
        assert (await _call(test_client, env.admin, "get", url)).status_code == 404


# ── editing ───────────────────────────────────────────────────────────────────

class TestUpdate:
    async def test_edit_details(self, test_client, test_db, env):
        r = await _one(test_client, env)
        body = {"name": "  שם  חדש ", "description": "תיאור", "details": "פרטים", "reminder_days": 180,
                "periodicity": {"value": 6, "unit": "month"}, "primary_assignee_id": env.a2.id,
                "assignee_ids": [env.a1.id]}
        got = (await _call(test_client, env.admin, "put", f"{env.rurl}/{r['id']}", body)).json()
        assert got["name"] == "שם חדש" and got["description"] == "תיאור" and got["details"] == "פרטים"
        assert got["periodicity"] == {"value": 6, "unit": "month"} and got["reminder_days"] == 180
        assert got["primary_assignee"]["id"] == env.a2.id and [a["id"] for a in got["assignees"]] == [env.a1.id]
        assert await _events(test_db, r["id"]) == ["created", "updated"]

    @pytest.mark.parametrize("body", [{"address_building_id": 1}, {"report_type_item_id": 1}, {"folder_id": 1},
                                      {"reminder_days": 181}, {"periodicity": {"value": 31, "unit": "day"}},
                                      {"details": "x" * 5001}])
    async def test_fixed_fields_and_limits(self, test_client, env, body):
        r = await _one(test_client, env)
        assert (await _call(test_client, env.admin, "put", f"{env.rurl}/{r['id']}", body)).status_code == 422

    async def test_assignee_rules(self, test_client, env):
        r = await _one(test_client, env)
        url = f"{env.rurl}/{r['id']}"
        resp = await _call(test_client, env.admin, "put", url, {"assignee_ids": [env.a1.id]})  # a1 is primary
        assert resp.status_code == 422 and resp.json()["detail"]["code"] == "assignee_overlap"
        resp = await _call(test_client, env.admin, "put", url, {"assignee_ids": [env.gone.id]})
        assert resp.status_code == 422 and resp.json()["detail"]["code"] == "inactive_user"

    async def test_active_periodicity_change_not_removal(self, test_client, env):
        r = await _setup(test_client, env, await _one(test_client, env), periodicity={"value": 1, "unit": "month"},
                         start="2026-01-31")
        url = f"{env.rurl}/{r['id']}"
        resp = await _call(test_client, env.admin, "put", url, {"periodicity": None})
        assert resp.status_code == 409 and resp.json()["detail"]["code"] == "periodicity_required"
        got = (await _call(test_client, env.admin, "put", url, {"periodicity": {"value": 2, "unit": "week"}})).json()
        assert got["periodicity"] == {"value": 2, "unit": "week"}
        assert got["current_cycle"]["periodicity"] == {"value": 1, "unit": "month"}   # future cycles only

    async def test_inactive_gets_no_periodicity(self, test_client, env):
        r = await _setup(test_client, env, await _one(test_client, env))
        resp = await _call(test_client, env.admin, "put", f"{env.rurl}/{r['id']}",
                           {"periodicity": {"value": 1, "unit": "month"}})
        assert resp.status_code == 409 and resp.json()["detail"]["code"] == "report_inactive"

    async def test_report_assignee_change_keeps_existing_cycle(self, test_client, env):
        r = await _setup(test_client, env, await _one(test_client, env), periodicity={"value": 1, "unit": "month"},
                         start="2026-01-01")
        got = (await _call(test_client, env.admin, "put", f"{env.rurl}/{r['id']}",
                           {"primary_assignee_id": env.a2.id, "assignee_ids": []})).json()
        assert got["current_cycle"]["primary_assignee"]["id"] == env.a1.id
        assert [a["id"] for a in got["current_cycle"]["assignees"]] == [env.a2.id]


# ── Complete Setup, delete ────────────────────────────────────────────────────

class TestSetup:
    async def test_periodic_needs_start_date_and_creates_first_cycle(self, test_client, test_db, env):
        r = await _one(test_client, env)
        await _call(test_client, env.admin, "put", f"{env.rurl}/{r['id']}", {"periodicity": {"value": 1, "unit": "month"}})
        resp = await _call(test_client, env.admin, "post", f"{env.rurl}/{r['id']}/complete-setup", {})
        assert resp.status_code == 422 and resp.json()["detail"]["code"] == "start_date_required"
        assert await _count(test_db, ReportCycle) == 0
        got = (await _call(test_client, env.admin, "post", f"{env.rurl}/{r['id']}/complete-setup",
                           {"start_date": "2026-01-31"})).json()
        c = got["current_cycle"]
        assert got["lifecycle_state"] == "active" and got["activated_by"]["id"] == env.admin.id
        assert (c["cycle_no"], c["start_date"], c["end_date"]) == (1, "2026-01-31", "2026-02-28")
        assert c["periodicity"] == {"value": 1, "unit": "month"}
        assert c["primary_assignee"]["id"] == env.a1.id and [a["id"] for a in c["assignees"]] == [env.a2.id]
        assert got["validity_color"] in ("green", "yellow", "red")

    async def test_without_periodicity_inactive_without_a_date(self, test_client, env):
        got = await _setup(test_client, env, await _one(test_client, env))
        assert got["lifecycle_state"] == "inactive" and got["validity_color"] is None
        assert got["current_cycle"]["start_date"] is None and got["current_cycle"]["end_date"] is None  # never automatic

    async def test_inactive_with_chosen_start(self, test_client, env):
        got = await _setup(test_client, env, await _one(test_client, env), start="2026-03-01")
        assert got["current_cycle"]["start_date"] == "2026-03-01"

    async def test_twice_refused(self, test_client, env):
        r = await _setup(test_client, env, await _one(test_client, env))
        resp = await _call(test_client, env.admin, "post", f"{env.rurl}/{r['id']}/complete-setup", {})
        assert resp.status_code == 409 and resp.json()["detail"]["code"] == "not_in_preparation"

    async def test_delete_only_in_preparation(self, test_client, test_db, env):
        r = await _one(test_client, env)
        assert (await _call(test_client, env.admin, "delete", f"{env.rurl}/{r['id']}")).status_code == 204
        assert await _count(test_db, PeriodicReport) == 0 and await _count(test_db, PeriodicReportAssignee) == 0
        assert await _events(test_db, r["id"]) == ["created", "deleted"]
        again = await _one(test_client, env)                         # can be created again
        await _setup(test_client, env, again)
        resp = await _call(test_client, env.admin, "delete", f"{env.rurl}/{again['id']}")
        assert resp.status_code == 409 and resp.json()["detail"]["code"] == "not_in_preparation"


# ── tracking and cycles ───────────────────────────────────────────────────────

async def _active(client, env, start="2026-01-01") -> dict:
    return await _setup(client, env, await _one(client, env), periodicity={"value": 1, "unit": "month"}, start=start)


class TestCycles:
    async def test_new_cycle_default_previous_end_and_assignee_copy(self, test_client, env):
        r = await _active(test_client, env)
        c = (await _call(test_client, env.admin, "post", f"{env.rurl}/{r['id']}/cycles", {})).json()
        assert (c["cycle_no"], c["start_date"], c["end_date"]) == (2, "2026-02-01", "2026-03-01")
        assert c["is_current"] and c["primary_assignee"]["id"] == env.a1.id
        c = (await _call(test_client, env.admin, "post", f"{env.rurl}/{r['id']}/cycles",
                         {"start_option": "date", "start_date": "2026-06-10"})).json()
        assert (c["cycle_no"], c["start_date"]) == (3, "2026-06-10")
        cycles = (await _call(test_client, env.admin, "get", f"{env.rurl}/{r['id']}/cycles")).json()
        assert [x["cycle_no"] for x in cycles] == [3, 2, 1] and [x["is_current"] for x in cycles] == [True, False, False]

    async def test_new_cycle_refused_when_inactive_or_stopped(self, test_client, env):
        inactive = await _setup(test_client, env, await _one(test_client, env))
        resp = await _call(test_client, env.admin, "post", f"{env.rurl}/{inactive['id']}/cycles", {})
        assert resp.status_code == 409 and resp.json()["detail"]["code"] == "not_active"
        r = await _setup(test_client, env, await _one(test_client, env, env.b2), periodicity={"value": 1, "unit": "day"},
                         start="2026-01-01")
        await _call(test_client, env.admin, "post", f"{env.rurl}/{r['id']}/stop-tracking")
        resp = await _call(test_client, env.admin, "post", f"{env.rurl}/{r['id']}/cycles", {})
        assert resp.status_code == 409 and resp.json()["detail"]["code"] == "tracking_stopped"

    async def test_stop_and_resume(self, test_client, test_db, env):
        r = await _active(test_client, env)
        url = f"{env.rurl}/{r['id']}"
        got = (await _call(test_client, env.admin, "post", f"{url}/stop-tracking")).json()
        assert got["current_cycle"]["end_date"] is None and got["validity_color"] == "gray"
        assert got["lifecycle_state"] == "active" and got["tracking_stopped_by"]["id"] == env.admin.id
        assert (await _call(test_client, env.admin, "post", f"{url}/stop-tracking")).status_code == 409
        resp = await _call(test_client, env.admin, "post", f"{url}/resume-tracking", {"mode": "reopen"})
        assert resp.status_code == 422 and resp.json()["detail"]["code"] == "end_date_required"
        got = (await _call(test_client, env.admin, "post", f"{url}/resume-tracking",
                           {"mode": "reopen", "end_date": "2026-03-01"})).json()
        assert got["current_cycle"]["end_date"] == "2026-03-01" and got["tracking_stopped_at"] is None
        await _call(test_client, env.admin, "post", f"{url}/stop-tracking")
        got = (await _call(test_client, env.admin, "post", f"{url}/resume-tracking",
                           {"mode": "new_cycle", "start_option": "date", "start_date": "2026-04-01"})).json()
        assert (got["current_cycle"]["cycle_no"], got["current_cycle"]["end_date"]) == (2, "2026-05-01")
        assert await _events(test_db, r["id"]) == ["created", "updated", "setup_completed", "tracking_stopped",
                                                   "tracking_resumed", "tracking_stopped", "tracking_resumed"]

    async def test_stop_refused_on_preparation_and_inactive(self, test_client, env):
        prep = await _one(test_client, env)
        inactive = await _setup(test_client, env, await _one(test_client, env, env.b2))
        for r in (prep, inactive):
            resp = await _call(test_client, env.admin, "post", f"{env.rurl}/{r['id']}/stop-tracking")
            assert resp.status_code == 409 and resp.json()["detail"]["code"] == "not_active"

    async def test_edit_current_cycle_only(self, test_client, env):
        r = await _active(test_client, env)
        first = r["current_cycle"]["id"]
        url = f"{env.rurl}/{r['id']}/cycles"
        c = (await _call(test_client, env.admin, "put", f"{url}/{first}",
                         {"end_date": "2026-02-10", "assignee_ids": [env.a2.id]})).json()
        assert c["end_date"] == "2026-02-10"
        for body, code, status in (({"end_date": None}, "end_date_required", 409),
                                   ({"end_date": "2025-12-01"}, "end_before_start", 422),
                                   ({"assignee_ids": [env.a1.id]}, "assignee_overlap", 422)):
            resp = await _call(test_client, env.admin, "put", f"{url}/{first}", body)
            assert resp.status_code == status and resp.json()["detail"]["code"] == code
        await _call(test_client, env.admin, "post", url, {})
        resp = await _call(test_client, env.admin, "put", f"{url}/{first}", {"end_date": "2026-02-11"})
        assert resp.status_code == 409 and resp.json()["detail"]["code"] == "historical_cycle"


# ── archive and the folder ────────────────────────────────────────────────────

class TestArchive:
    async def test_self_archive_and_restore(self, test_client, env):
        r = await _one(test_client, env)
        url = f"{env.rurl}/{r['id']}"
        got = (await _call(test_client, env.admin, "post", f"{url}/archive")).json()
        assert got["is_archived"] and got["archive_source"] == "self"
        assert (await _call(test_client, env.admin, "put", url, {"name": "x"})).json()["detail"]["code"] == "report_archived"
        archived = (await test_client.get(f"{env.furl}/reports", headers=_auth(env.admin),
                                          params={"archived": True})).json()
        assert [x["id"] for x in archived] == [r["id"]]
        got = (await _call(test_client, env.admin, "post", f"{url}/restore")).json()
        assert not got["is_archived"] and got["archive_source"] is None

    async def test_folder_archive_cascades_and_restores_only_its_reports(self, test_client, test_db, env):
        own = await _one(test_client, env, env.b1)
        kept = await _one(test_client, env, env.b2)
        await _call(test_client, env.admin, "post", f"{env.rurl}/{own['id']}/archive")   # archived on its own
        folder_url = f"/api/v1/projects/{env.project.id}/report-folders/{env.folder.id}"
        assert (await _call(test_client, env.admin, "post", f"{folder_url}/archive")).status_code == 200
        got = (await _call(test_client, env.viewer, "get", f"{env.rurl}/{kept['id']}")).json()
        assert got["archive_source"] == "folder" and got["read_only"] is True     # viewable, read only
        for method, url, body in (("put", f"{env.rurl}/{kept['id']}", {"name": "x"}),
                                  ("post", f"{env.rurl}/{own['id']}/restore", None),
                                  ("post", f"{env.furl}/reports", {"items": [{"report_type_item_id": env.rt2.id,
                                                                              "building_id": env.b1.id}]})):
            resp = await _call(test_client, env.admin, method, url, body)
            assert resp.status_code == 409 and resp.json()["detail"]["code"] == "folder_archived", url
        assert (await _call(test_client, env.admin, "post", f"{folder_url}/restore")).status_code == 200
        got_kept = (await _call(test_client, env.admin, "get", f"{env.rurl}/{kept['id']}")).json()
        got_own = (await _call(test_client, env.admin, "get", f"{env.rurl}/{own['id']}")).json()
        assert not got_kept["is_archived"] and got_kept["read_only"] is False
        assert got_own["is_archived"] and got_own["archive_source"] == "self"     # stays archived
        assert await _events(test_db, kept["id"]) == ["created", "archived_with_folder", "restored_with_folder"]
