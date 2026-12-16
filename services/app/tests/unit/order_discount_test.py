from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.models.order_promotion import OrderPromotion, UserPromotionGrant
from app.schemas.order_promotions import OrderPromotionCreate
from app.services.order_promotions import available, best_grant, discount_amount

NOW = datetime(2026, 12, 16, tzinfo=UTC)
DAY = timedelta(days=1)


def campaign(**changes):
    values = dict(
        name="Sale",
        code=" sale10 ",
        type="public",
        starts_at=NOW,
        ends_at=NOW + DAY,
        discount_percent="10.00",
    )
    return OrderPromotionCreate(**(values | changes))


def test_normalized_code():
    assert campaign().code == "SALE10"


@pytest.mark.parametrize(
    "changes",
    [
        {"code": None},
        {"code": " "},
        {"code": "a" * 33},
        {"type": "personal"},
        {"type": "welcome"},
        {"discount_percent": 0},
        {"discount_percent": "100.01"},
        {"discount_percent": "10.001"},
        {"ends_at": NOW},
        {"starts_at": NOW.replace(tzinfo=None)},
    ],
)
def test_bad_campaign(changes):
    with pytest.raises(ValidationError):
        campaign(**changes)


@pytest.mark.parametrize(
    ("amount", "percent", "expected"),
    [
        ("100", "15.50", "15.50"),
        ("1.05", "10", "0.11"),
        ("0.01", "50", "0.01"),
        ("200", "100", "200.00"),
    ],
)
def test_half_up(amount, percent, expected):
    assert discount_amount(Decimal(amount), Decimal(percent)) == Decimal(expected)


def test_period_and_best_grant():
    def pair(percent, days):
        return OrderPromotion(
            id=uuid4(),
            starts_at=NOW,
            ends_at=NOW + DAY * days,
            is_active=True,
            discount_percent=Decimal(percent),
        ), UserPromotionGrant()

    winner = pair(20, 1)
    assert available(winner[0], NOW)
    assert not available(winner[0], NOW + DAY)
    assert not available(winner[0], NOW - DAY)
    used = pair(50, 1)
    used[1].used_at = NOW
    revoked = pair(30, 1)
    revoked[1].revoked_at = NOW
    assert best_grant([used, revoked, pair(10, 1), pair(20, 2), winner], NOW) == winner
