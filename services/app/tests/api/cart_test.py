from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import select

from app.models.cart import Cart, CartStatus
from app.models.product import Product
from app.models.user import User
from app.security.tokens import create_access_token
from app.services.cart import hash_guest_token


async def seed(session_factory):
    async with session_factory() as session:
        product = Product(
            name="Xiaomi Mouse",
            slug="xiaomi-mouse",
            price=Decimal("100.00"),
            stock_quantity=5,
        )
        user = User(
            email="ivanov@mail.ru",
            password_hash="unused",
            first_name="Ivan",
            last_name="Ivanov",
        )
        session.add_all([product, user])
        await session.commit()
        return str(product.id), user.id


async def guest(client):
    response = await client.post("/api/v1/cart")
    assert response.status_code == 201
    return {"X-Cart-Token": response.json()["guest_token"]}, response.json()


async def test_guest_lifecycle(client, session_factory):
    product, _ = await seed(session_factory)
    headers, cart = await guest(client)
    assert cart["subtotal"] == "0.00"
    async with session_factory() as session:
        stored = await session.scalar(select(Cart))
        assert stored.guest_token_hash == hash_guest_token(headers["X-Cart-Token"])
        assert stored.guest_token_hash != headers["X-Cart-Token"]
    assert (await client.post("/api/v1/cart", headers=headers)).status_code == 200
    for quantity in [1, 2]:
        response = await client.post(
            "/api/v1/cart/items",
            headers=headers,
            json={"product_id": product, "quantity": quantity},
        )
        assert response.status_code == 200
    data = response.json()
    assert data["items_count"] == 3 and data["subtotal"] == "300.00"
    item = data["items"][0]["id"]
    assert len(data["items"]) == 1
    assert "guest_token" not in data
    assert (
        await client.patch(f"/api/v1/cart/items/{item}", headers=headers, json={"quantity": 6})
    ).status_code == 409
    assert (
        await client.patch(f"/api/v1/cart/items/{item}", headers=headers, json={"quantity": 2})
    ).json()["items_count"] == 2
    async with session_factory() as session:
        p = await session.scalar(select(Product))
        p.price = Decimal("200.00")
        p.is_active = False
        await session.commit()
    data = (await client.get("/api/v1/cart", headers=headers)).json()
    assert data["subtotal"] == "400.00" and not data["items"][0]["is_available"]
    assert (await client.delete(f"/api/v1/cart/items/{item}", headers=headers)).status_code == 204
    assert (await client.delete(f"/api/v1/cart/items/{item}", headers=headers)).status_code == 404
    assert (await client.delete("/api/v1/cart", headers=headers)).status_code == 204
    assert (await client.get("/api/v1/cart", headers=headers)).json()["id"] == cart["id"]


@pytest.mark.parametrize("quantity", [0, -1, 1.5, True, "1", 2147483648])
async def test_quantity_validation(client, quantity):
    headers, _ = await guest(client)
    assert (
        await client.post(
            "/api/v1/cart/items",
            headers=headers,
            json={"product_id": str(uuid4()), "quantity": quantity},
        )
    ).status_code == 422


async def test_access_and_expiry(client, session_factory):
    product, _ = await seed(session_factory)
    headers, _ = await guest(client)
    item = (
        await client.post(
            "/api/v1/cart/items", headers=headers, json={"product_id": product, "quantity": 1}
        )
    ).json()["items"][0]["id"]
    other, _ = await guest(client)
    assert (
        await client.patch(f"/api/v1/cart/items/{item}", headers=other, json={"quantity": 2})
    ).status_code == 404
    assert (await client.delete(f"/api/v1/cart/items/{item}", headers=other)).status_code == 404
    assert (await client.get("/api/v1/cart")).status_code == 401
    assert (await client.get("/api/v1/cart", headers={"X-Cart-Token": "bad"})).status_code == 404
    for auth in ["Bearer invalid", "Basic invalid", "Bearer"]:
        assert (
            await client.get("/api/v1/cart", headers=headers | {"Authorization": auth})
        ).status_code == 401
    async with session_factory() as session:
        cart = await session.scalar(
            select(Cart).where(Cart.guest_token_hash == hash_guest_token(headers["X-Cart-Token"]))
        )
        cart.expires_at = datetime.now(UTC) - timedelta(seconds=1)
        await session.commit()
    assert (await client.get("/api/v1/cart", headers=headers)).status_code == 410
    async with session_factory() as session:
        assert (await session.get(Cart, cart.id)).status == CartStatus.EXPIRED


async def test_merge_and_rollback(client, session_factory):
    product, user = await seed(session_factory)
    auth = {"Authorization": f"Bearer {create_access_token(str(user))}"}
    headers, _ = await guest(client)
    await client.post(
        "/api/v1/cart/items", headers=headers, json={"product_id": product, "quantity": 3}
    )
    assert (await client.post("/api/v1/cart", headers=auth)).status_code == 201
    assert (await client.post("/api/v1/cart", headers=auth)).status_code == 200
    await client.post(
        "/api/v1/cart/items", headers=auth, json={"product_id": product, "quantity": 3}
    )
    assert (await client.post("/api/v1/cart/merge", headers=auth | headers)).status_code == 409
    assert (await client.get("/api/v1/cart", headers=headers)).json()["items_count"] == 3
    assert (await client.get("/api/v1/cart", headers=auth)).json()["items_count"] == 3
    await client.delete("/api/v1/cart", headers=auth)
    result = await client.post("/api/v1/cart/merge", headers=auth | headers)
    assert result.status_code == 200
    assert result.json()["items_count"] == 3
    assert (await client.post("/api/v1/cart/merge", headers=auth | headers)).status_code == 409
    assert (await client.post("/api/v1/cart/merge", headers=auth)).status_code == 401
    assert (await client.get("/api/v1/cart", headers=auth | headers)).status_code == 200
