"""
repositories/base_repository.py
================================
Generic async repository providing standard CRUD operations for any
SQLAlchemy 2.x mapped model.

Usage::

    class UserRepository(BaseRepository[User]):
        model = User
"""
from __future__ import annotations

from typing import Any, Generic, Sequence, Type, TypeVar

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.database.base import Base

ModelT = TypeVar("ModelT", bound=Base)


class BaseRepository(Generic[ModelT]):
    """
    Generic async CRUD repository.

    Subclasses must set ``model: Type[ModelT]`` as a class attribute.

    Args:
        db: The async session for this unit-of-work.
    """

    model: Type[ModelT]

    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    # ------------------------------------------------------------------
    # Core CRUD
    # ------------------------------------------------------------------

    async def get(self, pk: Any) -> ModelT | None:
        """Fetch a single row by primary key. Returns None if not found."""
        return await self.db.get(self.model, pk)

    async def get_or_raise(self, pk: Any) -> ModelT:
        """Fetch by PK, raising ValueError when not found."""
        obj = await self.get(pk)
        if obj is None:
            raise ValueError(f"{self.model.__name__} with pk={pk!r} not found")
        return obj

    async def list(
        self,
        *,
        limit: int = 100,
        offset: int = 0,
        order_by: Any = None,
    ) -> Sequence[ModelT]:
        """Return a paginated list of all rows, optionally ordered."""
        stmt = select(self.model)
        if order_by is not None:
            stmt = stmt.order_by(order_by)
        stmt = stmt.limit(limit).offset(offset)
        result = await self.db.execute(stmt)
        return result.scalars().all()

    async def create(self, **kwargs: Any) -> ModelT:
        """Create and persist a new row, returning the flushed instance."""
        obj = self.model(**kwargs)
        self.db.add(obj)
        await self.db.flush()
        await self.db.refresh(obj)
        return obj

    async def add(self, obj: ModelT) -> ModelT:
        """Add an already-constructed instance, flush, and refresh."""
        self.db.add(obj)
        await self.db.flush()
        await self.db.refresh(obj)
        return obj

    async def update(self, obj: ModelT, **kwargs: Any) -> ModelT:
        """Patch *obj* with the supplied keyword arguments and flush."""
        for key, value in kwargs.items():
            setattr(obj, key, value)
        self.db.add(obj)
        await self.db.flush()
        await self.db.refresh(obj)
        return obj

    async def delete(self, obj: ModelT) -> None:
        """Delete *obj* and flush."""
        await self.db.delete(obj)
        await self.db.flush()

    async def count(self) -> int:
        """Return the total number of rows in the table."""
        from sqlalchemy import func
        result = await self.db.execute(select(func.count()).select_from(self.model))
        return result.scalar_one()
