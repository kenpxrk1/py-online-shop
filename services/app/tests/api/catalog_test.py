from decimal import Decimal

import pytest
from sqlalchemy import func, select

from app.models.category import Category
from app.models.product import Product
from app.models.product_view import ProductView
from app.models.product_view_event import ProductViewEvent
from app.models.review import Review
from app.models.user import User, UserRole
from app.security.passwords import hash_password


async def seed_catalog(session_factory) -> dict[str, str]:
    async with session_factory() as session:
        audio = Category(name="Audio", slug="audio", description="Headphones and speakers")
        peripherals = Category(
            name="Computer peripherals",
            slug="computer-peripherals",
            description="Keyboards and mice",
        )
        home = Category(name="Home office", slug="home-office", description="lamps")
        session.add_all([audio, peripherals, home])
        await session.flush()

        headphones = Product(
            name="Huawei FreeBuds",
            slug="huawei-freebuds",
            description="wireless headphones",
            price=Decimal("200.00"),
            stock_quantity=18,
            categories=[audio],
        )
        keyboard = Product(
            name="Apple Keyboard",
            slug="apple-keyboard",
            description="wireless keyboard",
            price=Decimal("300.00"),
            stock_quantity=7,
            categories=[peripherals],
        )
        desk_lamp = Product(
            name="Xiaomi Lamp",
            slug="xiaomi-lamp",
            description="desk lamp",
            price=Decimal("100.00"),
            stock_quantity=25,
            categories=[home],
        )
        archived_speaker = Product(
            name="Xiaomi Speaker",
            slug="xiaomi-speaker",
            description="wireless speaker",
            price=Decimal("150.00"),
            stock_quantity=0,
            is_active=False,
            categories=[audio],
        )
        reviewer = User(
            email="ivanov@mail.ru",
            password_hash=hash_password("maria-reviewer-password"),
            first_name="Ivan",
            last_name="Ivanov",
        )
        session.add_all([headphones, keyboard, desk_lamp, archived_speaker, reviewer])
        await session.flush()
        session.add_all(
            [
                Review(
                    user_id=reviewer.id, product_id=headphones.id, rating=5, text="Very comfortable"
                ),
                Review(
                    user_id=reviewer.id, product_id=keyboard.id, rating=3, text="Solid but loud"
                ),
            ]
        )
        await session.commit()
        return {
            "audio": str(audio.id),
            "peripherals": str(peripherals.id),
            "home": str(home.id),
            "headphones": str(headphones.id),
            "keyboard": str(keyboard.id),
            "desk_lamp": str(desk_lamp.id),
            "archived_speaker": str(archived_speaker.id),
        }


async def create_account(session_factory, *, email: str, role: UserRole) -> None:
    async with session_factory() as session:
        session.add(
            User(
                email=email,
                password_hash=hash_password("secure-catalog-password"),
                first_name="Mark" if role is UserRole.ADMIN else "Vasya",
                last_name="Markov" if role is UserRole.ADMIN else "Pupkin",
                role=role,
            )
        )
        await session.commit()


async def authorization_headers(client, session_factory, *, role: UserRole) -> dict[str, str]:
    email = "markov@mail.ru" if role is UserRole.ADMIN else "pupkin@mail.ru"
    await create_account(session_factory, email=email, role=role)
    response = await client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": "secure-catalog-password"},
    )
    assert response.status_code == 200
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def product_payload(category_ids: list[str]) -> dict[str, object]:
    return {
        "name": "Xiaomi Mouse",
        "slug": "xiaomi-mouse",
        "description": "wireless mouse",
        "price": "100.00",
        "stock_quantity": 14,
        "image_url": "https://example.com/images/xiaomi-mouse.jpg",
        "category_ids": category_ids,
    }


@pytest.mark.asyncio
async def test_public_catalog_returns_empty_page_and_categories(client, session_factory) -> None:
    empty_catalog = await client.get("/api/v1/products")
    assert empty_catalog.status_code == 200
    assert empty_catalog.json() == {"items": [], "total": 0, "page": 1, "page_size": 20, "pages": 0}

    await seed_catalog(session_factory)
    categories = await client.get("/api/v1/categories")

    assert categories.status_code == 200
    assert [category["name"] for category in categories.json()] == [
        "Audio",
        "Computer peripherals",
        "Home office",
    ]


@pytest.mark.asyncio
async def test_public_catalog_hides_inactive_products_and_returns_details(
    client, session_factory
) -> None:
    ids = await seed_catalog(session_factory)

    listing = await client.get("/api/v1/products")
    assert listing.status_code == 200
    assert listing.json()["total"] == 3
    assert {item["slug"] for item in listing.json()["items"]} == {
        "huawei-freebuds",
        "apple-keyboard",
        "xiaomi-lamp",
    }

    product = await client.get(f"/api/v1/products/{ids['headphones']}")
    assert product.status_code == 200
    assert Decimal(product.json()["rating"]) == Decimal("5.0")
    assert product.json()["categories"][0]["slug"] == "audio"
    assert (await client.get(f"/api/v1/products/{ids['archived_speaker']}")).status_code == 404
    assert (
        await client.get("/api/v1/products/aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa")
    ).status_code == 404


@pytest.mark.asyncio
async def test_catalog_filters_rating_sorting_and_pagination(client, session_factory) -> None:
    ids = await seed_catalog(session_factory)

    category = await client.get("/api/v1/products", params={"category_id": ids["audio"]})
    assert category.json()["total"] == 1
    assert category.json()["items"][0]["slug"] == "huawei-freebuds"

    price = await client.get("/api/v1/products", params={"min_price": "150", "max_price": "250"})
    assert price.json()["total"] == 1
    assert price.json()["items"][0]["slug"] == "huawei-freebuds"

    rating = await client.get("/api/v1/products", params={"min_rating": "4"})
    assert rating.json()["total"] == 1
    assert rating.json()["items"][0]["slug"] == "huawei-freebuds"

    sorted_by_price = await client.get("/api/v1/products", params={"sort": "price_desc"})
    assert [item["slug"] for item in sorted_by_price.json()["items"]] == [
        "apple-keyboard",
        "huawei-freebuds",
        "xiaomi-lamp",
    ]

    sorted_by_rating = await client.get("/api/v1/products", params={"sort": "rating_desc"})
    assert [item["slug"] for item in sorted_by_rating.json()["items"]] == [
        "huawei-freebuds",
        "apple-keyboard",
        "xiaomi-lamp",
    ]

    second_page = await client.get(
        "/api/v1/products", params={"sort": "price_asc", "page": 2, "page_size": 2}
    )
    assert second_page.json()["total"] == 3
    assert second_page.json()["pages"] == 2
    assert [item["slug"] for item in second_page.json()["items"]] == ["apple-keyboard"]


async def test_catalog_rejects_invalid_filter_and_pagination_values(client) -> None:
    assert (await client.get("/api/v1/products", params={"page": 0})).status_code == 422
    assert (await client.get("/api/v1/products", params={"page_size": 101})).status_code == 422
    assert (
        await client.get("/api/v1/products", params={"min_price": "250", "max_price": "100"})
    ).status_code == 422
    assert (await client.get("/api/v1/products", params={"min_rating": "5.5"})).status_code == 422


@pytest.mark.asyncio
async def test_admin_can_create_update_and_deactivate_product(client, session_factory) -> None:
    ids = await seed_catalog(session_factory)
    admin_headers = await authorization_headers(client, session_factory, role=UserRole.ADMIN)
    regular_headers = await authorization_headers(client, session_factory, role=UserRole.USER)

    forbidden = await client.post(
        "/api/v1/products", json=product_payload([ids["peripherals"]]), headers=regular_headers
    )
    assert forbidden.status_code == 403

    created = await client.post(
        "/api/v1/products", json=product_payload([ids["peripherals"]]), headers=admin_headers
    )
    assert created.status_code == 201
    product_id = created.json()["id"]
    assert created.json()["categories"][0]["slug"] == "computer-peripherals"

    changed = await client.patch(
        f"/api/v1/products/{product_id}",
        json={"price": "200.00", "description": None, "category_ids": [ids["audio"]]},
        headers=admin_headers,
    )
    assert changed.status_code == 200
    assert changed.json()["price"] == "200.00"
    assert changed.json()["description"] is None
    assert changed.json()["categories"][0]["slug"] == "audio"

    assert (
        await client.delete(f"/api/v1/products/{product_id}", headers=admin_headers)
    ).status_code == 204
    assert (await client.get(f"/api/v1/products/{product_id}")).status_code == 404


@pytest.mark.asyncio
async def test_admin_product_validation_and_unknown_resources(client, session_factory) -> None:
    ids = await seed_catalog(session_factory)
    headers = await authorization_headers(client, session_factory, role=UserRole.ADMIN)

    duplicate_categories = product_payload([ids["audio"], ids["audio"]])
    assert (
        await client.post("/api/v1/products", json=duplicate_categories, headers=headers)
    ).status_code == 422

    unknown_category = product_payload(["aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"])
    assert (
        await client.post("/api/v1/products", json=unknown_category, headers=headers)
    ).status_code == 404
    assert (
        await client.patch(
            "/api/v1/products/aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa",
            json={"stock_quantity": 5},
            headers=headers,
        )
    ).status_code == 404


@pytest.mark.asyncio
async def test_category_administration_and_delete_protection(client, session_factory) -> None:
    ids = await seed_catalog(session_factory)
    admin_headers = await authorization_headers(client, session_factory, role=UserRole.ADMIN)
    regular_headers = await authorization_headers(client, session_factory, role=UserRole.USER)

    category_payload = {
        "name": "Office furniture",
        "slug": "office-furniture",
        "description": "desks and chairs",
    }
    assert (
        await client.post("/api/v1/categories", json=category_payload, headers=regular_headers)
    ).status_code == 403
    created = await client.post("/api/v1/categories", json=category_payload, headers=admin_headers)
    assert created.status_code == 201
    category_id = created.json()["id"]

    updated = await client.patch(
        f"/api/v1/categories/{category_id}",
        json={"name": "Office furniture and storage"},
        headers=admin_headers,
    )
    assert updated.status_code == 200
    assert updated.json()["name"] == "Office furniture and storage"
    assert (
        await client.delete(f"/api/v1/categories/{category_id}", headers=admin_headers)
    ).status_code == 204
    assert (await client.get(f"/api/v1/categories/{category_id}")).status_code == 404

    assert (
        await client.delete(f"/api/v1/categories/{ids['audio']}", headers=admin_headers)
    ).status_code == 409
    assert (
        await client.get("/api/v1/categories/aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa")
    ).status_code == 404


async def test_personal_view_history(client, session_factory):
    ids = await seed_catalog(session_factory)
    user = await authorization_headers(client, session_factory, role=UserRole.USER)
    admin = await authorization_headers(client, session_factory, role=UserRole.ADMIN)
    history = "/api/v1/me/product-views"
    headphones = f"/api/v1/products/{ids['headphones']}"
    assert (await client.get(history)).status_code == 401
    assert (await client.get(headphones)).status_code == 200
    assert (
        await client.get(headphones, headers={"Authorization": "Bearer invalid"})
    ).status_code == 401
    assert (await client.get("/api/v1/products/bad", headers=user)).status_code == 422
    missing = await client.get(f"/api/v1/products/{ids['archived_speaker']}", headers=user)
    assert missing.status_code == 404
    unknown = await client.get(
        "/api/v1/products/aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa", headers=user
    )
    assert unknown.status_code == 404
    async with session_factory() as session:
        assert await session.scalar(select(ProductViewEvent.id)) is None
        assert await session.scalar(select(ProductView.id)) is None
    assert (await client.get(history, headers=user)).json()["total"] == 0
    product = (await client.get(headphones, headers=user)).json()
    first = (await client.get(history, headers=user)).json()["items"][0]
    assert first["product"] == product
    await client.get(f"/api/v1/products/{ids['keyboard']}", headers=user)
    await client.get(headphones, headers=user)
    page = (await client.get(history, headers=user, params={"page_size": 1})).json()
    assert page["total"] == page["pages"] == 2
    assert page["items"][0]["product_id"] == ids["headphones"]
    assert page["items"][0]["viewed_at"] > first["viewed_at"]
    second = await client.get(history, headers=user, params={"page_size": 1, "page": 2})
    assert second.json()["items"][0]["product_id"] == ids["keyboard"]
    assert (await client.get(history, headers=admin)).json()["items"] == []
    assert (await client.get(history, headers=user, params={"page_size": 101})).status_code == 422
    await client.delete(headphones, headers=admin)
    assert (await client.get(history, headers=user)).json()["total"] == 1


async def test_repeated_requests_keep_every_event(client, session_factory):
    ids = await seed_catalog(session_factory)
    headers = await authorization_headers(client, session_factory, role=UserRole.USER)
    url = f"/api/v1/products/{ids['headphones']}"
    for count in range(1, 51):
        response = await client.get(url, headers=headers)
        assert response.status_code == 200
        if count in (1, 2, 5, 50):
            history = (await client.get("/api/v1/me/product-views", headers=headers)).json()
            assert history["total"] == len(history["items"]) == 1
            assert history["items"][0]["product"] == response.json()
            async with session_factory() as session:
                view = (await session.scalars(select(ProductView))).one()
                assert str(view.product_id) == ids["headphones"]
                assert (
                    await session.scalar(select(func.count()).select_from(ProductViewEvent))
                    == count
                )
                assert (
                    await session.scalar(select(func.max(ProductViewEvent.viewed_at)))
                    == view.viewed_at
                )


async def test_catalog_patch_rejects_null_required_fields(client, session_factory):
    ids = await seed_catalog(session_factory)
    headers = await authorization_headers(client, session_factory, role=UserRole.ADMIN)
    product = f"/api/v1/products/{ids['headphones']}"
    category = f"/api/v1/categories/{ids['audio']}"
    for url, fields in [
        (product, ("name", "slug", "price", "stock_quantity")),
        (category, ("name", "slug")),
    ]:
        for field in fields:
            response = await client.patch(url, headers=headers, json={field: None})
            assert response.status_code == 422
        response = await client.patch(url, headers=headers, json={"description": None})
        assert response.status_code == 200 and response.json()["description"] is None
