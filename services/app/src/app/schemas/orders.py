from datetime import datetime
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.models.order import OrderStatus
from app.schemas.auth import EmailPayload
from app.schemas.order_promotions import PromotionCode


class OrderCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    promotion_code: PromotionCode | None = None
    contact_name: str = Field(min_length=1, max_length=200)
    contact_email: str = Field(max_length=255)
    contact_phone: str = Field(min_length=1, max_length=30)
    delivery_address: str = Field(min_length=1, max_length=2000)

    @field_validator("contact_email")
    @classmethod
    def validate_email(cls, value: str) -> str:
        return EmailPayload.validate_email(value)


class OrderItemRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    product_id: UUID | None
    product_name: str
    unit_price: Decimal
    quantity: int
    line_total: Decimal


class OrderRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    contact_name: str
    contact_email: str
    contact_phone: str
    delivery_address: str
    id: UUID
    status: OrderStatus
    subtotal_amount: Decimal
    discount_amount: Decimal
    order_promotion_id: UUID | None
    promotion_name_snapshot: str | None
    promotion_code_snapshot: str | None
    discount_percent_snapshot: Decimal | None
    total_amount: Decimal
    items: list[OrderItemRead]
    created_at: datetime
    updated_at: datetime


class OrderListResponse(BaseModel):
    items: list[OrderRead]
    total: int
    page: int
    page_size: int
    pages: int


class AdminOrderRead(OrderRead):
    user_id: UUID | None


class AdminOrderSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    user_id: UUID | None
    status: OrderStatus
    subtotal_amount: Decimal
    discount_amount: Decimal
    total_amount: Decimal
    created_at: datetime


class AdminOrderPage(BaseModel):
    items: list[AdminOrderSummary]
    total: int
    page: int
    page_size: int
    pages: int


class OrderStatusUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: OrderStatus
