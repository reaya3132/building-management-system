"""Task repository for Task Management Calendar."""
from __future__ import annotations
from datetime import datetime, date, timezone
from zoneinfo import ZoneInfo
from sqlalchemy import select, or_, and_, exists, update, func
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased, selectinload

from backend.models.task import Task, TaskKind, TaskParticipant, TaskStatus, task_assignees

# Task ``start_time`` values are stored as naive Israel local wall-clock (see the
# serializer note in ``backend/schemas/task.py``), so "has the task come due?"
# must be judged against Israel-local now — not UTC — to stay correct across the
# 2–3h offset (and DST).
ISRAEL_TZ = ZoneInfo("Asia/Jerusalem")


class TaskRepository:
    def __init__(self, db: AsyncSession):
        self.db = db

    @staticmethod
    def _general_only():
        """Restrict to regular tasks. Every query here serves the regular task
        screens, so collection (גבייה) tasks must never leak into them."""
        return Task.task_kind == TaskKind.GENERAL

    @staticmethod
    def _visible_to_user_clause(user_id: int):
        """Tasks in a user's calendar: they are an assignee (primary OR co-owner)
        OR they are an invited participant."""
        return or_(
            Task.assigned_to_user_id == user_id,
            exists()
            .where(task_assignees.c.task_id == Task.id)
            .where(task_assignees.c.user_id == user_id),
            exists().where(TaskParticipant.task_id == Task.id).where(TaskParticipant.user_id == user_id),
        )

    async def create(self, task: Task) -> Task:
        self.db.add(task)
        await self.db.flush()
        await self.db.refresh(task)
        return task

    async def list(
        self,
        assigned_to_user_id: int | None = None,
        for_user_id: int | None = None,
        start: datetime | None = None,
        end: datetime | None = None,
        include_archived: bool = False,
    ) -> list[Task]:
        q = (
            select(Task)
            .options(
                selectinload(Task.assigned_user),
                selectinload(Task.assignees),
                selectinload(Task.attachments),
                selectinload(Task.labels),
                selectinload(Task.participants).selectinload(TaskParticipant.user),
            )
            .where(self._general_only())
            .order_by(Task.start_time)
        )
        if not include_archived:
            q = q.where(Task.is_archived == False)
        if for_user_id is not None:
            # Show tasks where user is owner OR invited participant (like Outlook)
            q = q.where(self._visible_to_user_clause(for_user_id))
        elif assigned_to_user_id is not None:
            # Admin filtering by a user: owner OR invited participant, so a task the
            # user merely attends (assigned to someone else) still shows in their calendar.
            q = q.where(self._visible_to_user_clause(assigned_to_user_id))
        if start is not None and end is not None:
            q = q.where(
                or_(
                    and_(Task.start_time.is_(None), Task.end_time.is_(None)),
                    and_(Task.end_time >= start, Task.start_time <= end),
                    # Recurring series that started on/before the range end and
                    # haven't ended yet may project occurrences INTO this range,
                    # even though their stored (first) occurrence is in the past.
                    # The frontend expands the actual occurrences per range.
                    and_(
                        Task.recurrence_rule != "",
                        Task.start_time <= end,
                        or_(
                            Task.recurrence_end_date.is_(None),
                            Task.recurrence_end_date >= start.date(),
                        ),
                    ),
                )
            )
        elif start is not None:
            q = q.where(
                or_(
                    Task.start_time.is_(None),
                    Task.end_time >= start,
                    Task.recurrence_rule != "",
                )
            )
        elif end is not None:
            q = q.where(or_(Task.start_time.is_(None), Task.start_time <= end))
        result = await self.db.execute(q)
        return list(result.unique().scalars().all())

    async def list_by_apartment(self, apartment_id: int) -> list[Task]:
        """Non-archived tasks linked to a reception-desk apartment, newest first."""
        result = await self.db.execute(
            select(Task)
            .options(selectinload(Task.assigned_user))
            .where(Task.apartment_id == apartment_id)
            .where(Task.is_archived == False)  # noqa: E712
            .where(self._general_only())
            .order_by(Task.start_time.is_(None), Task.start_time)
        )
        return list(result.unique().scalars().all())

    async def list_archived_by_apartment(self, apartment_id: int) -> list[Task]:
        """Archived tasks linked to a reception-desk apartment, newest-archived first."""
        result = await self.db.execute(
            select(Task)
            .options(selectinload(Task.assigned_user))
            .where(Task.apartment_id == apartment_id)
            .where(Task.is_archived == True)  # noqa: E712
            .where(self._general_only())
            .order_by(Task.archived_at.desc())
        )
        return list(result.unique().scalars().all())

    async def count_open_by_apartment_ids(self, apartment_ids: list[int]) -> dict[int, int]:
        """Count "due" open tasks per apartment — the signal behind the reception
        grid's per-apartment task indicator.

        A task counts only when it is non-archived, non-completed AND its time has
        actually arrived: it either has no scheduled start (``start_time IS NULL``
        — immediate work with no future date to wait for) or its ``start_time`` is
        now-or-earlier. Future-dated tasks (e.g. a recurring task scheduled ahead)
        are deliberately excluded so the grid flags an apartment only once the work
        is genuinely pending, instead of lighting up every apartment the moment a
        future task is planned.

        Returns a ``{apartment_id: open_task_count}`` mapping in a single grouped
        query. Apartments with no due open tasks are simply absent from the mapping.
        """
        if not apartment_ids:
            return {}
        now_israel = datetime.now(ISRAEL_TZ).replace(tzinfo=None)
        result = await self.db.execute(
            select(Task.apartment_id, func.count(Task.id))
            .where(Task.apartment_id.in_(apartment_ids))
            .where(Task.is_archived == False)  # noqa: E712
            .where(self._general_only())
            .where(Task.status != TaskStatus.COMPLETED)
            .where(or_(Task.start_time.is_(None), Task.start_time <= now_israel))
            .group_by(Task.apartment_id)
        )
        return {apartment_id: count for apartment_id, count in result.all()}

    async def get(self, task_id: int, kind: str = TaskKind.GENERAL) -> Task | None:
        result = await self.db.execute(
            select(Task)
            .options(
                selectinload(Task.assigned_user),
                selectinload(Task.assignees),
                selectinload(Task.attachments),
                selectinload(Task.labels),
                selectinload(Task.participants).selectinload(TaskParticipant.user),
            )
            .where(Task.id == task_id)
            .where(Task.task_kind == kind)
        )
        return result.unique().scalar_one_or_none()

    async def update(self, task: Task) -> Task:
        await self.db.flush()
        await self.db.refresh(task)
        return task

    async def delete(self, task: Task) -> None:
        await self.db.delete(task)
        await self.db.flush()

    # ── Linked tasks (משימות מקושרות) ─────────────────────────────────────────
    #
    # Locking protocol (PostgreSQL, READ COMMITTED) — every change to the link
    # structure follows it, which is what keeps links one level deep under
    # concurrency and keeps "delete the main task" from missing a linked task:
    #
    #   * A main task's row is always locked BEFORE its linked tasks' rows.
    #   * Adding a linked task under P (create / link) locks P first, so it waits
    #     for anything else holding P (delete, another link, archive's UPDATE).
    #     Independently, the FK check on parent_task_id takes KEY SHARE on P, which
    #     conflicts with FOR UPDATE — even code that skips the lock waits.
    #   * Deleting P locks P ALONE first, and only then, in a SEPARATE statement,
    #     selects and locks its linked tasks. Under READ COMMITTED every statement
    #     takes a fresh snapshot, so the second statement sees every linked task
    #     committed before P's lock was granted, and no new one can appear while P
    #     is held. (A single "id = P OR parent_task_id = P FOR UPDATE" statement
    #     would NOT be safe: after waiting on P it re-checks only the rows it had
    #     already found, never rows inserted meanwhile.)
    #   * Linking X under P locks both rows in id order in one statement. Before the
    #     link both are independent tasks, so no main-before-linked order applies.
    #   * Everything is re-validated AFTER the lock (populate_existing), never
    #     against values read before it.
    # On SQLite (tests) FOR UPDATE is a no-op; the real behaviour is covered by
    # backend/tests/postgres/test_task_linking_pg.py.

    def _detail_options(self):
        return (
            selectinload(Task.assigned_user),
            selectinload(Task.assignees),
            selectinload(Task.attachments),
            selectinload(Task.labels),
            selectinload(Task.participants).selectinload(TaskParticipant.user),
        )

    async def lock_task(self, task_id: int) -> Task | None:
        """Lock one regular task's row (FOR UPDATE) and return it freshly loaded."""
        result = await self.db.execute(
            select(Task)
            .options(*self._detail_options())
            .where(Task.id == task_id)
            .where(self._general_only())
            .with_for_update(of=Task)
            .execution_options(populate_existing=True)
        )
        return result.unique().scalar_one_or_none()

    async def lock_pair(self, first_id: int, second_id: int) -> dict[int, Task]:
        """Lock two regular tasks' rows in id order, in one statement."""
        result = await self.db.execute(
            select(Task)
            .options(*self._detail_options())
            .where(Task.id.in_((first_id, second_id)))
            .where(self._general_only())
            .order_by(Task.id)
            .with_for_update(of=Task)
            .execution_options(populate_existing=True)
        )
        return {t.id: t for t in result.unique().scalars().all()}

    async def lock_linked(self, parent_id: int) -> list[Task]:
        """Lock and return P's linked tasks (id order). Call ONLY while holding P's lock."""
        result = await self.db.execute(
            select(Task)
            .options(*self._detail_options())
            .where(Task.parent_task_id == parent_id)
            .order_by(Task.id)
            .with_for_update(of=Task)
            .execution_options(populate_existing=True)
        )
        return list(result.unique().scalars().all())

    async def list_linked(self, parent_id: int) -> list[Task]:
        """P's linked tasks (no lock), with what access checks and summaries need."""
        result = await self.db.execute(
            select(Task)
            .options(
                selectinload(Task.assignees),
                selectinload(Task.participants),
            )
            .where(Task.parent_task_id == parent_id)
            .where(self._general_only())
            .order_by(Task.id)
        )
        return list(result.unique().scalars().all())

    async def has_linked(self, task_id: int) -> bool:
        result = await self.db.execute(
            select(exists().where(Task.parent_task_id == task_id))
        )
        return bool(result.scalar())

    async def get_brief(self, task_id: int) -> Task | None:
        """A regular task with what an access check and a summary need (no lock)."""
        result = await self.db.execute(
            select(Task)
            .options(selectinload(Task.assignees), selectinload(Task.participants))
            .where(Task.id == task_id)
            .where(self._general_only())
        )
        return result.unique().scalar_one_or_none()

    async def detach_linked(self, parent_id: int) -> None:
        """Turn every linked task of P into an ordinary task (explicit, not FK SET NULL,
        so SQLite tests — which do not enforce FKs — behave like PostgreSQL)."""
        await self.db.execute(
            update(Task)
            .where(Task.parent_task_id == parent_id)
            .values(parent_task_id=None)
            .execution_options(synchronize_session="fetch")
        )

    async def linked_counts(self, parent_ids: list[int], viewer_id: int | None) -> dict[int, int]:
        """{parent_id: number of its linked tasks the viewer may see}, one grouped query.

        ``viewer_id=None`` means an Admin (sees everything). Served by the partial
        index ix_tasks_parent_task_id.
        """
        if not parent_ids:
            return {}
        q = (
            select(Task.parent_task_id, func.count(Task.id))
            .where(Task.parent_task_id.in_(parent_ids))
            .where(self._general_only())
            .group_by(Task.parent_task_id)
        )
        if viewer_id is not None:
            q = q.where(self._visible_to_user_clause(viewer_id))
        result = await self.db.execute(q)
        return {pid: cnt for pid, cnt in result.all()}

    async def search_link_candidates(
        self, manager_id: int | None, exclude_id: int, q: str | None, limit: int = 20
    ) -> list[Task]:
        """Tasks that may be linked under a main task: regular, not archived, not
        linked and without linked tasks of their own, which the user both may SEE
        (``can_access_task``) and manages (``can_manage_task``: an assignee or the
        creator). ``manager_id=None`` = Admin. A creator who is neither an assignee
        nor a participant cannot see the task, so it is not offered."""
        child = aliased(Task)
        stmt = (
            select(Task)
            .options(selectinload(Task.assignees))
            .where(self._general_only())
            .where(Task.id != exclude_id)
            .where(Task.is_archived == False)  # noqa: E712
            .where(Task.parent_task_id.is_(None))
            .where(~exists().where(child.parent_task_id == Task.id))
            .order_by(Task.updated_at.desc())
            .limit(limit)
        )
        if manager_id is not None:
            stmt = stmt.where(self._visible_to_user_clause(manager_id)).where(
                or_(
                    Task.assigned_to_user_id == manager_id,
                    Task.created_by_user_id == manager_id,
                    exists()
                    .where(task_assignees.c.task_id == Task.id)
                    .where(task_assignees.c.user_id == manager_id),
                )
            )
        if q and q.strip():
            stmt = stmt.where(Task.title.icontains(q.strip(), autoescape=True))
        result = await self.db.execute(stmt)
        return list(result.unique().scalars().all())

    async def list_archived(
        self,
        date_from: datetime | None = None,
        date_to: datetime | None = None,
        assigned_to_user_id: int | None = None,
        for_user_id: int | None = None,
    ) -> list[Task]:
        q = (
            select(Task)
            .options(
                selectinload(Task.assigned_user),
                selectinload(Task.assignees),
                selectinload(Task.attachments),
                selectinload(Task.labels),
                selectinload(Task.participants).selectinload(TaskParticipant.user),
            )
            .where(Task.is_archived == True)
            .where(self._general_only())
            .order_by(Task.archived_at.desc())
        )
        if for_user_id is not None:
            q = q.where(self._visible_to_user_clause(for_user_id))
        elif assigned_to_user_id is not None:
            q = q.where(self._visible_to_user_clause(assigned_to_user_id))
        if date_from is not None:
            q = q.where(Task.archived_at >= date_from)
        if date_to is not None:
            q = q.where(Task.archived_at <= date_to)
        result = await self.db.execute(q)
        return list(result.unique().scalars().all())

    async def list_super_tasks(self) -> list[Task]:
        """Return non-archived, non-completed super tasks, oldest first."""
        q = (
            select(Task)
            .options(
                selectinload(Task.assigned_user),
                selectinload(Task.assignees),
                selectinload(Task.attachments),
                selectinload(Task.labels),
                selectinload(Task.participants).selectinload(TaskParticipant.user),
            )
            .where(Task.is_super_task == True)   # noqa: E712
            .where(self._general_only())
            .where(Task.is_archived == False)     # noqa: E712
            .where(Task.status != TaskStatus.COMPLETED)
            .order_by(Task.created_at.asc())
        )
        result = await self.db.execute(q)
        return list(result.unique().scalars().all())

    async def list_backlog(
        self,
        assigned_to_user_id: int | None = None,
        for_user_id: int | None = None,
    ) -> list[Task]:
        """Return backlog tasks: no-date pending tasks OR explicitly-flagged tasks.

        A task belongs in the backlog when it has no date (``start_time IS NULL``)
        and its status is ``pending`` (not yet started), OR it was explicitly
        flagged ``is_backlog == True``. Archived and completed tasks are always
        excluded. Member sees own/invited; Admin can filter by user.
        """
        q = (
            select(Task)
            .options(
                selectinload(Task.assigned_user),
                selectinload(Task.assignees),
                selectinload(Task.attachments),
                selectinload(Task.labels),
                selectinload(Task.participants).selectinload(TaskParticipant.user),
            )
            .where(
                or_(
                    Task.is_backlog == True,  # noqa: E712
                    and_(
                        Task.start_time.is_(None),
                        Task.status == TaskStatus.PENDING,
                    ),
                )
            )
            .where(Task.is_archived == False)  # noqa: E712
            .where(Task.status != TaskStatus.COMPLETED)
            .where(self._general_only())
            .order_by(Task.created_at.asc())
        )
        if for_user_id is not None:
            q = q.where(self._visible_to_user_clause(for_user_id))
        elif assigned_to_user_id is not None:
            q = q.where(self._visible_to_user_clause(assigned_to_user_id))
        result = await self.db.execute(q)
        return list(result.unique().scalars().all())

    async def archive_if_active(self, task_id: int, kind: str) -> datetime | None:
        """Archive the task only if it is not archived yet, in one conditional UPDATE.

        Returns the archived_at written, or None when nothing changed (already
        archived, or another request archived it first: on PostgreSQL a concurrent
        request waits for the row lock and then matches no row). Only the request
        that actually archived gets a timestamp, so only it creates notifications.
        """
        now = datetime.now(timezone.utc).replace(tzinfo=None)
        result = await self.db.execute(
            update(Task)
            .where(Task.id == task_id, Task.task_kind == kind, Task.is_archived == False)  # noqa: E712
            .values(is_archived=True, archived_at=now)
            .returning(Task.archived_at)
            .execution_options(synchronize_session=False)
        )
        return result.scalar_one_or_none()

    async def archive_completed_tasks(self) -> int:
        today_midnight = datetime.combine(date.today(), datetime.min.time())
        now = datetime.now(timezone.utc).replace(tzinfo=None)
        stmt = (
            update(Task)
            .where(
                Task.status == TaskStatus.COMPLETED,
                Task.completed_at.isnot(None),
                Task.completed_at < today_midnight,
                Task.is_archived == False,
                self._general_only(),
            )
            .values(is_archived=True, archived_at=now)
            .execution_options(synchronize_session=False)
        )
        result = await self.db.execute(stmt)
        await self.db.flush()
        return result.rowcount
