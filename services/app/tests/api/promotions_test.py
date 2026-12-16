from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select

from app.models.product import Product
from app.models.promotion import Promotion
from app.models.promotion_product import PromotionProduct
from app.models.user import User, UserRole
from app.security.tokens import create_access_token

PUBLIC = "/api/v1/promotions"
ADMIN = "/api/v1/admin/promotions"
NOW = datetime(2026, 12, 16, tzinfo=UTC)
DAY = timedelta(days=1)


@pytest.fixture(autouse=True)
def promotion_clock(monkeypatch):
    monkeypatch.setattr("app.services.promotions.utc_now", lambda: NOW)


@pytest.fixture
async def products(session_factory):
    async with session_factory() as session:
        headphones = Product(name="Huawei FreeBuds", slug="huawei-freebuds", price=Decimal("100"))
        mouse = Product(name="Xiaomi Mouse", slug="xiaomi-mouse", price=Decimal("200"))
        keyboard = Product(
            name="Apple Keyboard", slug="apple-keyboard", price=Decimal("300"), is_active=False
        )
        session.add_all([headphones, mouse, keyboard])
        await session.commit()
        return [headphones.id, mouse.id, keyboard.id]


@pytest.fixture
async def credentials(session_factory):
    async with session_factory() as session:
        admin = User(
            email="ivanov@mail.ru",
            first_name="Ivan",
            last_name="Ivanov",
            password_hash="unused",
            role=UserRole.ADMIN,
        )
        user = User(
            email="pupkin@mail.ru", first_name="Vasya", last_name="Pupkin", password_hash="unused"
        )
        session.add_all([admin, user])
        await session.commit()
        return {
            "admin": {"Authorization": f"Bearer {create_access_token(str(admin.id))}"},
            "user": {"Authorization": f"Bearer {create_access_token(str(user.id))}"},
            "invalid": {"Authorization": "Bearer invalid"},
            "missing": {},
        }


@pytest.fixture
def payload(products):
    return {
        "name": "Headphones sale",
        "description": "Wireless headphones",
        "discount_percent": "15.50",
        "starts_at": (NOW - DAY).isoformat(),
        "ends_at": (NOW + DAY).isoformat(),
        "product_ids": [str(products[0])],
    }


async def test_public_empty(client):
    response = await client.get(PUBLIC)
    assert response.status_code == 200
    assert response.json() == {"items": [], "total": 0, "page": 1, "page_size": 20, "pages": 0}
    assert (await client.get(f"{PUBLIC}/{uuid4()}")).status_code == 404


async def test_public_visibility_boundaries_and_admin_pagination(
    client, session_factory, products, credentials
):
    async with session_factory() as session:
        headphones, mouse, keyboard = [await session.get(Product, product) for product in products]
        early_id, first_id, second_id = (UUID(int=i) for i in range(1, 4))
        rows = [
            (early_id, "Early sale", NOW - DAY, NOW + DAY, True, [headphones]),
            (second_id, "Second sale", NOW, NOW + DAY, True, [mouse]),
            (first_id, "First sale", NOW, NOW + DAY, True, [headphones, keyboard]),
            (uuid4(), "Disabled", NOW - DAY, NOW + DAY, False, [headphones]),
            (uuid4(), "Scheduled", NOW + DAY, NOW + 2 * DAY, True, [headphones]),
            (uuid4(), "Ending now", NOW - DAY, NOW, True, [headphones]),
            (uuid4(), "Expired", NOW - 2 * DAY, NOW - DAY, True, [headphones]),
            (uuid4(), "Inactive products", NOW - DAY, NOW + DAY, True, [keyboard]),
            (uuid4(), "No products", NOW - DAY, NOW + DAY, True, []),
        ]
        for index, (id_, name, start, end, active, linked) in enumerate(rows):
            session.add(
                Promotion(
                    id=id_,
                    name=name,
                    discount_percent=Decimal("15.50"),
                    starts_at=start,
                    ends_at=end,
                    is_active=active,
                    products=linked,
                    created_at=NOW + timedelta(seconds=index),
                )
            )
        await session.commit()

    first = (await client.get(PUBLIC, params={"page_size": 2})).json()
    assert [row["id"] for row in first["items"]] == [str(early_id), str(first_id)]
    assert (first["total"], first["pages"]) == (3, 2)
    second = (await client.get(PUBLIC, params={"page": 2, "page_size": 2})).json()
    assert [row["id"] for row in second["items"]] == [str(second_id)]

    public_detail = await client.get(f"{PUBLIC}/{first_id}")
    assert public_detail.status_code == 200
    assert public_detail.json()["products"] == [
        {
            "id": str(products[0]),
            "name": "Huawei FreeBuds",
            "slug": "huawei-freebuds",
            "price": "100.00",
            "image_url": None,
        }
    ]
    assert "is_active" not in public_detail.json()
    for promotion_id, *_ in rows[3:]:
        assert (await client.get(f"{PUBLIC}/{promotion_id}")).status_code == 404

    auth = credentials["admin"]
    admin_page = (await client.get(ADMIN, headers=auth)).json()
    assert admin_page["total"] == len(rows)
    assert [item["id"] for item in admin_page["items"]] == [str(row[0]) for row in reversed(rows)]
    statuses = {item["name"]: item["status"] for item in admin_page["items"]}
    assert statuses["Disabled"] == "inactive"
    assert statuses["Scheduled"] == "scheduled"
    assert statuses["Ending now"] == statuses["Expired"] == "expired"
    assert statuses["First sale"] == "active"

    filtered = await client.get(ADMIN, headers=auth, params={"is_active": True, "page_size": 2})
    assert filtered.json()["total"] == len(rows) - 1
    assert filtered.json()["pages"] == 4
    disabled = await client.get(ADMIN, headers=auth, params={"is_active": False})
    assert [item["name"] for item in disabled.json()["items"]] == ["Disabled"]
    admin_detail = await client.get(f"{ADMIN}/{first_id}", headers=auth)
    assert {p["id"]: p["is_active"] for p in admin_detail.json()["products"]} == {
        str(products[0]): True,
        str(products[2]): False,
    }
    for url in (PUBLIC, ADMIN):
        assert (await client.get(url, headers=auth, params={"page": 0})).status_code == 422
        assert (await client.get(url, headers=auth, params={"page_size": 101})).status_code == 422


@pytest.mark.parametrize(("role", "expected"), [("missing", 401), ("invalid", 401), ("user", 403)])
async def test_admin_routes_require_admin(client, credentials, payload, role, expected):
    auth = credentials[role]
    url = f"{PUBLIC}/{uuid4()}"
    assert (await client.get(ADMIN, headers=auth)).status_code == expected
    assert (await client.get(f"{ADMIN}/{uuid4()}", headers=auth)).status_code == expected
    assert (await client.post(PUBLIC, headers=auth, json=payload)).status_code == expected
    assert (
        await client.patch(url, headers=auth, json={"name": "New sale"})
    ).status_code == expected
    assert (await client.delete(url, headers=auth)).status_code == expected


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("name", " "),
        ("name", "a" * 256),
        ("discount_percent", "bad"),
        ("discount_percent", "0"),
        ("discount_percent", "100.01"),
        ("starts_at", "2026-12-16T00:00:00"),
        ("ends_at", (NOW - DAY).isoformat()),
        ("product_ids", []),
    ],
)
async def test_invalid_create(client, credentials, payload, field, value):
    response = await client.post(
        PUBLIC, headers=credentials["admin"], json=payload | {field: value}
    )
    assert response.status_code == 422


async def test_admin_create_patch_and_deactivate(
    client, session_factory, products, credentials, payload
):
    auth = credentials["admin"]
    for ids, status in (
        ([str(uuid4())], 404),
        ([str(products[2])], 409),
        (payload["product_ids"] * 2, 422),
    ):
        rejected = await client.post(PUBLIC, headers=auth, json=payload | {"product_ids": ids})
        assert rejected.status_code == status
    async with session_factory() as session:
        assert await session.scalar(select(Promotion.id)) is None

    created = await client.post(PUBLIC, headers=auth, json=payload)
    assert created.status_code == 201
    data = created.json()
    assert data["status"] == "inactive" and data["discount_percent"] == "15.50"
    url = f"{PUBLIC}/{data['id']}"
    assert (await client.get(url)).status_code == 404

    change = {
        "name": "Weekend sale",
        "description": None,
        "discount_percent": "20.00",
        "starts_at": NOW.isoformat(),
        "is_active": True,
    }
    updated = await client.patch(url, headers=auth, json=change)
    assert updated.status_code == 200
    body = updated.json()
    assert body["name"] == "Weekend sale" and body["description"] is None
    assert body["discount_percent"] == "20.00" and body["status"] == "active"
    assert [p["id"] for p in body["products"]] == [str(products[0])]
    assert (await client.get(url)).status_code == 200

    for invalid_change, status in (
        ({"ends_at": NOW.isoformat()}, 422),
        ({"product_ids": []}, 422),
        ({"product_ids": [str(products[2])]}, 409),
    ):
        assert (
            await client.patch(url, headers=auth, json=invalid_change | {"name": "Unchanged"})
        ).status_code == status
    assert (await client.get(url)).json()["name"] == "Weekend sale"

    off = await client.patch(url, headers=auth, json={"is_active": False})
    assert off.json()["status"] == "inactive"
    replaced = await client.patch(
        url, headers=auth, json={"product_ids": [str(products[1])], "is_active": True}
    )
    assert [p["id"] for p in replaced.json()["products"]] == [str(products[1])]
    assert (await client.delete(url, headers=auth)).status_code == 204
    assert (await client.delete(url, headers=auth)).status_code == 204
    assert (await client.get(url)).status_code == 404
    async with session_factory() as session:
        promotion = await session.get(Promotion, UUID(data["id"]))
        links = (await session.scalars(select(PromotionProduct.product_id))).all()
        assert not promotion.is_active
        assert links == [products[1]]

    missing = uuid4()
    assert (await client.get(f"{ADMIN}/{missing}", headers=auth)).status_code == 404
    assert (await client.patch(f"{PUBLIC}/{missing}", headers=auth, json={})).status_code == 404
    assert (await client.delete(f"{PUBLIC}/{missing}", headers=auth)).status_code == 404
