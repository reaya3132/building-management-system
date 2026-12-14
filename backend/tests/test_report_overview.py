"""All-reports view across projects (Reports Module V8, section 9.6): validity buckets,
visibility, filters, sorting, paging, counts and the per-project summary."""
from __future__ import annotations

from datetime import date, timedelta

import pytest
import pytest_asyncio
from sqlalchemy import update

from backend.models.periodic_report import PeriodicReport
from backend.models.project import Project
from backend.models.report_folder import ReportFolder
from backend.services.report_overview_service import report_bucket
from backend.services.report_periods import today_il
from backend.tests.test_periodic_reports import _auth, _created, _setup, _user, env  # noqa: F401

pytestmark = pytest.mark.asyncio

URL = "/api/v1/report-folders/reports"
SUMMARY = "/api/v1/report-folders/projects/summary"


class TestBucket:
    T = date(2026, 6, 15)

    @pytest.mark.parametrize("state, stopped, end, days, bucket", [
        ("archived", False, date(2026, 1, 1), 10, None),
        ("preparation", False, None, 10, "preparation"),
        ("inactive", False, None, None, "no_end_date"),
        ("active", True, None, 10, "no_end_date"),
        ("active", False, None, 10, "no_end_date"),
        ("active", False, date(2026, 6, 14), 10, "expired"),
        ("active", False, date(2026, 6, 15), 10, "due_soon"),
        ("active", False, date(2026, 6, 25), 10, "due_soon"),
        ("active", False, date(2026, 6, 26), 10, "valid"),
        ("active", False, date(2026, 6, 14), None, "expired"),
        ("active", False, date(2026, 6, 15), None, "valid"),
    ])
    async def test_bucket(self, state, stopped, end, days, bucket):
        assert report_bucket(state, stopped, end, days, self.T) == bucket


async def _get(client, user, url=URL, **params):
    r = await client.get(url, headers=_auth(user), params=params)
    assert r.status_code == 200, r.text
    return r.json()


@pytest_asyncio.fixture
async def data(test_client, test_db, env):  # noqa: F811
    """Four reports in env's project: expired, due soon (scheduled), valid, preparation."""
    today = today_il()
    exp, soon = await _created(test_client, env.admin, env.furl, (env.rt1.id, [env.b1.id, env.b2.id]))
    valid, prep = await _created(test_client, env.admin, env.furl, (env.rt2.id, [env.b1.id, env.b2.id]))
    month = {"value": 1, "unit": "month"}
    await _setup(test_client, env, exp, periodicity=month, start=str(today - timedelta(days=45)))
    await _setup(test_client, env, soon, periodicity=month, start=str(today - timedelta(days=20)))
    await _setup(test_client, env, valid, periodicity={"value": 6, "unit": "month"}, start=str(today))
    return {"expired": exp["id"], "due_soon": soon["id"], "valid": valid["id"], "preparation": prep["id"]}


class TestList:
    async def test_buckets_counts_and_default_sort(self, test_client, env, data):
        body = await _get(test_client, env.admin)
        assert body["total"] == 4
        assert body["counts"] == {"expired": 1, "due_soon": 1, "valid": 1, "preparation": 1, "no_end_date": 0}
        ids = [r["id"] for r in body["items"]]
        assert ids == [data["expired"], data["due_soon"], data["valid"], data["preparation"]]  # no end date last
        row = body["items"][0]
        assert row["bucket"] == "expired" and row["days_to_end"] < 0
        assert row["project"]["id"] == env.project.id and row["folder"]["name"] == "מעליות"
        assert row["building"]["name"] == "בניין א" and row["report_type"]["name"] == "בדיקת מעלית"
        assert sorted(t["name"] for t in body["report_types"]) == ["בדיקת מעלית", "תסקיר"]
        assert [b["name"] for b in body["buildings"]] == ["בניין א", "בניין ב"]
        assert row["cycle_count"] == 1 and (row["periodicity_value"], row["periodicity_unit"]) == (1, "month")
        assert body["items"][-1]["cycle_count"] == 0 and body["items"][-1]["periodicity_value"] is None

    async def test_descending_and_name_sort(self, test_client, env, data):
        ids = [r["id"] for r in (await _get(test_client, env.admin, sort="-end_date"))["items"]]
        assert ids == [data["valid"], data["due_soon"], data["expired"], data["preparation"]]
        names = [r["name"] for r in (await _get(test_client, env.admin, sort="name"))["items"]]
        assert names == sorted(names, key=str.casefold)

    async def test_bucket_filter_keeps_counts(self, test_client, env, data):
        body = await _get(test_client, env.admin, bucket="due_soon")
        assert [r["id"] for r in body["items"]] == [data["due_soon"]] and body["total"] == 1
        assert body["counts"]["valid"] == 1   # counts ignore the bucket filter

    async def test_filters(self, test_client, env, data):
        assert (await _get(test_client, env.admin, report_type_item_id=env.rt2.id))["total"] == 2
        assert (await _get(test_client, env.admin, building_id=env.b2.id))["total"] == 2
        assert (await _get(test_client, env.admin, folder_id=env.empty.id))["total"] == 0
        assert (await _get(test_client, env.admin, state="preparation"))["total"] == 1
        assert (await _get(test_client, env.admin, q="תסקיר"))["total"] == 2
        assert (await _get(test_client, env.admin, q="בניין ב"))["total"] == 2
        today = today_il()
        body = await _get(test_client, env.admin, end_from=str(today), end_to=str(today + timedelta(days=60)))
        assert [r["id"] for r in body["items"]] == [data["due_soon"]]

    async def test_paging(self, test_client, env, data):
        body = await _get(test_client, env.admin, page=2, page_size=3)
        assert body["total"] == 4 and [r["id"] for r in body["items"]] == [data["preparation"]]

    async def test_archived_only_on_request(self, test_client, test_db, env, data):
        r = await test_client.post(f"{env.rurl}/{data['preparation']}/archive", headers=_auth(env.admin))
        if r.status_code == 404:   # preparation reports are deleted, not archived: archive another one
            r = await test_client.post(f"{env.rurl}/{data['valid']}/archive", headers=_auth(env.admin))
        assert r.status_code == 200, r.text
        assert (await _get(test_client, env.admin))["total"] == 3
        body = await _get(test_client, env.admin, state="archived")
        assert body["total"] == 1 and body["items"][0]["bucket"] is None

    async def test_invalid_input(self, test_client, env):
        r = await test_client.get(URL, headers=_auth(env.admin), params={"end_from": "2026-02-01", "end_to": "2026-01-01"})
        assert r.status_code == 422 and r.json()["detail"]["code"] == "invalid_date_range"
        for params in ({"bucket": "soon"}, {"page_size": 101}, {"state": "x"}, {"sort": "x"}):
            assert (await test_client.get(URL, headers=_auth(env.admin), params=params)).status_code == 422


class TestVisibility:
    async def test_global_read_and_project_manager_see_all_of_their_projects(self, test_client, env, data):
        assert (await _get(test_client, env.viewer))["total"] == 4
        assert (await _get(test_client, env.pm))["total"] == 4

    async def test_outsider_sees_nothing(self, test_client, env, data):
        body = await _get(test_client, env.outsider)
        assert body["total"] == 0 and body["items"] == []
        assert await _get(test_client, env.outsider, SUMMARY) == []

    async def test_manager_of_another_project_sees_only_it(self, test_client, test_db, env, data):
        other_pm = await _user(test_db, "other-pm@test.com")
        other = Project(name="אחר", is_parent_project=True, is_active=True, manager_id=other_pm.id)
        test_db.add(other)
        await test_db.flush()
        test_db.add(ReportFolder(project_id=other.id, folder_type_item_id=env.ft.id, name="ריקה",
                                 created_by_user_id=env.admin.id))
        await test_db.commit()
        assert (await _get(test_client, other_pm))["total"] == 0
        assert (await _get(test_client, other_pm, project_id=env.project.id))["total"] == 0
        summary = await _get(test_client, other_pm, SUMMARY)
        assert [(p["name"], p["folder_count"], p["report_count"]) for p in summary] == [("אחר", 1, 0)]

    async def test_not_parent_projects_are_excluded(self, test_client, test_db, env, data):
        await test_db.execute(update(Project).where(Project.id == env.project.id).values(is_parent_project=False))
        await test_db.commit()
        assert (await _get(test_client, env.admin))["total"] == 0
        assert await _get(test_client, env.admin, SUMMARY) == []


class TestSummary:
    async def test_counts_per_project(self, test_client, env, data):
        [p] = await _get(test_client, env.viewer, SUMMARY)
        assert p["id"] == env.project.id and p["folder_count"] == 2 and p["report_count"] == 4
        assert p["counts"] == {"expired": 1, "due_soon": 1, "valid": 1, "preparation": 1, "no_end_date": 0}

    async def test_archived_projects_on_request(self, test_client, test_db, env, data):
        await test_db.execute(update(Project).where(Project.id == env.project.id).values(is_active=False))
        await test_db.commit()
        assert await _get(test_client, env.admin, SUMMARY) == []
        assert len(await _get(test_client, env.admin, SUMMARY, include_archived="true")) == 1

    async def test_archived_reports_not_counted(self, test_client, test_db, env, data):
        await test_db.execute(update(PeriodicReport).where(PeriodicReport.id == data["valid"])
                              .values(archived_at=PeriodicReport.created_at, archived_by_user_id=env.admin.id,
                                      archive_source="self"))
        await test_db.commit()
        [p] = await _get(test_client, env.admin, SUMMARY)
        assert p["report_count"] == 3 and p["counts"]["valid"] == 0
