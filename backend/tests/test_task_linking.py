"""Linked tasks (משימות מקושרות): API behaviour, permissions, visibility, deletion,
Outlook-after-commit and list-query cost.

Runs on SQLite (default) and — through test_task_linking_pg.py — on the migrated
PostgreSQL schema. Real concurrency is in backend/tests/postgres/test_task_linking_concurrency_pg.py.
"""
from __future__ import annotations

import pytest
import pytest_asyncio
from sqlalchemy import event, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.core.security import create_access_token, hash_password
from backend.models.task import Task, TaskKind, TaskParticipant, task_assignees
from backend.models.user import User, UserRole

pytestmark = pytest.mark.asyncio

API = "/api/v1/tasks"


def _auth(user: User) -> dict:
    return {"Authorization": f"Bearer {create_access_token(user.id)}"}


async def _user(db: AsyncSession, email: str, name: str, role: str = UserRole.MEMBER.value) -> User:
    user = User(email=email, full_name=name, password_hash=hash_password("Passw0rd!"), role=role,
                is_active=True, email_verified=True)
    db.add(user)
    await db.commit()
    return user


@pytest_asyncio.fixture
async def people(test_db: AsyncSession) -> dict[str, User]:
    return {
        "admin": await _user(test_db, "admin@link.io", "מנהלת", UserRole.ADMIN.value),
        "alice": await _user(test_db, "alice@link.io", "אליס"),
        "bob": await _user(test_db, "bob@link.io", "בוב"),
        "carol": await _user(test_db, "carol@link.io", "קרול"),
    }


async def _task(db: AsyncSession, assignee: User, *, title: str = "משימה", creator: User | None = None,
                parent_id: int | None = None, archived: bool = False, kind: str = TaskKind.GENERAL,
                participant: User | None = None, outlook_id: str | None = None) -> int:
    task = Task(title=title, assigned_to_user_id=assignee.id,
                created_by_user_id=(creator or assignee).id, parent_task_id=parent_id,
                is_archived=archived, task_kind=kind, outlook_event_id=outlook_id)
    db.add(task)
    await db.flush()
    await db.execute(task_assignees.insert().values(task_id=task.id, user_id=assignee.id))
    if participant is not None:
        db.add(TaskParticipant(task_id=task.id, user_id=participant.id, response_status="accepted"))
    await db.commit()
    task_id = task.id
    db.expunge_all()
    return task_id


async def _parent_of(db: AsyncSession, task_id: int) -> int | None:
    db.expunge_all()
    return (await db.execute(select(Task.parent_task_id).where(Task.id == task_id))).scalar_one()


async def _exists(db: AsyncSession, task_id: int) -> bool:
    db.expunge_all()
    return (await db.execute(select(Task.id).where(Task.id == task_id))).scalar_one_or_none() is not None


def _new_task_body(assignee: User, **extra) -> dict:
    return {"title": "משימה מקושרת", "assigned_to_user_id": assignee.id, **extra}


# ── create a linked task ──────────────────────────────────────────────────────

async def test_create_linked_task_and_see_it_in_parent_details(test_client, test_db, people):
    p = people
    parent = await _task(test_db, p["alice"], title="ראשית")
    r = await test_client.post(f"{API}/", headers=_auth(p["alice"]),
                               json=_new_task_body(p["alice"], parent_task_id=parent,
                                                   assigned_to_user_ids=[p["alice"].id, p["bob"].id]))
    assert r.status_code == 200, r.text
    child = r.json()
    assert child["is_linked"] is True
    assert child["parent_task_id"] == parent
    assert child["parent_task"]["title"] == "ראשית"
    assert await _parent_of(test_db, child["id"]) == parent

    details = (await test_client.get(f"{API}/{parent}", headers=_auth(p["alice"]))).json()
    assert [t["id"] for t in details["linked_tasks"]] == [child["id"]]
    assert details["linked_tasks_count"] == 1
    assert details["is_linked"] is False


async def test_create_linked_task_rejections(test_client, test_db, people):
    p = people
    alice = _auth(p["alice"])
    parent = await _task(test_db, p["alice"])
    linked = await _task(test_db, p["alice"], parent_id=parent)
    archived = await _task(test_db, p["alice"], archived=True)
    hidden = await _task(test_db, p["bob"])
    invited = await _task(test_db, p["bob"], participant=p["alice"])  # visible, not managed
    collection = await _task(test_db, p["alice"], kind=TaskKind.COLLECTION)

    async def create(parent_id):
        return await test_client.post(f"{API}/", headers=alice, json=_new_task_body(p["alice"], parent_task_id=parent_id))

    assert (await create(linked)).status_code == 409        # a linked task is never a parent
    assert (await create(archived)).status_code == 409      # archived main task
    assert (await create(hidden)).status_code == 404        # existence not revealed
    assert (await create(invited)).status_code == 403       # sees it, may not manage it
    assert (await create(collection)).status_code == 404    # task_kind separation
    assert (await create(999999)).status_code == 404
    db_titles = (await test_db.execute(select(Task.title).where(Task.title == "משימה מקושרת"))).all()
    assert db_titles == []                                   # nothing was created


# ── link an existing task ─────────────────────────────────────────────────────

async def test_link_existing_task(test_client, test_db, people):
    p = people
    parent = await _task(test_db, p["alice"])
    other = await _task(test_db, p["alice"], participant=p["carol"])
    r = await test_client.put(f"{API}/{other}/parent", headers=_auth(p["alice"]), json={"parent_task_id": parent})
    assert r.status_code == 200, r.text
    assert r.json()["parent_task_id"] == parent
    assert await _parent_of(test_db, other) == parent
    # Linking keeps the people of the linked task as they were.
    assert r.json()["assigned_to_user_ids"] == [p["alice"].id]
    assert [x["user_id"] for x in r.json()["participants"]] == [p["carol"].id]


async def test_link_requires_managing_both_tasks(test_client, test_db, people):
    p = people
    mine = await _task(test_db, p["alice"])
    visible_parent = await _task(test_db, p["bob"], participant=p["alice"])
    hidden_parent = await _task(test_db, p["bob"])
    alice = _auth(p["alice"])
    r = await test_client.put(f"{API}/{mine}/parent", headers=alice, json={"parent_task_id": visible_parent})
    assert r.status_code == 403
    r = await test_client.put(f"{API}/{mine}/parent", headers=alice, json={"parent_task_id": hidden_parent})
    assert r.status_code == 404
    # managing only the parent is not enough either
    r = await test_client.put(f"{API}/{visible_parent}/parent", headers=alice, json={"parent_task_id": mine})
    assert r.status_code == 403
    assert await _parent_of(test_db, mine) is None


async def test_link_rejections(test_client, test_db, people):
    p = people
    alice = _auth(p["alice"])
    parent = await _task(test_db, p["alice"])
    other_parent = await _task(test_db, p["alice"])
    already = await _task(test_db, p["alice"], parent_id=other_parent)
    archived_child = await _task(test_db, p["alice"], archived=True)
    archived_parent = await _task(test_db, p["alice"], archived=True)
    free = await _task(test_db, p["alice"])

    async def link(child, parent_id):
        return (await test_client.put(f"{API}/{child}/parent", headers=alice,
                                      json={"parent_task_id": parent_id})).status_code

    assert await link(free, free) == 400                     # itself
    assert await link(already, parent) == 409               # already linked elsewhere
    assert await link(archived_child, parent) == 409        # archived task to link
    assert await link(free, archived_parent) == 409         # archived main task
    assert await link(free, already) == 409                 # main task is itself linked
    assert await link(other_parent, parent) == 409          # task that has linked tasks
    assert await _parent_of(test_db, free) is None


# ── unlink ────────────────────────────────────────────────────────────────────

async def test_unlink_is_admin_only_and_keeps_both_tasks(test_client, test_db, people):
    p = people
    parent = await _task(test_db, p["bob"])
    child = await _task(test_db, p["alice"], parent_id=parent)
    # Managing BOTH tasks is not enough: Alice is the assignee of each → refused.
    own_parent = await _task(test_db, p["alice"])
    own_child = await _task(test_db, p["alice"], parent_id=own_parent)
    r = await test_client.delete(f"{API}/{own_child}/parent", headers=_auth(p["alice"]))
    assert r.status_code == 403
    assert await _parent_of(test_db, own_child) == own_parent
    # Alice manages the linked task only → refused.
    r = await test_client.delete(f"{API}/{child}/parent", headers=_auth(p["alice"]))
    assert r.status_code == 403
    assert await _parent_of(test_db, child) == parent
    # Bob manages the main task only (he does not even see the linked task) → refused.
    r = await test_client.delete(f"{API}/{child}/parent", headers=_auth(p["bob"]))
    assert r.status_code == 404
    # An Admin may.
    r = await test_client.delete(f"{API}/{child}/parent", headers=_auth(p["admin"]))
    assert r.status_code == 200, r.text
    assert r.json()["is_linked"] is False
    assert await _parent_of(test_db, child) is None
    assert await _exists(test_db, parent) and await _exists(test_db, child)


async def test_unlink_a_task_that_is_not_linked(test_client, test_db, people):
    p = people
    task = await _task(test_db, p["alice"])
    r = await test_client.delete(f"{API}/{task}/parent", headers=_auth(p["admin"]))
    assert r.status_code == 409


async def test_generic_update_cannot_change_the_link(test_client, test_db, people):
    p = people
    parent = await _task(test_db, p["alice"])
    task = await _task(test_db, p["alice"])
    r = await test_client.put(f"{API}/{task}", headers=_auth(p["alice"]),
                              json={"title": "חדש", "parent_task_id": parent})
    assert r.status_code == 200, r.text
    assert await _parent_of(test_db, task) is None


async def test_single_task_responses_keep_the_link_details(test_client, test_db, people):
    """A status change must not make the links vanish from the open task / its card."""
    p = people
    parent = await _task(test_db, p["alice"])
    child = await _task(test_db, p["alice"], parent_id=parent)
    auth = _auth(p["alice"])
    for url, kw in ((f"{API}/{parent}", {"method": "PUT", "json": {"status": "in_progress"}}),
                    (f"{API}/{parent}/acknowledge", {"method": "POST"}),
                    (f"{API}/{parent}/archive", {"method": "POST"})):
        r = await test_client.request(url=url, headers=auth, **kw)
        assert r.status_code == 200, r.text
        assert [t["id"] for t in r.json()["linked_tasks"]] == [child]
        assert r.json()["linked_tasks_count"] == 1
    r = await test_client.put(f"{API}/{child}", headers=auth, json={"status": "in_progress"})
    assert r.json()["parent_task"]["id"] == parent


async def test_ui_flags_follow_the_existing_rules(test_client, test_db, people):
    p = people
    parent = await _task(test_db, p["alice"], participant=p["carol"])
    mine = await _task(test_db, p["alice"], parent_id=parent)
    bobs = await _task(test_db, p["bob"], parent_id=parent, participant=p["alice"])
    view = (await test_client.get(f"{API}/{parent}", headers=_auth(p["alice"]))).json()
    assert view["can_add_linked"] is True
    assert {t["id"]: t["can_unlink"] for t in view["linked_tasks"]} == {mine: False, bobs: False}
    admin_view = (await test_client.get(f"{API}/{parent}", headers=_auth(p["admin"]))).json()
    assert {t["id"]: t["can_unlink"] for t in admin_view["linked_tasks"]} == {mine: True, bobs: True}
    admin_child = (await test_client.get(f"{API}/{mine}", headers=_auth(p["admin"]))).json()
    assert admin_child["can_unlink"] is True
    # Carol only participates; a linked task and an archived one take no linked tasks.
    assert (await test_client.get(f"{API}/{parent}", headers=_auth(p["carol"]))).json()["can_add_linked"] is False
    child = (await test_client.get(f"{API}/{mine}", headers=_auth(p["alice"]))).json()
    assert child["can_add_linked"] is False and child["can_unlink"] is False
    archived = await _task(test_db, p["alice"], archived=True)
    assert (await test_client.get(f"{API}/{archived}", headers=_auth(p["alice"]))).json()["can_add_linked"] is False


# ── visibility ────────────────────────────────────────────────────────────────

async def test_hidden_tasks_reveal_nothing(test_client, test_db, people):
    p = people
    parent = await _task(test_db, p["alice"], title="סודית")
    mine = await _task(test_db, p["alice"], parent_id=parent)
    bobs = await _task(test_db, p["bob"], parent_id=parent)

    # Bob sees his linked task but not the main task: only a general indication.
    bob_view = (await test_client.get(f"{API}/{bobs}", headers=_auth(p["bob"]))).json()
    assert bob_view["is_linked"] is True
    assert bob_view["parent_task_id"] is None and bob_view["parent_task"] is None
    assert bob_view["can_unlink"] is False
    assert "סודית" not in str(bob_view)

    # Alice sees the main task but only her own linked task — no count of the hidden one.
    alice_view = (await test_client.get(f"{API}/{parent}", headers=_auth(p["alice"]))).json()
    assert [t["id"] for t in alice_view["linked_tasks"]] == [mine]
    assert alice_view["linked_tasks_count"] == 1

    # Lists: badge data from the existing fetch, filtered the same way.
    cards = {t["id"]: t for t in (await test_client.get(f"{API}/", headers=_auth(p["alice"]))).json()}
    assert cards[parent]["linked_tasks_count"] == 1
    assert cards[mine]["is_linked"] is True and cards[mine]["parent_task_id"] is None
    admin_cards = {t["id"]: t for t in (await test_client.get(f"{API}/", headers=_auth(p["admin"]))).json()}
    assert admin_cards[parent]["linked_tasks_count"] == 2


async def test_list_linked_count_costs_one_query_per_request(test_client, test_db, people, test_engine):
    """The badge data adds one grouped query per list request, whatever the list size."""
    p = people

    async def statements_for_list() -> int:
        seen: list[str] = []

        def record(conn, cursor, statement, *args):
            seen.append(statement)

        event.listen(test_engine.sync_engine, "before_cursor_execute", record)
        try:
            r = await test_client.get(f"{API}/", headers=_auth(p["alice"]))
            assert r.status_code == 200
        finally:
            event.remove(test_engine.sync_engine, "before_cursor_execute", record)
        return sum("GROUP BY tasks.parent_task_id" in s for s in seen), len(seen)

    parent = await _task(test_db, p["alice"])
    await _task(test_db, p["alice"], parent_id=parent)
    one_linked, total_small = await statements_for_list()
    for _ in range(5):
        extra = await _task(test_db, p["alice"])
        await _task(test_db, p["alice"], parent_id=extra)
    many_linked, total_big = await statements_for_list()
    assert one_linked == many_linked == 1
    assert total_small == total_big                          # no per-task queries


# ── link candidates ───────────────────────────────────────────────────────────

async def test_link_candidates(test_client, test_db, people):
    p = people
    parent = await _task(test_db, p["alice"], title="ראשית")
    ok = await _task(test_db, p["alice"], title="מתאימה")
    # Created by Alice: offered only when she may also SEE it (here: as a participant).
    await _task(test_db, p["bob"], title="נוצרה לבוב", creator=p["alice"])
    created_and_invited = await _task(test_db, p["bob"], title="נוצרה ומוזמנת", creator=p["alice"],
                                      participant=p["alice"])
    await _task(test_db, p["alice"], title="בארכיון", archived=True)
    linked_elsewhere_parent = await _task(test_db, p["alice"], title="יש לה מקושרות")
    await _task(test_db, p["alice"], title="כבר מקושרת", parent_id=linked_elsewhere_parent)
    await _task(test_db, p["bob"], title="של בוב")
    await _task(test_db, p["alice"], title="גבייה", kind=TaskKind.COLLECTION)

    r = await test_client.get(f"{API}/{parent}/link-candidates", headers=_auth(p["alice"]))
    assert r.status_code == 200, r.text
    assert {t["id"] for t in r.json()} == {ok, created_and_invited}
    r = await test_client.get(f"{API}/{parent}/link-candidates?q=מתא", headers=_auth(p["alice"]))
    assert [t["id"] for t in r.json()] == [ok]


# ── deletion ──────────────────────────────────────────────────────────────────

async def test_delete_main_task_requires_a_choice(test_client, test_db, people):
    p = people
    parent = await _task(test_db, p["alice"])
    await _task(test_db, p["alice"], parent_id=parent)
    r = await test_client.delete(f"{API}/{parent}", headers=_auth(p["alice"]))
    assert r.status_code == 409
    assert r.json()["detail"]["code"] == "linked_tasks_choice_required"
    assert r.json()["detail"]["linked_tasks_count"] == 1
    assert await _exists(test_db, parent)


async def test_delete_main_task_detach(test_client, test_db, people):
    p = people
    parent = await _task(test_db, p["alice"])
    c1 = await _task(test_db, p["alice"], parent_id=parent)
    c2 = await _task(test_db, p["bob"], parent_id=parent)
    r = await test_client.delete(f"{API}/{parent}?linked=detach", headers=_auth(p["alice"]))
    assert r.status_code == 204, r.text
    assert not await _exists(test_db, parent)
    for child in (c1, c2):
        assert await _exists(test_db, child)
        assert await _parent_of(test_db, child) is None


async def test_delete_main_task_and_all_linked(test_client, test_db, people):
    p = people
    parent = await _task(test_db, p["alice"])
    c1 = await _task(test_db, p["alice"], parent_id=parent)
    c2 = await _task(test_db, p["alice"], parent_id=parent)
    r = await test_client.delete(f"{API}/{parent}?linked=delete", headers=_auth(p["alice"]))
    assert r.status_code == 204, r.text
    for task_id in (parent, c1, c2):
        assert not await _exists(test_db, task_id)


async def test_delete_all_without_permission_on_one_deletes_nothing(test_client, test_db, people):
    p = people
    parent = await _task(test_db, p["alice"])
    mine = await _task(test_db, p["alice"], parent_id=parent)
    # Alice sees Bob's linked task (participant) but may not delete it.
    bobs = await _task(test_db, p["bob"], parent_id=parent, participant=p["alice"])
    r = await test_client.delete(f"{API}/{parent}?linked=delete", headers=_auth(p["alice"]))
    assert r.status_code == 403
    assert "בוב" not in r.text and str(bobs) not in r.text
    for task_id in (parent, mine, bobs):
        assert await _exists(test_db, task_id)
    assert await _parent_of(test_db, mine) == parent


async def test_delete_with_only_hidden_linked_tasks_detaches_them(test_client, test_db, people):
    """A 409 would reveal the hidden linked task; without a choice it is detached."""
    p = people
    parent = await _task(test_db, p["alice"])
    hidden = await _task(test_db, p["bob"], parent_id=parent)
    r = await test_client.delete(f"{API}/{parent}", headers=_auth(p["alice"]))
    assert r.status_code == 204, r.text
    assert not await _exists(test_db, parent)
    assert await _exists(test_db, hidden) and await _parent_of(test_db, hidden) is None
    # "delete all" can never remove what the user may not delete
    parent2 = await _task(test_db, p["alice"])
    hidden2 = await _task(test_db, p["bob"], parent_id=parent2)
    r = await test_client.delete(f"{API}/{parent2}?linked=delete", headers=_auth(p["alice"]))
    assert r.status_code == 403
    assert await _exists(test_db, parent2) and await _exists(test_db, hidden2)


async def test_delete_linked_task_leaves_parent_and_siblings(test_client, test_db, people):
    p = people
    parent = await _task(test_db, p["alice"])
    c1 = await _task(test_db, p["alice"], parent_id=parent)
    c2 = await _task(test_db, p["alice"], parent_id=parent)
    r = await test_client.delete(f"{API}/{c1}", headers=_auth(p["alice"]))
    assert r.status_code == 204, r.text
    assert not await _exists(test_db, c1)
    assert await _exists(test_db, parent) and await _parent_of(test_db, c2) == parent


async def test_archive_and_restore_keep_links(test_client, test_db, people):
    p = people
    parent = await _task(test_db, p["alice"])
    child = await _task(test_db, p["alice"], parent_id=parent)
    assert (await test_client.post(f"{API}/{parent}/archive", headers=_auth(p["alice"]))).status_code == 200
    assert await _parent_of(test_db, child) == parent
    assert (await test_client.post(f"{API}/{parent}/restore", headers=_auth(p["admin"]))).status_code == 200
    assert await _parent_of(test_db, child) == parent


# ── Outlook only after a successful commit ────────────────────────────────────

async def test_outlook_deletes_run_after_commit(test_client, test_db, people, monkeypatch):
    from backend.api.v1.endpoints import tasks as tasks_endpoint
    p = people
    parent = await _task(test_db, p["alice"], outlook_id="ev-parent")
    await _task(test_db, p["alice"], parent_id=parent, outlook_id="ev-child")
    calls: list[tuple[str, bool]] = []

    async def fake_delete(db, user_id, outlook_event_id):
        calls.append((outlook_event_id, db.in_transaction()))
        return True

    monkeypatch.setattr(tasks_endpoint, "delete_outlook_event", fake_delete)
    r = await test_client.delete(f"{API}/{parent}?linked=delete", headers=_auth(p["alice"]))
    assert r.status_code == 204, r.text
    assert sorted(c[0] for c in calls) == ["ev-child", "ev-parent"]
    assert not any(in_tx for _, in_tx in calls)              # the DB work was already committed


async def test_failed_db_delete_never_touches_outlook(test_client, test_db, people, monkeypatch):
    from backend.api.v1.endpoints import tasks as tasks_endpoint
    from backend.repositories.task_repository import TaskRepository
    p = people
    parent = await _task(test_db, p["alice"], outlook_id="ev-parent")
    child = await _task(test_db, p["alice"], parent_id=parent, outlook_id="ev-child")
    calls: list[str] = []

    async def fake_delete(db, user_id, outlook_event_id):
        calls.append(outlook_event_id)
        return True

    original = TaskRepository.delete

    async def failing_delete(self, task):
        if task.id == parent:
            raise RuntimeError("db failure")
        await original(self, task)

    monkeypatch.setattr(tasks_endpoint, "delete_outlook_event", fake_delete)
    monkeypatch.setattr(TaskRepository, "delete", failing_delete)
    r = await test_client.delete(f"{API}/{parent}?linked=delete", headers=_auth(p["alice"]))
    assert r.status_code == 500
    await test_db.rollback()                                 # what get_db does on an exception
    assert calls == []
    assert await _exists(test_db, parent) and await _exists(test_db, child)


async def test_outlook_failure_after_commit_keeps_the_delete(test_client, test_db, people, monkeypatch):
    from backend.api.v1.endpoints import tasks as tasks_endpoint
    p = people
    parent = await _task(test_db, p["alice"], outlook_id="ev-parent")
    child = await _task(test_db, p["alice"], parent_id=parent, outlook_id="ev-child")
    calls: list[str] = []

    async def flaky_delete(db, user_id, outlook_event_id):
        calls.append(outlook_event_id)
        raise RuntimeError("graph down")

    monkeypatch.setattr(tasks_endpoint, "delete_outlook_event", flaky_delete)
    r = await test_client.delete(f"{API}/{parent}?linked=delete", headers=_auth(p["alice"]))
    assert r.status_code == 204, r.text
    assert len(calls) == 2                                   # one failure does not stop the rest
    assert not await _exists(test_db, parent) and not await _exists(test_db, child)


async def test_outlook_create_runs_after_commit(test_client, test_db, people, monkeypatch):
    from backend.api.v1.endpoints import tasks as tasks_endpoint
    p = people
    parent = await _task(test_db, p["alice"])
    seen: list[bool] = []

    async def fake_create(db, task):
        seen.append(db.in_transaction())
        return "ev-new"

    monkeypatch.setattr(tasks_endpoint, "create_outlook_event", fake_create)
    r = await test_client.post(f"{API}/", headers=_auth(p["alice"]),
                               json=_new_task_body(p["alice"], parent_task_id=parent))
    assert r.status_code == 200, r.text
    assert seen == [False]
    test_db.expunge_all()
    stored = (await test_db.execute(select(Task.outlook_event_id).where(Task.id == r.json()["id"]))).scalar_one()
    assert stored == "ev-new"
