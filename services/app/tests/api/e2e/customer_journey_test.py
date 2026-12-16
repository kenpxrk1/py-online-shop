from datetime import UTC, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from uuid import UUID

import pytest
from sqlalchemy import select

from app.models.cart import Cart, CartStatus
from app.models.order_promotion import GrantSource, UserPromotionGrant
from app.models.product import Product
from app.models.product_view import ProductView
from app.models.user import User, UserRole
from app.security.passwords import hash_password, verify_password

ADMIN = "/api/v1/admin/orders"
ORDERS = "/api/v1/orders"
CAMPAIGNS = "/api/v1/admin/order-promotions"
DISCOUNTS = "/api/v1/me/order-promotions"
VIEWS = "/api/v1/me/product-views"
CART = "/api/v1/cart"
CONTACT = dict(
    contact_name="Иван Ivanov",
    contact_email="ivan@example.com",
    contact_phone="+79001001122",
    delivery_address="Moscow",
)
PASSWORD = "coffee123"


@pytest.fixture
def session_factory(committed_sessions):
    return committed_sessions


async def login(client, email):
    response = await client.post("/api/v1/auth/login", json={"email": email, "password": PASSWORD})
    assert response.status_code == 200
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


async def create_campaign(client, admin, kind, percent, **extra):
    now = datetime.now(UTC)
    response = await client.post(
        CAMPAIGNS,
        headers=admin,
        json={
            "name": kind.title(),
            "type": kind,
            "discount_percent": percent,
            "is_active": True,
            "starts_at": (now - timedelta(days=1)).isoformat(),
            "ends_at": (now + timedelta(days=1)).isoformat(),
            **extra,
        },
    )
    assert response.status_code == 201, response.text
    return response.json()


async def fill_cart(client, product_id, price, headers=None):
    response = await client.post(CART, headers=headers)
    assert response.status_code == 201, response.text
    if headers is None:
        headers = {"X-Cart-Token": response.json()["guest_token"]}
    added = await client.post(
        CART + "/items", headers=headers, json={"product_id": product_id, "quantity": 2}
    )
    assert added.status_code == 200
    cart = (await client.get(CART, headers=headers)).json()
    (item,) = cart["items"]
    assert item["product"]["id"] == product_id and item["quantity"] == 2
    assert Decimal(item["unit_price"]) == price
    assert Decimal(cart["subtotal"]) == Decimal(item["line_total"]) == price * 2
    return headers, UUID(cart["id"])


async def checkout(client, headers, price, campaign=None):
    payload = CONTACT.copy()
    if campaign and campaign["code"]:
        payload["promotion_code"] = campaign["code"]
    response = await client.post(ORDERS, headers=headers, json=payload)
    assert response.status_code == 201, response.text
    order = response.json()
    subtotal = Decimal(order["subtotal_amount"])
    discount = Decimal(order["discount_amount"])
    assert subtotal == price * 2
    assert 0 <= discount <= subtotal
    assert Decimal(order["total_amount"]) == subtotal - discount
    if campaign:
        percent = Decimal(campaign["discount_percent"])
        assert discount == (subtotal * percent / 100).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
        assert order["order_promotion_id"] == campaign["id"]
        assert order["promotion_name_snapshot"] == campaign["name"]
        assert order["promotion_code_snapshot"] == campaign["code"]
        assert Decimal(order["discount_percent_snapshot"]) == percent
    else:
        assert discount == 0 and order["order_promotion_id"] is None
    return order


async def test_full_customer_journey(client, session_factory):
    async with session_factory.begin() as session:
        session.add(
            User(
                email="maria@example.com",
                first_name="Maria",
                last_name="Petrova",
                role=UserRole.ADMIN,
                password_hash=hash_password(PASSWORD),
            )
        )
    admin = await login(client, "maria@example.com")
    product = await client.post(
        "/api/v1/products",
        headers=admin,
        json={"name": "Coffee", "slug": "coffee", "price": "100", "stock_quantity": 20},
    )
    assert product.status_code == 201, product.text
    pid = product.json()["id"]
    async with session_factory() as session:
        price = (await session.get(Product, UUID(pid))).price
    welcome = await create_campaign(client, admin, "welcome", 5)
    personal = await create_campaign(client, admin, "personal", 15)
    public = await create_campaign(client, admin, "public", 10, code="SALE10")

    registration = await client.post(
        "/api/v1/auth/register",
        json={
            "email": CONTACT["contact_email"],
            "password": PASSWORD,
            "first_name": "Иван",
            "last_name": "Петров",
        },
    )
    assert registration.status_code == 201
    uid = registration.json()["id"]
    async with session_factory() as session:
        customer = await session.get(User, UUID(uid))
        assert customer.password_hash != PASSWORD and verify_password(
            PASSWORD, customer.password_hash
        )
        grant = (await session.scalars(select(UserPromotionGrant))).one()
        assert grant.user_id == customer.id and grant.source == GrantSource.WELCOME
        assert str(grant.promotion_id) == welcome["id"]
    user = await login(client, CONTACT["contact_email"])

    url = f"/api/v1/products/{pid}"
    for attempt in range(2):
        response = await client.get(url, headers=user)
        assert response.status_code == 200 and response.json()["id"] == pid
        async with session_factory() as session:
            view = (await session.scalars(select(ProductView))).one()
            assert view.user_id == customer.id and str(view.product_id) == pid
            if attempt == 0:
                first_view = view
    assert view.id == first_view.id and view.viewed_at > first_view.viewed_at
    history = (await client.get(VIEWS, headers=user)).json()
    assert history["page"] == history["total"] == history["pages"] == 1
    assert history["page_size"] == 20 and history["items"][0]["product_id"] == pid

    assigned = await client.post(
        f"{CAMPAIGNS}/{personal['id']}/assignments", headers=admin, json={"user_ids": [uid]}
    )
    assert assigned.json() == {"assigned": 1, "existing": 0}
    grants = (await client.get(DISCOUNTS, headers=user)).json()
    assert {g["type"]: Decimal(g["discount_percent"]) for g in grants if g["is_available"]} == {
        "personal": 15,
        "welcome": 5,
    }

    orders = []
    for campaign in (personal, welcome, public):
        _, cart_id = await fill_cart(client, pid, price, user)
        order = await checkout(client, user, price, campaign)
        orders.append(order)
        async with session_factory() as session:
            assert (await session.get(Cart, cart_id)).status == CartStatus.CONVERTED
            grants = {
                str(g.promotion_id): g for g in await session.scalars(select(UserPromotionGrant))
            }
            assert set(grants) == {personal["id"], welcome["id"]}
            if campaign != public:
                used = grants[campaign["id"]]
                assert used.used_at and str(used.order_id) == order["id"]
        discounts = (await client.get(DISCOUNTS, headers=user)).json()
        available = [g["type"] for g in discounts if g["is_available"]]
        assert available == (["welcome"] if campaign == personal else [])

    assert (await client.delete(f"{CAMPAIGNS}/{personal['id']}", headers=admin)).status_code == 204
    history = (await client.get(ORDERS, headers=user)).json()
    assert history["items"] == orders[::-1] and history["total"] == 3 and history["pages"] == 1
    for order in orders:
        assert (await client.get(f"{ORDERS}/{order['id']}", headers=user)).json() == order

    for params in ({}, {"user_id": uid}, {"status": "pending"}):
        page = (await client.get(ADMIN, headers=admin, params=params)).json()
        assert page["total"] == 3 and all(item["user_id"] == uid for item in page["items"])
    first = orders[0]
    detail = f"{ADMIN}/{first['id']}"
    assert (await client.get(detail, headers=admin)).json() == first | {"user_id": uid}
    status = {"status": "confirmed"}
    assert (await client.patch(detail + "/status", headers=admin, json=status)).status_code == 200
    buyer_url = f"{ORDERS}/{first['id']}"
    updated = (await client.get(buyer_url, headers=user)).json()
    assert updated == first | status | {"updated_at": updated["updated_at"]}

    guest, _ = await fill_cart(client, pid, price)
    guest_order = await checkout(client, guest, price)
    guest_url = f"{ADMIN}/{guest_order['id']}"
    assert (await client.get(guest_url, headers=admin)).json() == guest_order | {"user_id": None}
    guest, cart_id = await fill_cart(client, pid, price)
    denied = await client.post(ORDERS, headers=guest, json=CONTACT | {"promotion_code": "SALE10"})
    assert denied.status_code == 401
    assert (await client.get(CART, headers=guest)).json()["id"] == str(cart_id)
    await checkout(client, guest, price)

    assert (await client.get(ADMIN, headers=user)).status_code == 403
    assert (await client.patch(detail + "/status", headers=user, json=status)).status_code == 403
    assert (await client.get(VIEWS, headers=admin, params={"user_id": uid})).json()["total"] == 0
    assert (await client.get(buyer_url, headers=admin)).status_code == 404
    assert (
        await client.get(ORDERS, headers={"Authorization": "Bearer invalid"})
    ).status_code == 401
    await fill_cart(client, pid, price, user)
    await checkout(client, user, price, public)
