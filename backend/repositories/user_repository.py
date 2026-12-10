from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from backend.models.user import User
from backend.repositories.base import BaseRepository


class UserRepository(BaseRepository[User]):
    model = User

    async def get_by_email(self, email: str) -> User | None:
        res = await self.db.execute(select(User).where(User.email == email))
        return res.scalar_one_or_none()

    async def active_by_emails(self, emails: list[str]) -> list[User]:
        """The active users with the given e-mails (case-insensitive), in the order of
        ``emails``. An address with no active user is simply left out."""
        wanted = [e.strip().lower() for e in emails if e and e.strip()]
        if not wanted:
            return []
        res = await self.db.execute(
            select(User).where(func.lower(User.email).in_(wanted), User.is_active.is_(True))
        )
        by_email = {u.email.lower(): u for u in res.scalars()}
        return [by_email[e] for e in dict.fromkeys(wanted) if e in by_email]

    async def users_by_id(self, user_ids) -> dict[int, User]:
        """Users of the given ids in one query (None ids are ignored)."""
        ids = {i for i in user_ids if i is not None}
        if not ids:
            return {}
        res = await self.db.execute(select(User).where(User.id.in_(ids)))
        return {u.id: u for u in res.scalars()}

    async def list(self) -> list[User]:
        """Return all users that were not moved to the archive (active and inactive)."""
        res = await self.db.execute(select(User).where(User.archived_at.is_(None)))
        return list(res.scalars().all())

    async def list_archived(self) -> list[User]:
        """Return archived users, most recently archived first."""
        res = await self.db.execute(
            select(User).where(User.archived_at.is_not(None)).order_by(User.archived_at.desc())
        )
        return list(res.scalars().all())

    async def has_admin_user(self) -> bool:
        """Check if any admin user exists in the system"""
        from backend.models.user import UserRole
        res = await self.db.execute(select(User).where(User.role == UserRole.ADMIN.value))
        return res.scalar_one_or_none() is not None

    async def list_admins(self) -> list[User]:
        """Return every active admin user that can authenticate with a password."""
        from backend.models.user import UserRole
        res = await self.db.execute(
            select(User).where(
                User.role == UserRole.ADMIN.value,
                User.is_active.is_(True),
                User.password_hash.is_not(None),
            )
        )
        return list(res.scalars().all())

    async def delete(self, entity: User) -> None:
        """Delete a user with rollback on failure"""
        try:
            await self.db.delete(entity)
            await self.db.commit()
        except Exception as e:
            await self.db.rollback()
            raise e
