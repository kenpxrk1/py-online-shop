from datetime import datetime
from uuid import UUID

from sqlalchemy import func, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.order_promotion import (
    GrantSource,
    OrderPromotion,
    PromotionType,
    UserPromotionGrant,
)
from app.models.user import User


class OrderPromotionRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def get_for_update(self, promotion_id: UUID) -> OrderPromotion | None:
        return await self.session.get(
            OrderPromotion, promotion_id, with_for_update=True, populate_existing=True
        )

    async def list(
        self, kind: PromotionType | None, active: bool | None, page: int, size: int
    ) -> tuple[list[OrderPromotion], int]:
        filters = []
        if kind is not None:
            filters.append(OrderPromotion.type == kind)
        if active is not None:
            filters.append(OrderPromotion.is_active.is_(active))
        total = await self.session.scalar(
            select(func.count()).select_from(OrderPromotion).where(*filters)
        )
        rows = await self.session.scalars(
            select(OrderPromotion)
            .where(*filters)
            .order_by(OrderPromotion.created_at.desc(), OrderPromotion.id.desc())
            .offset((page - 1) * size)
            .limit(size)
        )
        return list(rows), total or 0

    async def active_users(self, ids: set[UUID]) -> set[UUID]:
        return set(
            await self.session.scalars(
                select(User.id)
                .where(User.id.in_(ids), User.is_active.is_(True))
                .order_by(User.id)
                .with_for_update(read=True)
            )
        )

    async def assign(self, promotion_id: UUID, ids: set[UUID], admin_id: UUID) -> int:
        """Insert only new grants and count them."""
        stmt = (
            insert(UserPromotionGrant)
            .values(
                [
                    dict(
                        user_id=user_id,
                        promotion_id=promotion_id,
                        assigned_by=admin_id,
                        source=GrantSource.ADMIN,
                    )
                    for user_id in sorted(ids)
                ]
            )
            .on_conflict_do_nothing(index_elements=["promotion_id", "user_id"])
            .returning(UserPromotionGrant.id)
        )
        return len((await self.session.scalars(stmt)).all())

    async def grant_for_update(
        self, promotion_id: UUID, user_id: UUID
    ) -> UserPromotionGrant | None:
        return await self.session.scalar(
            select(UserPromotionGrant)
            .where(
                UserPromotionGrant.promotion_id == promotion_id,
                UserPromotionGrant.user_id == user_id,
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        )

    async def welcome(self, user_id: UUID, now: datetime) -> None:
        """Grant the highest unexpired welcome discount once per user."""
        promotion_id = await self.session.scalar(
            select(OrderPromotion.id)
            .where(
                OrderPromotion.type == PromotionType.WELCOME,
                OrderPromotion.is_active.is_(True),
                OrderPromotion.ends_at > now,
            )
            .order_by(
                OrderPromotion.discount_percent.desc(), OrderPromotion.ends_at, OrderPromotion.id
            )
            .limit(1)
            .with_for_update(read=True)
        )
        if promotion_id is not None:
            await self.session.execute(
                insert(UserPromotionGrant)
                .values(user_id=user_id, promotion_id=promotion_id, source=GrantSource.WELCOME)
                .on_conflict_do_nothing(
                    index_elements=["user_id"], index_where=text("source = 'welcome'")
                )
            )

    async def public(self, code: str) -> OrderPromotion | None:
        return await self.session.scalar(
            select(OrderPromotion)
            .where(OrderPromotion.type == PromotionType.PUBLIC, OrderPromotion.code == code)
            .with_for_update(read=True)
            .execution_options(populate_existing=True)
        )

    async def grants(
        self, user_id: UUID, *, checkout: bool = False
    ) -> list[tuple[OrderPromotion, UserPromotionGrant]]:
        """Lock eligible grants during checkout to prevent reuse."""
        stmt = (
            select(OrderPromotion, UserPromotionGrant)
            .join(UserPromotionGrant, UserPromotionGrant.promotion_id == OrderPromotion.id)
            .where(
                UserPromotionGrant.user_id == user_id,
                OrderPromotion.type.in_([PromotionType.WELCOME, PromotionType.PERSONAL]),
            )
            .order_by(OrderPromotion.id)
        )
        if checkout:
            stmt = (
                stmt.where(
                    UserPromotionGrant.used_at.is_(None),
                    UserPromotionGrant.revoked_at.is_(None),
                    OrderPromotion.is_active.is_(True),
                )
                .with_for_update(of=UserPromotionGrant)
                .execution_options(populate_existing=True)
            )
        return [tuple(row) for row in await self.session.execute(stmt)]
