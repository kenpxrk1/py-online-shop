from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal
from uuid import UUID

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.order_promotion import OrderPromotion, PromotionType, UserPromotionGrant
from app.repositories.order_promotions import OrderPromotionRepository
from app.schemas.order_promotions import (
    AssignmentResult,
    MyPromotion,
    OrderPromotionCreate,
    OrderPromotionRead,
    OrderPromotionUpdate,
)
from app.schemas.promotions import PromotionPage, validate_period
from app.security.tokens import utc_now


class DiscountError(Exception):
    def __init__(self, status: int, detail: str):
        self.status = status
        self.detail = detail


def discount_amount(subtotal: Decimal, percent: Decimal) -> Decimal:
    return (subtotal * percent / 100).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def available(promotion: OrderPromotion, now: datetime) -> bool:
    return promotion.is_active and promotion.starts_at <= now < promotion.ends_at


def best_grant(
    grants: list[tuple[OrderPromotion, UserPromotionGrant]], now: datetime
) -> tuple[OrderPromotion, UserPromotionGrant] | None:
    eligible = (
        (promotion, grant)
        for promotion, grant in grants
        if grant.used_at is None and grant.revoked_at is None and available(promotion, now)
    )
    return min(
        eligible,
        key=lambda pair: (-pair[0].discount_percent, pair[0].ends_at, pair[0].id),
        default=None,
    )


class OrderPromotionService:
    def __init__(self, session: AsyncSession):
        self.session = session
        self.repo = OrderPromotionRepository(session)

    async def _get(self, promotion_id: UUID) -> OrderPromotion:
        promotion = await self.repo.get_for_update(promotion_id)
        if promotion is None:
            raise DiscountError(404, "Order promotion not found")
        return promotion

    async def _save(self, promotion: OrderPromotion) -> OrderPromotionRead:
        try:
            await self.session.flush()
            await self.session.refresh(promotion)
            result = OrderPromotionRead.model_validate(promotion)
            await self.session.commit()
            return result
        except IntegrityError as exc:
            await self.session.rollback()
            if getattr(exc.orig.__cause__, "constraint_name", None) == "uq_order_promotions_code":
                raise DiscountError(409, "Promotion code already exists") from exc
            raise

    async def create(self, payload: OrderPromotionCreate) -> OrderPromotionRead:
        promotion = OrderPromotion(**payload.model_dump())
        self.session.add(promotion)
        return await self._save(promotion)

    async def update(self, promotion_id: UUID, payload: OrderPromotionUpdate) -> OrderPromotionRead:
        promotion = await self._get(promotion_id)
        try:
            validate_period(
                payload.starts_at or promotion.starts_at, payload.ends_at or promotion.ends_at
            )
        except ValueError as exc:
            raise DiscountError(422, str(exc)) from exc
        for key, value in payload.model_dump(exclude_unset=True).items():
            setattr(promotion, key, value)
        return await self._save(promotion)

    async def list(
        self, kind: PromotionType | None, active: bool | None, page: int, size: int
    ) -> PromotionPage[OrderPromotionRead]:
        items, total = await self.repo.list(kind, active, page, size)
        return PromotionPage[OrderPromotionRead](
            items=items, total=total, page=page, page_size=size, pages=(total + size - 1) // size
        )

    async def assign(
        self, promotion_id: UUID, user_ids: list[UUID], admin_id: UUID
    ) -> AssignmentResult:
        ids = set(user_ids)
        if await self.repo.active_users(ids) != ids:
            raise DiscountError(409, "All recipients must exist and be active")
        promotion = await self._get(promotion_id)
        if promotion.type != PromotionType.PERSONAL:
            raise DiscountError(409, "Only personal promotions can be assigned")
        assigned = await self.repo.assign(promotion_id, ids, admin_id)
        await self.session.commit()
        return AssignmentResult(assigned=assigned, existing=len(ids) - assigned)

    async def revoke(self, promotion_id: UUID, user_id: UUID) -> None:
        grant = await self.repo.grant_for_update(promotion_id, user_id)
        if grant is None:
            raise DiscountError(404, "Assignment not found")
        if grant.used_at is not None:
            raise DiscountError(409, "Discount already used")
        if grant.revoked_at is None:
            grant.revoked_at = utc_now()
        await self.session.commit()

    async def mine(self, user_id: UUID) -> list[MyPromotion]:
        now = utc_now()
        return [
            MyPromotion(
                promotion_id=promotion.id,
                name=promotion.name,
                type=promotion.type,
                discount_percent=promotion.discount_percent,
                starts_at=promotion.starts_at,
                ends_at=promotion.ends_at,
                is_available=grant.used_at is None
                and grant.revoked_at is None
                and available(promotion, now),
                is_used=grant.used_at is not None,
            )
            for promotion, grant in await self.repo.grants(user_id)
        ]

    async def for_checkout(
        self, user_id: UUID | None, code: str | None
    ) -> tuple[OrderPromotion | None, UserPromotionGrant | None]:
        if user_id is None:
            return None, None
        if code is not None:
            promotion = await self.repo.public(code)
            if promotion is None or not available(promotion, utc_now()):
                raise DiscountError(409, "Invalid or inactive promotion code")
            return promotion, None
        grants = await self.repo.grants(user_id, checkout=True)
        return best_grant(grants, utc_now()) or (None, None)
