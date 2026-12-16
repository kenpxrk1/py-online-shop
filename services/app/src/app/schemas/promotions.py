from datetime import UTC, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Annotated
from uuid import UUID

from pydantic import (
    AfterValidator,
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    ValidationInfo,
    field_validator,
    model_validator,
)


def validate_period(starts_at: datetime, ends_at: datetime) -> None:
    if ends_at <= starts_at:
        raise ValueError("ends_at must be later than starts_at")


def unique_products(product_ids: list[UUID]) -> list[UUID]:
    if len(set(product_ids)) != len(product_ids):
        raise ValueError("Product IDs must not contain duplicates")
    return product_ids


def as_utc(value: datetime) -> datetime:
    return value.astimezone(UTC)


PromotionDate = Annotated[AwareDatetime, AfterValidator(as_utc)]
Name = Annotated[str, Field(min_length=1, max_length=255)]
Description = Annotated[str, Field(max_length=5000)]
Discount = Annotated[Decimal, Field(gt=0, le=100, max_digits=5, decimal_places=2)]
ProductIds = Annotated[list[UUID], Field(min_length=1), AfterValidator(unique_products)]


class PromotionInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class PromotionCreate(PromotionInput):
    name: Name
    description: Description | None = None
    discount_percent: Discount
    starts_at: PromotionDate
    ends_at: PromotionDate
    is_active: bool = False
    product_ids: ProductIds

    @model_validator(mode="after")
    def check_period(self) -> PromotionCreate:
        validate_period(self.starts_at, self.ends_at)
        return self


class PromotionUpdate(PromotionInput):
    name: Name | None = None
    description: Description | None = None
    discount_percent: Discount | None = None
    starts_at: PromotionDate | None = None
    ends_at: PromotionDate | None = None
    is_active: bool | None = None
    product_ids: ProductIds | None = None

    @field_validator("name", "discount_percent", "starts_at", "ends_at", "is_active", "product_ids")
    @classmethod
    def reject_explicit_null(cls, value, info: ValidationInfo):
        if value is None:
            raise ValueError(f"{info.field_name} must not be null")
        return value


class PromotionStatus(StrEnum):
    INACTIVE = "inactive"
    SCHEDULED = "scheduled"
    ACTIVE = "active"
    EXPIRED = "expired"


class PromotionProductRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    slug: str
    price: Decimal
    image_url: str | None


class PromotionAdminProductRead(PromotionProductRead):
    is_active: bool


class PromotionPublicRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    description: str | None
    discount_percent: Decimal
    starts_at: datetime
    ends_at: datetime
    products: list[PromotionProductRead]


class PromotionRead(PromotionPublicRead):
    products: list[PromotionAdminProductRead]
    is_active: bool
    status: PromotionStatus
    created_at: datetime
    updated_at: datetime


class PromotionPage[T](BaseModel):
    items: list[T]
    total: int
    page: int
    page_size: int
    pages: int
