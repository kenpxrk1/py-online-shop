import pytest
from pydantic import ValidationError

from app.models.order import OrderStatus
from app.schemas.orders import OrderStatusUpdate
from app.services.orders import OrderError, validate_transition


@pytest.mark.parametrize(
    "current,target",
    [
        ("pending", "confirmed"),
        ("confirmed", "processing"),
        ("processing", "shipped"),
        ("shipped", "delivered"),
        ("pending", "cancelled"),
        ("confirmed", "cancelled"),
        ("processing", "cancelled"),
        ("confirmed", "confirmed"),
    ],
)
def test_valid_transition(current, target):
    validate_transition(OrderStatus(current), OrderStatusUpdate(status=target).status)


@pytest.mark.parametrize(
    "current,target",
    [
        ("pending", "delivered"),
        ("shipped", "cancelled"),
        ("confirmed", "pending"),
        ("delivered", "cancelled"),
        ("cancelled", "confirmed"),
    ],
)
def test_invalid_transition(current, target):
    with pytest.raises(OrderError) as error:
        validate_transition(OrderStatus(current), OrderStatus(target))
    assert error.value.status == 409


def test_unknown_status():
    with pytest.raises(ValidationError):
        OrderStatusUpdate(status="unknown")
