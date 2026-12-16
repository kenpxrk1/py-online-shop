from datetime import datetime
from decimal import Decimal
from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, model_validator

from app.models.order_promotion import PromotionType
from app.schemas.promotions import Discount, Name, PromotionDate, validate_period


def normalize_code(value: object) -> object:
    return value.strip().upper() if isinstance(value, str) else value


PromotionCode = Annotated[str, Field(min_length=1, max_length=32), BeforeValidator(normalize_code)]


class OrderPromotionCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    name: Name
    code: PromotionCode | None = None
    discount_percent: Discount
    type: PromotionType
    starts_at: PromotionDate
    ends_at: PromotionDate
    is_active: bool = False

    @model_validator(mode="after")
    def check_fields(self) -> OrderPromotionCreate:
        validate_period(self.starts_at, self.ends_at)
        if (self.type == PromotionType.PUBLIC) != (self.code is not None):
            raise ValueError("A code is required only for public promotions")
        return self


class OrderPromotionUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    name: Name | None = None
    discount_percent: Discount | None = None
    starts_at: PromotionDate | None = None
    ends_at: PromotionDate | None = None
    is_active: bool | None = None

    @model_validator(mode="after")
    def check_fields(self) -> OrderPromotionUpdate:
        if any(getattr(self, field) is None for field in self.model_fields_set):
            raise ValueError("Fields cannot be null")
        return self


class OrderPromotionRead(OrderPromotionCreate):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    created_at: datetime
    updated_at: datetime


class Assignments(BaseModel):
    model_config = ConfigDict(extra="forbid")
    user_ids: list[UUID] = Field(min_length=1)


class AssignmentResult(BaseModel):
    assigned: int
    existing: int


class MyPromotion(BaseModel):
    promotion_id: UUID
    name: str
    type: PromotionType
    discount_percent: Decimal
    starts_at: datetime
    ends_at: datetime
    is_available: bool
    is_used: bool
