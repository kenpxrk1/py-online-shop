from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from sqlalchemy import func, select

from app.models.cart import Cart, CartStatus
from app.models.cart_item import CartItem
from app.models.order import Order
from app.models.order_item import OrderItem
from app.models.product import Product
from app.models.user import User, UserRole
from app.security.tokens import create_access_token


@pytest.fixture
def contact():
    return {
        "contact_name": "Ivan Ivanov",
        "contact_email": "ivanov@mail.ru",
        "contact_phone": "+7 (999) 123-45-67",
        "delivery_address": "Moscow, Lenina 10",
    }


async def prepare(client, session_factory, *, guest=False):
    async with session_factory() as session:
        user = User(
            email="ivanov@mail.ru", first_name="Ivan", last_name="Ivanov", password_hash="unused"
        )
        mouse = Product(
            name="Xiaomi Mouse", slug="xiaomi-mouse", price=Decimal("100.00"), stock_quantity=5
        )
        keyboard = Product(
            name="Apple Keyboard", slug="apple-keyboard", price=Decimal("200.00"), stock_quantity=3
        )
        session.add_all([user, mouse, keyboard])
        await session.commit()
        user_id, product_ids = user.id, [mouse.id, keyboard.id]
    headers = {} if guest else {"Authorization": f"Bearer {create_access_token(str(user_id))}"}
    response = await client.post("/api/v1/cart", headers=headers)
    assert response.status_code == 201
    cart_id = UUID(response.json()["id"])
    if guest:
        headers = {"X-Cart-Token": response.json()["guest_token"]}
    for product_id in product_ids:
        assert (
            await client.post(
                "/api/v1/cart/items",
                headers=headers,
                json={"product_id": str(product_id), "quantity": 2},
            )
        ).status_code == 200
    return headers, cart_id, user_id, product_ids


@pytest.mark.parametrize("guest", [False, True])
async def test_checkout_and_snapshots(client, session_factory, contact, guest):
    headers, cart_id, user_id, products = await prepare(client, session_factory, guest=guest)
    async with session_factory() as session:
        mouse = await session.get(Product, products[0])
        mouse.price = Decimal("200.00")
        await session.commit()
    response = await client.post("/api/v1/orders", headers=headers, json=contact)
    assert response.status_code == 201
    data = response.json()
    assert data["total_amount"] == "800.00" and data["status"] == "pending"
    assert {i["product_name"] for i in data["items"]} == {"Xiaomi Mouse", "Apple Keyboard"}
    assert sum(Decimal(i["line_total"]) for i in data["items"]) == Decimal("800.00")
    order_id = UUID(data["id"])
    async with session_factory() as session:
        order = await session.get(Order, order_id)
        assert order.user_id == (None if guest else user_id)
        assert (await session.get(Cart, cart_id)).status == CartStatus.CONVERTED
        assert (
            await session.scalar(
                select(func.count()).select_from(CartItem).where(CartItem.cart_id == cart_id)
            )
            == 0
        )
        assert (await session.get(Product, products[0])).stock_quantity == 3
        assert (await session.get(Product, products[1])).stock_quantity == 1
        mouse = await session.get(Product, products[0])
        mouse.name, mouse.price = "Huawei Mouse", Decimal("300.00")
        await session.commit()
    assert (await client.post("/api/v1/orders", headers=headers, json=contact)).status_code in (
        404,
        409,
    )
    if guest:
        assert (await client.get(f"/api/v1/orders/{order_id}", headers=headers)).status_code == 401
        assert (await client.get("/api/v1/orders", headers=headers)).status_code == 401
    else:
        detail = await client.get(f"/api/v1/orders/{order_id}", headers=headers)
        assert detail.json() == data
        # Historical values survive losing the catalog reference too.
        async with session_factory() as session:
            item = await session.scalar(
                select(OrderItem).where(
                    OrderItem.order_id == order_id, OrderItem.product_id == products[0]
                )
            )
            item.product_id = None
            await session.commit()
        detail = (await client.get(f"/api/v1/orders/{order_id}", headers=headers)).json()
        assert any(
            i["product_id"] is None and i["product_name"] == "Xiaomi Mouse" for i in detail["items"]
        )


@pytest.mark.parametrize("change", ["inactive", "stock", "overflow"])
async def test_product_conflict_is_atomic(client, session_factory, contact, change):
    headers, cart_id, _, products = await prepare(client, session_factory)
    async with session_factory() as session:
        product = await session.get(Product, products[1])
        if change == "inactive":
            product.is_active = False
        elif change == "stock":
            product.stock_quantity = 1
        else:
            product.price = Decimal("9999999999.99")
        await session.commit()
    assert (await client.post("/api/v1/orders", headers=headers, json=contact)).status_code == 409
    async with session_factory() as session:
        assert await session.scalar(select(func.count()).select_from(Order)) == 0
        assert await session.scalar(select(func.count()).select_from(OrderItem)) == 0
        assert (await session.get(Product, products[0])).stock_quantity == 5
        assert (await session.get(Cart, cart_id)).status == CartStatus.ACTIVE
        assert await session.scalar(select(func.count()).select_from(CartItem)) == 2


@pytest.mark.parametrize("state,expected", [("empty", 409), ("expired", 410), ("converted", 409)])
async def test_cart_state(client, session_factory, contact, state, expected):
    headers, cart_id, _, _ = await prepare(client, session_factory, guest=True)
    if state == "empty":
        await client.delete("/api/v1/cart", headers=headers)
    else:
        async with session_factory() as session:
            cart = await session.get(Cart, cart_id)
            if state == "expired":
                cart.expires_at = datetime.now(UTC) - timedelta(seconds=1)
            else:
                cart.status = CartStatus.CONVERTED
            await session.commit()
    assert (
        await client.post("/api/v1/orders", headers=headers, json=contact)
    ).status_code == expected


@pytest.mark.parametrize(
    "headers,expected",
    [
        ({}, 401),
        ({"X-Cart-Token": "wrong"}, 404),
        ({"Authorization": "Bearer wrong", "X-Cart-Token": "wrong"}, 401),
    ],
)
async def test_checkout_credentials(client, contact, headers, expected):
    assert (
        await client.post("/api/v1/orders", headers=headers, json=contact)
    ).status_code == expected


@pytest.mark.parametrize(
    "field,value",
    [
        ("contact_name", ""),
        ("contact_name", "   "),
        ("contact_name", "a" * 201),
        ("contact_email", "wrong"),
        ("contact_email", "a" * 256),
        ("contact_phone", ""),
        ("contact_phone", "1" * 31),
        ("delivery_address", " "),
        ("delivery_address", "a" * 2001),
        ("user_id", str(uuid4())),
        ("cart_id", str(uuid4())),
        ("total_amount", "0.00"),
        ("status", "delivered"),
        ("unit_price", "0.00"),
        ("line_total", "0.00"),
        ("product_name", "Apple"),
    ],
)
async def test_checkout_validation(client, contact, field, value):
    contact[field] = value
    assert (await client.post("/api/v1/orders", json=contact)).status_code == 422


async def test_contact_name_required(client, contact):
    del contact["contact_name"]
    assert (await client.post("/api/v1/orders", json=contact)).status_code == 422


async def test_history_and_ownership(client, session_factory, contact):
    headers, _, user_id, products = await prepare(client, session_factory)
    assert (await client.get("/api/v1/orders", headers=headers)).json()["total"] == 0
    first = (await client.post("/api/v1/orders", headers=headers, json=contact)).json()
    await client.post("/api/v1/cart", headers=headers)
    await client.post(
        "/api/v1/cart/items", headers=headers, json={"product_id": str(products[0]), "quantity": 1}
    )
    second = (await client.post("/api/v1/orders", headers=headers, json=contact)).json()
    async with session_factory() as session:
        first_order = await session.get(Order, UUID(first["id"]))
        first_order.created_at = datetime.now(UTC) - timedelta(days=1)
        other = User(
            email="pupkin@mail.ru", first_name="Vasya", last_name="Pupkin", password_hash="unused"
        )
        session.add(other)
        await session.commit()
        other_id = other.id
    page = (await client.get("/api/v1/orders?page_size=1", headers=headers)).json()
    assert (page["total"], page["pages"], page["page"]) == (2, 2, 1)
    assert page["items"][0]["id"] == second["id"]
    assert (await client.get("/api/v1/orders?page_size=1&page=2", headers=headers)).json()["items"][
        0
    ]["id"] == first["id"]
    assert (await client.get("/api/v1/orders?page=3&page_size=1", headers=headers)).json()[
        "items"
    ] == []
    other_headers = {"Authorization": f"Bearer {create_access_token(str(other_id))}"}
    assert (await client.get("/api/v1/orders", headers=other_headers)).json()["total"] == 0
    assert (
        await client.get(f"/api/v1/orders/{first['id']}", headers=other_headers)
    ).status_code == 404
    assert (await client.get(f"/api/v1/orders/{uuid4()}", headers=headers)).status_code == 404
    assert (
        await client.post("/api/v1/orders", headers=other_headers, json=contact)
    ).status_code == 404
    for query in ["page=0", "page_size=0", "page_size=101"]:
        assert (await client.get(f"/api/v1/orders?{query}", headers=headers)).status_code == 422


async def test_orders_openapi(client):
    paths = (await client.get("/openapi.json")).json()["paths"]
    assert {"get", "post"} <= paths["/api/v1/orders"].keys()
    assert "get" in paths["/api/v1/orders/{order_id}"]


async def test_bearer_takes_precedence(client, session_factory, contact):
    guest_headers, guest_id, user_id, products = await prepare(client, session_factory, guest=True)
    assert (
        await client.post(
            "/api/v1/orders",
            headers=guest_headers | {"Authorization": "Bearer wrong"},
            json=contact,
        )
    ).status_code == 401
    auth = {"Authorization": f"Bearer {create_access_token(str(user_id))}"}
    await client.post("/api/v1/cart", headers=auth)
    await client.post(
        "/api/v1/cart/items", headers=auth, json={"product_id": str(products[0]), "quantity": 1}
    )
    response = await client.post("/api/v1/orders", headers=auth | guest_headers, json=contact)
    assert response.status_code == 201
    assert len(response.json()["items"]) == 1
    assert response.json()["total_amount"] == "100.00"
    async with session_factory() as session:
        assert (await session.get(Cart, guest_id)).status == CartStatus.ACTIVE
        order = await session.get(Order, UUID(response.json()["id"]))
        assert order.user_id == user_id


async def test_admin_orders(client, session_factory, contact):
    guest, _, user_id, _ = await prepare(client, session_factory, guest=True)
    order = (await client.post("/api/v1/orders", headers=guest, json=contact)).json()
    async with session_factory() as session:
        admin = User(
            email="markov@mail.ru",
            first_name="Mark",
            last_name="Markov",
            role=UserRole.ADMIN,
            password_hash="unused",
        )
        session.add(admin)
        await session.commit()
    auth = {"Authorization": f"Bearer {create_access_token(str(admin.id))}"}
    user = {"Authorization": f"Bearer {create_access_token(str(user_id))}"}
    url = "/api/v1/admin/orders"
    detail = f"{url}/{order['id']}"
    status = f"{detail}/status"
    confirm = {"status": "confirmed"}
    for headers, code in [({}, 401), (user, 403)]:
        assert (await client.get(url, headers=headers)).status_code == code
        assert (await client.get(detail, headers=headers)).status_code == code
        assert (await client.patch(status, headers=headers, json=confirm)).status_code == code
    page = (await client.get(url, headers=auth)).json()
    assert page["total"] == 1 and page["items"][0]["user_id"] is None
    assert (await client.get(url, headers=auth, params={"page": 2})).json()["items"] == []
    assert (await client.get(url, headers=auth, params={"page_size": 101})).status_code == 422
    assert (await client.get(url, headers=auth, params={"user_id": str(user_id)})).json()[
        "total"
    ] == 0
    assert (await client.get(detail, headers=auth)).json() == order | {"user_id": None}
    missing = f"{url}/{uuid4()}"
    assert (await client.get(missing, headers=auth)).status_code == 404
    assert (await client.patch(missing + "/status", headers=auth, json=confirm)).status_code == 404
    for payload in [{"status": "bad"}, confirm | {"total_amount": "0"}]:
        assert (await client.patch(status, headers=auth, json=payload)).status_code == 422
    assert (await client.patch(status, headers=auth, json={"status": "shipped"})).status_code == 409
    updated = (await client.patch(status, headers=auth, json=confirm)).json()
    assert updated == order | confirm | {"updated_at": updated["updated_at"], "user_id": None}
    assert (await client.get(url, headers=auth, params={"status": "pending"})).json()["total"] == 0
