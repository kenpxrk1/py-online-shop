from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.models.promotion import Promotion
from app.schemas.promotions import PromotionCreate, PromotionUpdate
from app.services.promotions import promotion_status

START = datetime(2026, 12, 15, tzinfo=UTC)
END = START + timedelta(days=1)


@pytest.fixture
def payload():
    return {
        "name": "  Headphones sale  ",
        "discount_percent": "15.50",
        "starts_at": START,
        "ends_at": END,
        "product_ids": [uuid4()],
    }


def test_defaults_and_utc(payload):
    payload["starts_at"] = "2026-12-15T03:00:00+03:00"
    promotion = PromotionCreate(**payload)
    assert promotion.name == "Headphones sale"
    assert promotion.starts_at == START
    assert promotion.starts_at.tzinfo is UTC
    assert not promotion.is_active


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("name", " "),
        ("name", "a" * 256),
        ("discount_percent", "0"),
        ("discount_percent", "-10"),
        ("discount_percent", "100.01"),
        ("discount_percent", "15.501"),
        ("discount_percent", "NaN"),
        ("starts_at", datetime(2026, 12, 15)),
        ("ends_at", START),
        ("ends_at", START - timedelta(days=1)),
        ("product_ids", []),
        ("product_ids", ["not-a-uuid"]),
    ],
)
def test_create_validation(payload, field, value):
    with pytest.raises(ValidationError):
        PromotionCreate(**(payload | {field: value}))


def test_duplicate_product_ids(payload):
    payload["product_ids"] *= 2
    with pytest.raises(ValidationError, match="duplicates"):
        PromotionCreate(**payload)


@pytest.mark.parametrize(
    "field", ["name", "discount_percent", "starts_at", "ends_at", "is_active", "product_ids"]
)
def test_patch_rejects_explicit_null(field):
    with pytest.raises(ValidationError, match="must not be null"):
        PromotionUpdate(**{field: None})


def test_patch_distinguishes_omitted_fields_from_null_description():
    assert PromotionUpdate().model_dump(exclude_unset=True) == {}
    assert PromotionUpdate(description=None).model_dump(exclude_unset=True) == {"description": None}


@pytest.mark.parametrize(
    ("is_active", "now", "status"),
    [
        (True, START - timedelta(seconds=1), "scheduled"),
        (True, START, "active"),
        (True, START + timedelta(hours=1), "active"),
        (True, END, "expired"),
        (True, END + timedelta(seconds=1), "expired"),
        (False, START, "inactive"),
    ],
)
def test_promotion_status(is_active, now, status):
    promotion = Promotion(is_active=is_active, starts_at=START, ends_at=END)
    assert promotion_status(promotion, now) == status
