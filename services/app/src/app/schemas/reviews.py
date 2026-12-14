from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class ReviewSort(StrEnum):
    CREATED_DESC = "created_desc"
    CREATED_ASC = "created_asc"
    RATING_DESC = "rating_desc"
    RATING_ASC = "rating_asc"


class ReviewCreate(BaseModel):
    rating: int = Field(ge=1, le=5)
    text: str | None = Field(default=None, max_length=5000)

    @field_validator("text")
    @classmethod
    def normalize_text(cls, value: str | None) -> str | None:
        if value is None:
            return None

        normalized = value.strip()
        return normalized or None

    @field_validator("rating")
    @classmethod
    def validate_rating(cls, value: int | None) -> int | None:
        if value is None:
            raise ValueError("Rating cannot be null")
        return value


class ReviewUpdate(BaseModel):
    rating: int | None = Field(default=None, ge=1, le=5)
    text: str | None = Field(default=None, max_length=5000)

    @field_validator("text")
    @classmethod
    def normalize_text(cls, value: str | None) -> str | None:
        if value is None:
            return None

        normalized = value.strip()
        return normalized or None

    @field_validator("rating")
    @classmethod
    def validate_rating(cls, value: int | None) -> int | None:
        if value is None:
            raise ValueError("Rating cannot be null")
        return value

    @model_validator(mode="after")
    def validate_at_least_one_field(self) -> ReviewUpdate:
        if not self.model_fields_set:
            raise ValueError("At least one field must be provided")
        return self


class ReviewRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    user_id: UUID
    product_id: UUID
    rating: int
    text: str | None
    created_at: datetime
    updated_at: datetime


class ReviewListQuery(BaseModel):
    page: int = Field(default=1, ge=1)
    page_size: int = Field(default=10, ge=1, le=100)
    sort: ReviewSort = ReviewSort.CREATED_DESC


class PaginatedReviews(BaseModel):
    items: list[ReviewRead]
    total: int
    page: int
    page_size: int
    pages: int
    average_rating: Decimal | None
    rating_count: int
