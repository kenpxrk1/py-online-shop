from datetime import datetime
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.models.order import OrderStatus
from app.schemas.auth import EmailPayload


class OrderCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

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
