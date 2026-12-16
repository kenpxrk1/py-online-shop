import pytest
from pydantic import ValidationError

from app.schemas.orders import OrderCreate


def test_contacts_are_normalized():
    payload = OrderCreate(
        contact_name=" Ivan Ivanov ",
        contact_email=" IVANOV@mail.ru ",
        contact_phone=" +7 999 1234567 ",
        delivery_address=" Moscow, Lenina 10 ",
    )
    assert payload.contact_name == "Ivan Ivanov"
    assert payload.contact_email == "ivanov@mail.ru"
    assert payload.contact_phone == "+7 999 1234567"
    assert payload.delivery_address == "Moscow, Lenina 10"


@pytest.mark.parametrize(
    "field", ["contact_name", "contact_email", "contact_phone", "delivery_address"]
)
def test_null_contacts_are_rejected(field):
    payload = dict(
        contact_name="Ivan Ivanov",
        contact_email="ivanov@mail.ru",
        contact_phone="+79991234567",
        delivery_address="Moscow, Lenina 10",
    )
    payload[field] = None
    with pytest.raises(ValidationError):
        OrderCreate(**payload)
