from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, ValidationInfo, field_validator, model_validator


class CatalogInput(BaseModel):
    model_config = ConfigDict(extra="forbid")


def _validate_slug(value: str) -> str:
    normalized = value.strip().lower()
    if not normalized:
        raise ValueError("Slug must not be blank")
    if not all(
        character.islower() or character.isdigit() or character == "-" for character in normalized
    ):
        raise ValueError("Slug may contain only lowercase letters, digits, and hyphens")
    if normalized.startswith("-") or normalized.endswith("-") or "--" in normalized:
        raise ValueError("Slug must use single hyphens between words")
    return normalized


class CategoryCreate(CatalogInput):
    name: str = Field(min_length=1, max_length=100)
    slug: str = Field(min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=5000)

    @field_validator("name")
    @classmethod
    def strip_name(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("Name must not be blank")
        return normalized

    @field_validator("slug")
    @classmethod
    def validate_slug(cls, value: str) -> str:
        return _validate_slug(value)


def _reject_null_field(value: object, info: ValidationInfo) -> object:
    if value is None:
        raise ValueError(f"{info.field_name} cannot be null")
    return value


class CategoryUpdate(CatalogInput):
    name: str | None = Field(default=None, min_length=1, max_length=100)
    slug: str | None = Field(default=None, min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=5000)

    _reject_null = field_validator("name", "slug", mode="before")(_reject_null_field)

    @field_validator("name")
    @classmethod
    def strip_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = value.strip()
        if not normalized:
            raise ValueError("Name must not be blank")
        return normalized

    @field_validator("slug")
    @classmethod
    def validate_slug(cls, value: str | None) -> str | None:
        return _validate_slug(value) if value is not None else None


class CategoryRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    slug: str
    description: str | None


class ProductCreate(CatalogInput):
    name: str = Field(min_length=1, max_length=255)
    slug: str = Field(min_length=1, max_length=255)
    description: str | None = Field(default=None, max_length=10000)
    price: Decimal = Field(ge=0, max_digits=12, decimal_places=2)
    stock_quantity: int = Field(default=0, ge=0)
    image_url: str | None = Field(default=None, max_length=2048)
    category_ids: list[UUID] = Field(default_factory=list)

    @field_validator("name")
    @classmethod
    def strip_name(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("Name must not be blank")
        return normalized

    @field_validator("slug")
    @classmethod
    def validate_slug(cls, value: str) -> str:
        return _validate_slug(value)

    @field_validator("image_url")
    @classmethod
    def strip_image_url(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = value.strip()
        if not normalized:
            raise ValueError("Image URL must not be blank")
        return normalized

    @field_validator("category_ids")
    @classmethod
    def category_ids_are_unique(cls, value: list[UUID]) -> list[UUID]:
        if len(value) != len(set(value)):
            raise ValueError("Category IDs must not contain duplicates")
        return value


class ProductUpdate(CatalogInput):
    name: str | None = Field(default=None, min_length=1, max_length=255)
    slug: str | None = Field(default=None, min_length=1, max_length=255)
    description: str | None = Field(default=None, max_length=10000)
    price: Decimal | None = Field(default=None, ge=0, max_digits=12, decimal_places=2)
    stock_quantity: int | None = Field(default=None, ge=0)
    image_url: str | None = Field(default=None, max_length=2048)
    category_ids: list[UUID] | None = None

    _reject_null = field_validator("name", "slug", "price", "stock_quantity", mode="before")(
        _reject_null_field
    )

    @field_validator("name")
    @classmethod
    def strip_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = value.strip()
        if not normalized:
            raise ValueError("Name must not be blank")
        return normalized

    @field_validator("slug")
    @classmethod
    def validate_slug(cls, value: str | None) -> str | None:
        return _validate_slug(value) if value is not None else None

    @field_validator("image_url")
    @classmethod
    def strip_image_url(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = value.strip()
        if not normalized:
            raise ValueError("Image URL must not be blank")
        return normalized

    @field_validator("category_ids")
    @classmethod
    def category_ids_are_unique(cls, value: list[UUID] | None) -> list[UUID] | None:
        if value is not None and len(value) != len(set(value)):
            raise ValueError("Category IDs must not contain duplicates")
        return value


class ProductRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    slug: str
    description: str | None
    price: Decimal
    stock_quantity: int
    image_url: str | None
    categories: list[CategoryRead]
    rating: Decimal | None
    created_at: datetime
    updated_at: datetime


class ProductSort(StrEnum):
    CREATED_DESC = "created_desc"
    PRICE_ASC = "price_asc"
    PRICE_DESC = "price_desc"
    RATING_DESC = "rating_desc"


class ProductListQuery(BaseModel):
    category_id: UUID | None = None
    min_price: Decimal | None = Field(default=None, ge=0, max_digits=12, decimal_places=2)
    max_price: Decimal | None = Field(default=None, ge=0, max_digits=12, decimal_places=2)
    min_rating: Decimal | None = Field(default=None, ge=1, le=5, max_digits=3, decimal_places=2)
    sort: ProductSort = ProductSort.CREATED_DESC
    page: int = Field(default=1, ge=1)
    page_size: int = Field(default=20, ge=1, le=100)

    @model_validator(mode="after")
    def validate_price_range(self) -> ProductListQuery:
        if (
            self.min_price is not None
            and self.max_price is not None
            and self.min_price > self.max_price
        ):
            raise ValueError("min_price must not be greater than max_price")
        return self


class PaginatedProducts(BaseModel):
    items: list[ProductRead]
    total: int
    page: int
    page_size: int
    pages: int


class ProductViewRead(BaseModel):
    product_id: UUID
    viewed_at: datetime
    product: ProductRead


class ProductViewPage(BaseModel):
    items: list[ProductViewRead]
    total: int
    page: int
    page_size: int
    pages: int
