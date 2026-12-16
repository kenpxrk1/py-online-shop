from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select

from app.models.order import Order
from app.models.order_promotion import GrantSource, UserPromotionGrant
from app.models.product import Product
from app.models.user import User, UserRole
from app.security.tokens import create_access_token

ADMIN = "/api/v1/admin/order-promotions"
MINE = "/api/v1/me/order-promotions"
ORDERS = "/api/v1/orders"
CART = "/api/v1/cart"
CONTACT = dict(
    contact_name="Ivan Ivanov",
    contact_email="ivanov@mail.ru",
    contact_phone="+79991234567",
    delivery_address="Moscow",
)
DAY = timedelta(days=1)


def bearer(user_id):
    return {"Authorization": f"Bearer {create_access_token(str(user_id))}"}


@pytest.fixture
async def shop(session_factory):
    async with session_factory() as session:
        admin = User(
            email="markov@mail.ru",
            first_name="Mark",
            last_name="Markov",
            role=UserRole.ADMIN,
            password_hash="unused",
        )
        user = User(
            email="ivanov@mail.ru", first_name="Ivan", last_name="Ivanov", password_hash="unused"
        )
        mouse = Product(
            name="Xiaomi Mouse", slug="xiaomi-mouse", price=Decimal("100"), stock_quantity=10
        )
        session.add_all([admin, user, mouse])
        await session.commit()
        return admin, user, mouse


async def create(client, admin, kind, percent=10, **changes):
    now = datetime.now(UTC)
    payload = dict(
        name="Sale",
        type=kind,
        discount_percent=percent,
        is_active=True,
        starts_at=(now - DAY).isoformat(),
        ends_at=(now + DAY).isoformat(),
    )
    response = await client.post(ADMIN, headers=bearer(admin.id), json=payload | changes)
    assert response.status_code == 201, response.text
    return response.json()


async def fill(client, mouse, headers):
    result = await client.post(CART, headers=headers)
    if not headers:
        headers = {"X-Cart-Token": result.json()["guest_token"]}
    cart = await client.post(
        CART + "/items", headers=headers, json={"product_id": str(mouse.id), "quantity": 1}
    )
    assert cart.json()["subtotal"] == "100.00"
    return headers


async def test_public_code_and_history(client, shop, session_factory):
    admin, user, mouse = shop
    auth = bearer(admin.id)
    code = await create(client, admin, "public", code=" sale10 ")
    assert code["code"] == "SALE10"
    duplicate = {k: v for k, v in code.items() if k not in ("id", "created_at", "updated_at")}
    duplicate["code"] = "Sale10"
    assert (await client.post(ADMIN, headers=auth, json=duplicate)).status_code == 409
    url = f"{ADMIN}/{code['id']}"
    for field in ("type", "code"):
        assert (await client.patch(url, headers=auth, json={field: "personal"})).status_code == 422
    for buyer in (user, admin, user):
        headers = await fill(client, mouse, bearer(buyer.id))
        response = await client.post(
            ORDERS, headers=headers, json=CONTACT | {"promotion_code": " Sale10 "}
        )
        assert response.status_code == 201
        order = response.json()
        assert (order["subtotal_amount"], order["discount_amount"], order["total_amount"]) == (
            "100.00",
            "10.00",
            "90.00",
        )
        assert order["promotion_code_snapshot"] == "SALE10"
        assert order["items"][0]["unit_price"] == "100.00"
    assert (
        await client.patch(url, headers=auth, json={"name": "New sale", "discount_percent": 20})
    ).status_code == 200
    assert (await client.delete(url, headers=auth)).status_code == 204
    history = await client.get(f"{ORDERS}/{order['id']}", headers=headers)
    assert history.json() == order
    async with session_factory() as session:
        saved = await session.get(Order, UUID(order["id"]))
        assert saved.discount_percent_snapshot == Decimal("10")
        assert saved.promotion_name_snapshot == "Sale"
        assert (await session.get(Product, mouse.id)).price == Decimal("100")
    page = await client.get(
        ADMIN, headers=auth, params={"type": "public", "is_active": False, "page_size": 1}
    )
    assert page.json()["total"] == 1 and page.json()["items"][0]["name"] == "New sale"


async def test_personal_and_code_priority(client, shop, session_factory):
    admin, user, mouse = shop
    auth = bearer(admin.id)
    headers = bearer(user.id)
    await create(client, admin, "public", code="SALE10")
    await create(client, admin, "public", code="OFF", is_active=False)
    await create(
        client, admin, "public", code="OLD", ends_at=(datetime.now(UTC) - DAY / 2).isoformat()
    )
    for percent in (15, 20):
        campaign = await create(client, admin, "personal", percent)
        url = f"{ADMIN}/{campaign['id']}/assignments"
        payload = {"user_ids": [str(user.id)]}
        failed = await client.post(
            url, headers=auth, json={"user_ids": [str(user.id), str(uuid4())]}
        )
        assert failed.status_code == 409
        assert (await client.post(url, headers=auth, json=payload)).json() == {
            "assigned": 1,
            "existing": 0,
        }
        assert (await client.post(url, headers=auth, json=payload)).json() == {
            "assigned": 0,
            "existing": 1,
        }
    assert (await client.get(MINE, headers=auth)).json() == []
    await fill(client, mouse, auth)
    assert (await client.post(ORDERS, headers=auth, json=CONTACT)).json()[
        "discount_amount"
    ] == "0.00"
    await fill(client, mouse, headers)
    for code in ("BAD", "OFF", "OLD"):
        assert (
            await client.post(ORDERS, headers=headers, json=CONTACT | {"promotion_code": code})
        ).status_code == 409
    public = await client.post(ORDERS, headers=headers, json=CONTACT | {"promotion_code": "sale10"})
    assert public.json()["total_amount"] == "90.00"
    assert all(row["is_available"] for row in (await client.get(MINE, headers=headers)).json())
    for expected in ("80.00", "85.00", "100.00"):
        await fill(client, mouse, headers)
        order = await client.post(ORDERS, headers=headers, json=CONTACT | {"promotion_code": None})
        assert order.json()["total_amount"] == expected
    assert (await client.delete(f"{url}/{user.id}", headers=auth)).status_code == 409
    assert (await client.post(url, headers=auth, json=payload)).json() == {
        "assigned": 0,
        "existing": 1,
    }
    async with session_factory() as session:
        grants = (await session.scalars(select(UserPromotionGrant))).all()
        assert len(grants) == 2
        assert all(g.assigned_by == admin.id and g.used_at and g.order_id for g in grants)


async def test_inactive_recipient_rejects_entire_batch(client, shop, session_factory):
    admin, user, _ = shop
    async with session_factory() as session:
        inactive = User(
            email="pupkin@mail.ru",
            first_name="Vasya",
            last_name="Pupkin",
            password_hash="unused",
            is_active=False,
        )
        session.add(inactive)
        await session.commit()
    campaign = await create(client, admin, "personal")
    response = await client.post(
        f"{ADMIN}/{campaign['id']}/assignments",
        headers=bearer(admin.id),
        json={"user_ids": [str(user.id), str(inactive.id)]},
    )
    assert response.status_code == 409
    async with session_factory() as session:
        assert await session.scalar(select(UserPromotionGrant.id)) is None


async def test_registration_skips_inactive_and_expired_welcome(client, shop, session_factory):
    admin, _, _ = shop
    await create(client, admin, "welcome", is_active=False)
    await create(client, admin, "welcome", ends_at=(datetime.now(UTC) - DAY / 2).isoformat())
    response = await client.post(
        "/api/v1/auth/register",
        json=dict(
            email="pupkin@mail.ru", first_name="Vasya", last_name="Pupkin", password="password123"
        ),
    )
    assert response.status_code == 201
    async with session_factory() as session:
        assert await session.scalar(select(UserPromotionGrant.id)) is None


async def test_product_promotion_keeps_cart_and_order_prices(client, shop):
    admin, user, mouse = shop
    now = datetime.now(UTC)
    sale = await client.post(
        "/api/v1/promotions",
        headers=bearer(admin.id),
        json={
            "name": "Xiaomi sale",
            "discount_percent": 20,
            "starts_at": (now - DAY).isoformat(),
            "ends_at": (now + DAY).isoformat(),
            "is_active": True,
            "product_ids": [str(mouse.id)],
        },
    )
    assert sale.status_code == 201
    assert (await client.get(f"/api/v1/promotions/{sale.json()['id']}")).status_code == 200
    headers = await fill(client, mouse, bearer(user.id))
    response = await client.post(ORDERS, headers=headers, json=CONTACT)
    assert response.status_code == 201
    order = response.json()
    assert order["items"][0]["unit_price"] == "100.00"
    assert order["subtotal_amount"] == order["total_amount"] == "100.00"
    assert order["discount_amount"] == "0.00"
    assert order["order_promotion_id"] is None


async def test_welcome_registration(client, shop, session_factory):
    admin, user, mouse = shop
    await create(client, admin, "welcome", 5)
    await create(client, admin, "welcome", 10, ends_at=(datetime.now(UTC) + 2 * DAY).isoformat())
    winner = await create(client, admin, "welcome", 10)
    assert (await client.get(MINE, headers=bearer(user.id))).json() == []
    payload = dict(
        email="pupkin@mail.ru", first_name="Vasya", last_name="Pupkin", password="password123"
    )
    response = await client.post("/api/v1/auth/register", json=payload)
    assert response.status_code == 201
    assert (await client.post("/api/v1/auth/register", json=payload)).status_code == 409
    headers = bearer(response.json()["id"])
    async with session_factory() as session:
        grant = (await session.scalars(select(UserPromotionGrant))).one()
        assert grant.source == GrantSource.WELCOME and grant.assigned_by is None
        assert str(grant.promotion_id) == winner["id"]
    await fill(client, mouse, headers)
    assert (await client.post(ORDERS, headers=headers, json=CONTACT)).json()[
        "total_amount"
    ] == "90.00"
    mine = (await client.get(MINE, headers=headers)).json()
    assert len(mine) == 1 and mine[0]["is_used"] and not mine[0]["is_available"]


async def test_revoke_and_guest(client, shop):
    admin, user, mouse = shop
    auth = bearer(admin.id)
    personal = await create(client, admin, "personal")
    url = f"{ADMIN}/{personal['id']}/assignments"
    await client.post(url, headers=auth, json={"user_ids": [str(user.id)]})
    assert (await client.delete(f"{url}/{user.id}", headers=auth)).status_code == 204
    mine = (await client.get(MINE, headers=bearer(user.id))).json()
    assert not mine[0]["is_available"] and not mine[0]["is_used"]
    guest = await fill(client, mouse, {})
    assert (
        await client.post(ORDERS, headers=guest, json=CONTACT | {"promotion_code": "SALE"})
    ).status_code == 401
    assert (await client.post(ORDERS, headers=guest, json=CONTACT)).json()[
        "discount_amount"
    ] == "0.00"


async def test_access(client, shop):
    _, user, _ = shop
    assert (await client.get(MINE)).status_code == 401
    url = f"{ADMIN}/{uuid4()}"
    for headers, status in (({}, 401), (bearer(user.id), 403)):
        for method, path in (
            ("GET", ADMIN),
            ("POST", ADMIN),
            ("PATCH", url),
            ("DELETE", url),
            ("POST", url + "/assignments"),
            ("DELETE", url + "/assignments/" + str(user.id)),
        ):
            assert (await client.request(method, path, headers=headers)).status_code == status
