"""Documents of report cycles (Reports Module V8, sections 2.4 and 9.7), through the shared
EntityDocumentService: upload, list, delete, all-or-nothing storage, access, archived and
past cycles, the missing-document indicator, and placing documents by context_key."""
from __future__ import annotations

import json

import pytest
import pytest_asyncio
from fastapi import HTTPException, UploadFile
from sqlalchemy import select

from backend.models.audit_log import AuditLog
from backend.models.document import Document
from backend.services import document_storage
from backend.services.document_storage import StoredFile
from backend.services.entity_document_service import DocumentOwner, EntityDocumentService, document_counts
from backend.tests.test_periodic_reports import _auth, _call, _count, _events, _one, _setup, env  # noqa: F401

pytestmark = pytest.mark.asyncio

PERIOD = {"value": 1, "unit": "month"}


class FakeStorage:
    def __init__(self):
        self.files: dict[str, bytes] = {}
        self.fail_remove = False

    async def store(self, file: UploadFile, prefix: str) -> StoredFile:
        if file.filename.endswith(".exe"):
            raise HTTPException(status_code=400, detail="סוג קובץ לא נתמך")
        path = f"{prefix}/{len(self.files)}-{file.filename}"
        self.files[path] = await file.read()
        return StoredFile(path, file.filename)

    async def remove(self, path: str) -> None:
        if self.fail_remove:
            raise RuntimeError("storage down")
        self.files.pop(path, None)


@pytest.fixture(autouse=True)
def storage(monkeypatch):
    fake = FakeStorage()
    monkeypatch.setattr(document_storage, "_store_file", fake.store)
    monkeypatch.setattr(document_storage, "_remove_file", fake.remove)
    return fake


@pytest_asyncio.fixture
async def active(test_client, env):  # noqa: F811
    """An active periodic report with its first cycle."""
    return await _setup(test_client, env, await _one(test_client, env), periodicity=PERIOD, start="2026-01-01")


def _url(env, report, cycle_id=None) -> str:  # noqa: F811
    return f"{env.rurl}/{report['id']}/cycles/{cycle_id or report['current_cycle']['id']}/documents"


async def _upload(client, user, url, *names):
    return await client.post(url, headers=_auth(user),
                             files=[("files", (n, b"data", "application/pdf")) for n in names])


async def _report(client, env, report) -> dict:  # noqa: F811
    return (await _call(client, env.admin, "get", f"{env.rurl}/{report['id']}")).json()


class TestDocuments:
    async def test_upload_list_and_delete(self, test_client, test_db, env, active, storage):  # noqa: F811
        url = _url(env, active)
        r = await _upload(test_client, env.pm, url, "אישור.pdf", "צילום.png")
        assert r.status_code == 201, r.text
        assert {d["file_name"] for d in r.json()} == {"אישור.pdf", "צילום.png"}
        docs = (await _call(test_client, env.viewer, "get", url)).json()
        assert len(docs) == 2 and all(d["uploaded_by"]["id"] == env.pm.id for d in docs)
        assert all(d["preview_url"] and d["download_url"] and d["uploaded_at"].endswith("Z") for d in docs)
        assert all(p.startswith(f"reports/{active['id']}/cycles/") for p in storage.files)

        r = await _call(test_client, env.admin, "delete", f"{url}/{docs[0]['id']}")
        assert r.status_code == 204 and len(storage.files) == 1
        left = (await _call(test_client, env.admin, "get", url)).json()
        assert [d["id"] for d in left] == [docs[1]["id"]]
        assert (await _events(test_db, active["id"]))[-3:] == ["document_uploaded", "document_uploaded", "document_deleted"]
        details = (await test_db.execute(select(AuditLog.details).where(AuditLog.action == "document_deleted"))).scalar_one()
        assert json.loads(details)["file_name"] == docs[0]["file_name"] and json.loads(details)["cycle_no"] == 1

    async def test_one_refused_file_refuses_all(self, test_client, test_db, env, active, storage):  # noqa: F811
        r = await _upload(test_client, env.admin, _url(env, active), "ok.pdf", "virus.exe")
        assert r.status_code == 400
        assert storage.files == {} and await _count(test_db, Document) == 0

    async def test_limits(self, test_client, test_db, env, active, storage):  # noqa: F811
        r = await _upload(test_client, env.admin, _url(env, active), *[f"{i}.pdf" for i in range(11)])
        assert r.status_code == 422 and r.json()["detail"]["code"] == "too_many_files" and storage.files == {}
        r = await _upload(test_client, env.admin, _url(env, active), "א" * 300 + ".pdf")
        assert r.status_code == 201
        name = r.json()[0]["file_name"]
        assert len(name) == 255 and name.endswith(".pdf")

    async def test_access(self, test_client, env, active):  # noqa: F811
        url = _url(env, active)
        [doc] = (await _upload(test_client, env.admin, url, "a.pdf")).json()
        assert (await _upload(test_client, env.viewer, url, "b.pdf")).status_code == 403
        assert (await _call(test_client, env.viewer, "delete", f"{url}/{doc['id']}")).status_code == 403
        assert (await _call(test_client, env.outsider, "get", url)).status_code == 403

    async def test_only_through_its_own_cycle(self, test_client, env, active):  # noqa: F811
        other = await _setup(test_client, env, await _one(test_client, env), periodicity=PERIOD, start="2026-01-01")
        [doc] = (await _upload(test_client, env.admin, _url(env, active), "a.pdf")).json()
        assert (await _call(test_client, env.admin, "delete", f"{_url(env, other)}/{doc['id']}")).status_code == 404
        crossed = _url(env, active, other["current_cycle"]["id"])         # a cycle of another report
        assert (await _call(test_client, env.admin, "get", crossed)).status_code == 404
        assert (await _upload(test_client, env.admin, crossed, "b.pdf")).status_code == 404

    async def test_past_cycle_keeps_its_documents_and_can_change(self, test_client, env, active):  # noqa: F811
        first = _url(env, active)
        [old] = (await _upload(test_client, env.admin, first, "ראשון.pdf")).json()
        r = await _call(test_client, env.admin, "post", f"{env.rurl}/{active['id']}/cycles", {"start_option": "previous_end"})
        assert r.status_code == 201 and r.json()["document_count"] == 0
        report = await _report(test_client, env, active)
        assert report["missing_document"] is True                          # the new cycle starts empty
        assert (await _upload(test_client, env.admin, first, "השלמה.pdf")).status_code == 201
        assert (await _call(test_client, env.admin, "delete", f"{first}/{old['id']}")).status_code == 204
        cycles = (await _call(test_client, env.admin, "get", f"{env.rurl}/{active['id']}/cycles")).json()
        assert [(c["cycle_no"], c["document_count"]) for c in cycles] == [(2, 0), (1, 1)]

    async def test_archived_report_is_view_only(self, test_client, env, active, storage):  # noqa: F811
        url = _url(env, active)
        [doc] = (await _upload(test_client, env.admin, url, "a.pdf")).json()
        await _call(test_client, env.admin, "post", f"{env.rurl}/{active['id']}/archive")
        r = await _upload(test_client, env.admin, url, "b.pdf")
        assert r.status_code == 409 and r.json()["detail"]["code"] == "report_archived" and len(storage.files) == 1
        assert (await _call(test_client, env.admin, "delete", f"{url}/{doc['id']}")).status_code == 409
        assert len((await _call(test_client, env.admin, "get", url)).json()) == 1

    async def test_failed_file_removal_is_recorded(self, test_client, test_db, env, active, storage):  # noqa: F811
        url = _url(env, active)
        [doc] = (await _upload(test_client, env.admin, url, "a.pdf")).json()
        storage.fail_remove = True
        assert (await _call(test_client, env.admin, "delete", f"{url}/{doc['id']}")).status_code == 204
        assert await _count(test_db, Document) == 0
        assert (await _events(test_db, active["id"]))[-1] == "document_storage_delete_failed"


class TestMissingIndicator:
    async def test_only_an_active_periodic_report(self, test_client, env, active):  # noqa: F811
        preparation = await _one(test_client, env)
        inactive = await _setup(test_client, env, await _one(test_client, env))
        assert (active["missing_document"], preparation["missing_document"], inactive["missing_document"]) == (True, False, False)
        rows = (await _call(test_client, env.admin, "get", "/api/v1/report-folders/reports")).json()["items"]
        assert {r["id"]: r["missing_document"] for r in rows} == {active["id"]: True, preparation["id"]: False,
                                                                  inactive["id"]: False}
        await _upload(test_client, env.admin, _url(env, active), "a.pdf", "b.pdf")
        report = await _report(test_client, env, active)
        assert report["missing_document"] is False and report["current_cycle"]["document_count"] == 2
        rows = (await _call(test_client, env.admin, "get", "/api/v1/report-folders/reports")).json()["items"]
        assert next(r["missing_document"] for r in rows if r["id"] == active["id"]) is False

    async def test_past_cycles_are_marked_too(self, test_client, env, active):  # noqa: F811
        async def state():
            report = await _report(test_client, env, active)
            rows = (await _call(test_client, env.admin, "get", "/api/v1/report-folders/reports")).json()["items"]
            row = next(r for r in rows if r["id"] == active["id"])
            assert (row["missing_document"], row["past_cycles_missing_documents"]) == (
                report["missing_document"], report["past_cycles_missing_documents"])
            cycles = (await _call(test_client, env.viewer, "get", f"{env.rurl}/{active['id']}/cycles")).json()
            return report["missing_document"], report["past_cycles_missing_documents"], [c["missing_document"] for c in cycles]

        assert await state() == (True, 0, [True])                          # one cycle: no past ones
        for _ in range(2):
            await _call(test_client, env.admin, "post", f"{env.rurl}/{active['id']}/cycles", {"start_option": "previous_end"})
        assert await state() == (True, 2, [True, True, True])
        await _upload(test_client, env.admin, _url(env, active), "a.pdf")   # the first cycle
        assert await state() == (True, 1, [True, True, False])              # newest first
        report = await _report(test_client, env, active)
        await _upload(test_client, env.admin, _url(env, report), "b.pdf")   # the current cycle
        assert await state() == (False, 1, [False, True, False])
        await _call(test_client, env.admin, "post", f"{env.rurl}/{active['id']}/archive")
        report = await _report(test_client, env, active)
        assert (report["missing_document"], report["past_cycles_missing_documents"]) == (False, 0)

    async def test_not_shown_in_the_archive(self, test_client, env, active):  # noqa: F811
        r = await _call(test_client, env.admin, "post", f"{env.rurl}/{active['id']}/archive")
        assert r.json()["missing_document"] is False


class TestSharedService:
    """The parts other modules and the future processes rely on."""
    OWNER = DocumentOwner(entity_type="anything", entity_id=5, storage_prefix="any/5",
                          audit_entity="anything", audit_entity_id=5)

    @staticmethod
    def _file(name="a.pdf"):
        import io
        return UploadFile(io.BytesIO(b"x"), filename=name)

    async def test_context_key_places_documents_in_a_step(self, test_db, admin_user):
        docs = EntityDocumentService(test_db, admin_user)
        await docs.upload(self.OWNER, [self._file("general.pdf")])
        await docs.upload(self.OWNER, [self._file("step.pdf")], context_key="renewal.inspection")

        async def names(**kw):
            return sorted(v.document.file_name for v in await docs.views(self.OWNER, **kw))

        assert await names() == ["general.pdf", "step.pdf"]
        assert await names(context_key=None) == ["general.pdf"]
        assert await names(context_key="renewal.inspection") == ["step.pdf"]
        assert await document_counts(test_db, "anything", [5, 6]) == {5: 2}
        assert await document_counts(test_db, "anything", [5], context_key="renewal.inspection") == {5: 1}

    async def test_refusal_before_saving_removes_the_stored_files(self, test_db, admin_user, storage):
        async def changed_meanwhile():
            assert len(storage.files) == 1          # runs after the file was stored
            raise HTTPException(status_code=409, detail="archived meanwhile")

        with pytest.raises(HTTPException):
            await EntityDocumentService(test_db, admin_user).upload(self.OWNER, [self._file()],
                                                                    before_save=changed_meanwhile)
        assert storage.files == {} and await _count(test_db, Document) == 0
