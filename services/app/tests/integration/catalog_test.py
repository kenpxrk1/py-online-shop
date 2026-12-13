from decimal import Decimal

import pytest

from app.models.category import Category
from app.models.product import Product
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
        home = Category(name="Home office", slug="home-office", description="Workplace essentials")
        session.add_all([audio, peripherals, home])
        await session.flush()

        headphones = Product(
            name="Wireless Headphones",
            slug="wireless-headphones",
            description="Over-ear headphones with noise cancellation",
            price=Decimal("7990.00"),
            stock_quantity=18,
            categories=[audio],
        )
        keyboard = Product(
            name="Mechanical Keyboard",
            slug="mechanical-keyboard",
            description="Compact keyboard with tactile switches",
            price=Decimal("12990.00"),
            stock_quantity=7,
            categories=[peripherals],
        )
        desk_lamp = Product(
            name="Adjustable Desk Lamp",
            slug="adjustable-desk-lamp",
            description="Warm LED lamp for a home office",
            price=Decimal("2490.00"),
            stock_quantity=25,
            categories=[home],
        )
        archived_speaker = Product(
            name="Archived Bluetooth Speaker",
            slug="archived-bluetooth-speaker",
            description="No longer sold",
            price=Decimal("4990.00"),
            stock_quantity=0,
            is_active=False,
            categories=[audio],
        )
        reviewer = User(
            email="maria.reviewer@example.com",
            password_hash=hash_password("maria-reviewer-password"),
            first_name="Maria",
            last_name="Petrova",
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
                first_name="Olga" if role is UserRole.ADMIN else "Dmitry",
                last_name="Sokolov",
                role=role,
            )
        )
        await session.commit()


async def authorization_headers(client, session_factory, *, role: UserRole) -> dict[str, str]:
    email = "olga.admin@example.com" if role is UserRole.ADMIN else "dmitry.user@example.com"
    await create_account(session_factory, email=email, role=role)
    response = client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": "secure-catalog-password"},
    )
    assert response.status_code == 200
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def product_payload(category_ids: list[str]) -> dict[str, object]:
    return {
        "name": "Ergonomic Mouse",
        "slug": "ergonomic-mouse",
        "description": "Comfortable wireless mouse for everyday work",
        "price": "3490.00",
        "stock_quantity": 14,
        "image_url": "https://example.com/images/ergonomic-mouse.jpg",
        "category_ids": category_ids,
    }


@pytest.mark.asyncio
async def test_public_catalog_returns_empty_page_and_categories(client, session_factory) -> None:
    empty_catalog = client.get("/api/v1/products")
    assert empty_catalog.status_code == 200
    assert empty_catalog.json() == {"items": [], "total": 0, "page": 1, "page_size": 20, "pages": 0}

    await seed_catalog(session_factory)
    categories = client.get("/api/v1/categories")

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

    listing = client.get("/api/v1/products")
    assert listing.status_code == 200
    assert listing.json()["total"] == 3
    assert {item["slug"] for item in listing.json()["items"]} == {
        "wireless-headphones",
        "mechanical-keyboard",
        "adjustable-desk-lamp",
    }

    product = client.get(f"/api/v1/products/{ids['headphones']}")
    assert product.status_code == 200
    assert product.json()["rating"] == "5.0"
    assert product.json()["categories"][0]["slug"] == "audio"
    assert client.get(f"/api/v1/products/{ids['archived_speaker']}").status_code == 404
    assert client.get("/api/v1/products/aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa").status_code == 404


@pytest.mark.asyncio
async def test_catalog_filters_rating_sorting_and_pagination(client, session_factory) -> None:
    ids = await seed_catalog(session_factory)

    category = client.get("/api/v1/products", params={"category_id": ids["audio"]})
    assert category.json()["total"] == 1
    assert category.json()["items"][0]["slug"] == "wireless-headphones"

    price = client.get("/api/v1/products", params={"min_price": "3000", "max_price": "9000"})
    assert price.json()["total"] == 1
    assert price.json()["items"][0]["slug"] == "wireless-headphones"

    rating = client.get("/api/v1/products", params={"min_rating": "4"})
    assert rating.json()["total"] == 1
    assert rating.json()["items"][0]["slug"] == "wireless-headphones"

    sorted_by_price = client.get("/api/v1/products", params={"sort": "price_desc"})
    assert [item["slug"] for item in sorted_by_price.json()["items"]] == [
        "mechanical-keyboard",
        "wireless-headphones",
        "adjustable-desk-lamp",
    ]

    sorted_by_rating = client.get("/api/v1/products", params={"sort": "rating_desc"})
    assert [item["slug"] for item in sorted_by_rating.json()["items"]] == [
        "wireless-headphones",
        "mechanical-keyboard",
        "adjustable-desk-lamp",
    ]

    second_page = client.get(
        "/api/v1/products", params={"sort": "price_asc", "page": 2, "page_size": 2}
    )
    assert second_page.json()["total"] == 3
    assert second_page.json()["pages"] == 2
    assert [item["slug"] for item in second_page.json()["items"]] == ["mechanical-keyboard"]


def test_catalog_rejects_invalid_filter_and_pagination_values(client) -> None:
    assert client.get("/api/v1/products", params={"page": 0}).status_code == 422
    assert client.get("/api/v1/products", params={"page_size": 101}).status_code == 422
    assert (
        client.get(
            "/api/v1/products", params={"min_price": "9000", "max_price": "1000"}
        ).status_code
        == 422
    )
    assert client.get("/api/v1/products", params={"min_rating": "5.5"}).status_code == 422


@pytest.mark.asyncio
async def test_admin_can_create_update_and_deactivate_product(client, session_factory) -> None:
    ids = await seed_catalog(session_factory)
    admin_headers = await authorization_headers(client, session_factory, role=UserRole.ADMIN)
    regular_headers = await authorization_headers(client, session_factory, role=UserRole.USER)

    forbidden = client.post(
        "/api/v1/products", json=product_payload([ids["peripherals"]]), headers=regular_headers
    )
    assert forbidden.status_code == 403

    created = client.post(
        "/api/v1/products", json=product_payload([ids["peripherals"]]), headers=admin_headers
    )
    assert created.status_code == 201
    product_id = created.json()["id"]
    assert created.json()["categories"][0]["slug"] == "computer-peripherals"

    changed = client.patch(
        f"/api/v1/products/{product_id}",
        json={"price": "3290.00", "description": None, "category_ids": [ids["audio"]]},
        headers=admin_headers,
    )
    assert changed.status_code == 200
    assert changed.json()["price"] == "3290.00"
    assert changed.json()["description"] is None
    assert changed.json()["categories"][0]["slug"] == "audio"

    assert client.delete(f"/api/v1/products/{product_id}", headers=admin_headers).status_code == 204
    assert client.get(f"/api/v1/products/{product_id}").status_code == 404


@pytest.mark.asyncio
async def test_admin_product_validation_and_unknown_resources(client, session_factory) -> None:
    ids = await seed_catalog(session_factory)
    headers = await authorization_headers(client, session_factory, role=UserRole.ADMIN)

    duplicate_categories = product_payload([ids["audio"], ids["audio"]])
    assert (
        client.post("/api/v1/products", json=duplicate_categories, headers=headers).status_code
        == 422
    )

    unknown_category = product_payload(["aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"])
    assert (
        client.post("/api/v1/products", json=unknown_category, headers=headers).status_code == 404
    )
    assert (
        client.patch(
            "/api/v1/products/aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa",
            json={"stock_quantity": 5},
            headers=headers,
        ).status_code
        == 404
    )


@pytest.mark.asyncio
async def test_category_administration_and_delete_protection(client, session_factory) -> None:
    ids = await seed_catalog(session_factory)
    admin_headers = await authorization_headers(client, session_factory, role=UserRole.ADMIN)
    regular_headers = await authorization_headers(client, session_factory, role=UserRole.USER)

    category_payload = {
        "name": "Office furniture",
        "slug": "office-furniture",
        "description": "Furniture for a productive workplace",
    }
    assert (
        client.post(
            "/api/v1/categories", json=category_payload, headers=regular_headers
        ).status_code
        == 403
    )
    created = client.post("/api/v1/categories", json=category_payload, headers=admin_headers)
    assert created.status_code == 201
    category_id = created.json()["id"]

    updated = client.patch(
        f"/api/v1/categories/{category_id}",
        json={"name": "Office furniture and storage"},
        headers=admin_headers,
    )
    assert updated.status_code == 200
    assert updated.json()["name"] == "Office furniture and storage"
    assert (
        client.delete(f"/api/v1/categories/{category_id}", headers=admin_headers).status_code == 204
    )
    assert client.get(f"/api/v1/categories/{category_id}").status_code == 404

    assert (
        client.delete(f"/api/v1/categories/{ids['audio']}", headers=admin_headers).status_code
        == 409
    )
    assert client.get("/api/v1/categories/aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa").status_code == 404
