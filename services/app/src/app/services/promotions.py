from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.product import Product
from app.models.promotion import Promotion
from app.repositories.promotions import PromotionRepository
from app.schemas.promotions import (
    PromotionCreate,
    PromotionPage,
    PromotionPublicRead,
    PromotionRead,
    PromotionStatus,
    PromotionUpdate,
    validate_period,
)


class PromotionError(Exception):
    def __init__(self, status: int, detail: str):
        self.status = status
        self.detail = detail


def utc_now() -> datetime:
    return datetime.now(UTC)


def promotion_status(promotion: Promotion, now: datetime) -> PromotionStatus:
    if not promotion.is_active:
        return PromotionStatus.INACTIVE
    if now < promotion.starts_at:
        return PromotionStatus.SCHEDULED
    if now >= promotion.ends_at:
        return PromotionStatus.EXPIRED
    return PromotionStatus.ACTIVE


class PromotionService:
    def __init__(self, session: AsyncSession):
        self.session = session
        self.promotions = PromotionRepository(session)

    async def _get(
        self, promotion_id: UUID, *, public_at: datetime | None = None, lock: bool = False
    ) -> Promotion:
        promotion = await self.promotions.get(promotion_id, public_at=public_at, lock=lock)
        if promotion is None:
            raise PromotionError(404, "Promotion not found")
        return promotion

    @staticmethod
    def _admin_read(promotion: Promotion, now: datetime) -> PromotionRead:
        return PromotionRead(
            id=promotion.id,
            name=promotion.name,
            description=promotion.description,
            discount_percent=promotion.discount_percent,
            starts_at=promotion.starts_at,
            ends_at=promotion.ends_at,
            products=promotion.products,
            is_active=promotion.is_active,
            status=promotion_status(promotion, now),
            created_at=promotion.created_at,
            updated_at=promotion.updated_at,
        )

    async def public_detail(self, promotion_id: UUID) -> PromotionPublicRead:
        return PromotionPublicRead.model_validate(
            await self._get(promotion_id, public_at=utc_now())
        )

    async def admin_detail(self, promotion_id: UUID) -> PromotionRead:
        return self._admin_read(await self._get(promotion_id), utc_now())

    async def public_list(self, page: int, page_size: int) -> PromotionPage[PromotionPublicRead]:
        rows, total = await self.promotions.list(page, page_size, public_at=utc_now())
        return PromotionPage(
            items=[PromotionPublicRead.model_validate(row) for row in rows],
            total=total,
            page=page,
            page_size=page_size,
            pages=(total + page_size - 1) // page_size,
        )

    async def admin_list(
        self, page: int, page_size: int, is_active: bool | None
    ) -> PromotionPage[PromotionRead]:
        now = utc_now()
        rows, total = await self.promotions.list(page, page_size, is_active=is_active)
        return PromotionPage(
            items=[self._admin_read(row, now) for row in rows],
            total=total,
            page=page,
            page_size=page_size,
            pages=(total + page_size - 1) // page_size,
        )

    async def _validate_products(self, ids: list[UUID]) -> list[Product]:
        products = await self.promotions.products_for_update(ids)
        if len(products) != len(ids):
            raise PromotionError(404, "One or more products were not found")
        if any(not product.is_active for product in products):
            raise PromotionError(409, "Only active products can be added to a promotion")
        return products

    async def _commit(self, *, updated: Promotion | None = None) -> None:
        try:
            if updated is not None:
                await self.session.flush()
                # Load the server-side onupdate value before serializing the response.
                await self.session.refresh(updated, ["updated_at"])
            await self.session.commit()
        except IntegrityError:
            await self.session.rollback()
            raise

    async def create(self, payload: PromotionCreate) -> PromotionRead:
        products = await self._validate_products(payload.product_ids)
        promotion = Promotion(**payload.model_dump(exclude={"product_ids"}), products=products)
        self.promotions.add(promotion)
        await self._commit()
        return self._admin_read(promotion, utc_now())

    async def update(self, promotion_id: UUID, payload: PromotionUpdate) -> PromotionRead:
        promotion = await self._get(promotion_id, lock=True)
        changes = payload.model_dump(exclude_unset=True, exclude={"product_ids"})
        try:
            validate_period(
                changes.get("starts_at", promotion.starts_at),
                changes.get("ends_at", promotion.ends_at),
            )
        except ValueError as exc:
            raise PromotionError(422, str(exc)) from exc

        if payload.product_ids is not None:
            promotion.products = await self._validate_products(payload.product_ids)
        for field, value in changes.items():
            setattr(promotion, field, value)
        if changes or payload.product_ids is not None:
            promotion.updated_at = utc_now()
        await self._commit(updated=promotion)
        return self._admin_read(promotion, utc_now())

    async def deactivate(self, promotion_id: UUID) -> None:
        promotion = await self._get(promotion_id, lock=True)
        if promotion.is_active:
            promotion.is_active = False
            promotion.updated_at = utc_now()
        await self._commit()
