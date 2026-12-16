from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from uuid import UUID, uuid4

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    Numeric,
    String,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class PromotionType(StrEnum):
    PUBLIC = "public"
    PERSONAL = "personal"
    WELCOME = "welcome"


class GrantSource(StrEnum):
    ADMIN = "admin"
    WELCOME = "welcome"


class OrderPromotion(Base):
    __tablename__ = "order_promotions"
    __table_args__ = (
        CheckConstraint("discount_percent > 0 AND discount_percent <= 100", name="discount"),
        CheckConstraint("ends_at > starts_at", name="period"),
        CheckConstraint(
            "(type = 'public' AND code IS NOT NULL AND code <> '' AND code = upper(trim(code))) "
            "OR (type <> 'public' AND code IS NULL)",
            name="code",
        ),
    )
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    name: Mapped[str] = mapped_column(String(255))
    code: Mapped[str | None] = mapped_column(String(32), unique=True)
    discount_percent: Mapped[Decimal] = mapped_column(Numeric(5, 2))
    type: Mapped[PromotionType] = mapped_column(
        Enum(PromotionType, name="order_promotion_type", values_callable=list)
    )
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    ends_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    is_active: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class UserPromotionGrant(Base):
    __tablename__ = "user_promotion_grants"
    __table_args__ = (
        UniqueConstraint("promotion_id", "user_id"),
        Index(
            "uq_user_welcome", "user_id", unique=True, postgresql_where=text("source = 'welcome'")
        ),
        CheckConstraint(
            "(used_at IS NULL) = (order_id IS NULL) AND (used_at IS NULL OR revoked_at IS NULL)",
            name="usage",
        ),
    )
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    promotion_id: Mapped[UUID] = mapped_column(ForeignKey("order_promotions.id"))
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    assigned_by: Mapped[UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    source: Mapped[GrantSource] = mapped_column(
        Enum(GrantSource, name="grant_source", values_callable=list)
    )
    assigned_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    order_id: Mapped[UUID | None] = mapped_column(ForeignKey("orders.id"), unique=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
