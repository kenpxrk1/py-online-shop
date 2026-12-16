import uuid
from decimal import Decimal
from uuid import UUID

import pytest
from fastapi import status
from sqlalchemy import select

from app.models.category import Category
from app.models.product import Product
from app.models.review import Review
from app.models.user import User, UserRole
from app.security.passwords import hash_password

pytestmark = pytest.mark.asyncio


async def seed_catalog_for_reviews(session_factory) -> dict[str, UUID]:
    """Create active and inactive products for review tests."""
    async with session_factory() as session:
        category = Category(
            name="Tech",
            slug="tech",
            description="Tech",
        )
        session.add(category)
        await session.flush()

        active_product = Product(
            name="Huawei MateBook",
            slug="huawei-matebook",
            description="laptop",
            price=Decimal("200.00"),
            stock_quantity=10,
            categories=[category],
            is_active=True,
        )

        inactive_product = Product(
            name="Apple MacBook",
            slug="apple-macbook",
            description="laptop",
            price=Decimal("100.00"),
            stock_quantity=0,
            categories=[category],
            is_active=False,
        )

        session.add_all([active_product, inactive_product])
        await session.commit()

        return {
            "active_product_id": active_product.id,
            "inactive_product_id": inactive_product.id,
        }


async def create_test_user(
    session_factory,
    email: str,
    role: UserRole = UserRole.USER,
) -> User:
    async with session_factory() as session:
        user = User(
            email=email,
            password_hash=hash_password("password123"),
            first_name="Ivan",
            last_name="Ivanov",
            role=role,
        )

        session.add(user)
        await session.commit()
        await session.refresh(user)

        return user


async def get_auth_headers(
    client,
    session_factory,
    role: UserRole = UserRole.USER,
) -> dict[str, str]:
    email = f"ivanov+{uuid.uuid4().hex}@mail.ru"

    await create_test_user(
        session_factory,
        email=email,
        role=role,
    )

    response = await client.post(
        "/api/v1/auth/login",
        json={
            "email": email,
            "password": "password123",
        },
    )

    assert response.status_code == status.HTTP_200_OK

    access_token = response.json()["access_token"]

    return {
        "Authorization": f"Bearer {access_token}",
    }


async def create_review(
    client,
    product_id: UUID,
    headers: dict[str, str],
    rating: int = 5,
    text: str | None = None,
):
    payload = {"rating": rating}

    if text is not None:
        payload["text"] = text

    return await client.post(
        f"/api/v1/products/{product_id}/reviews",
        json=payload,
        headers=headers,
    )


def assert_average_rating(data: dict, expected: str | None) -> None:
    actual = data["average_rating"]

    if expected is None:
        assert actual is None
    else:
        assert Decimal(actual) == Decimal(expected)


class TestGetProductReviews:
    async def test_get_reviews_without_authentication(
        self,
        client,
        session_factory,
    ):
        ids = await seed_catalog_for_reviews(session_factory)
        user = await create_test_user(
            session_factory,
            "ivanov@mail.ru",
        )

        async with session_factory() as session:
            session.add(
                Review(
                    user_id=user.id,
                    product_id=ids["active_product_id"],
                    rating=4,
                    text="Good product",
                )
            )
            await session.commit()

        response = await client.get(f"/api/v1/products/{ids['active_product_id']}/reviews")

        assert response.status_code == status.HTTP_200_OK

        data = response.json()

        assert data["total"] == 1
        assert data["rating_count"] == 1
        assert_average_rating(data, "4.0")
        assert len(data["items"]) == 1
        assert data["items"][0]["rating"] == 4
        assert data["items"][0]["text"] == "Good product"

    async def test_get_reviews_empty_list(
        self,
        client,
        session_factory,
    ):
        ids = await seed_catalog_for_reviews(session_factory)

        response = await client.get(f"/api/v1/products/{ids['active_product_id']}/reviews")

        assert response.status_code == status.HTTP_200_OK

        data = response.json()

        assert data["items"] == []
        assert data["total"] == 0
        assert data["rating_count"] == 0
        assert data["pages"] == 0
        assert_average_rating(data, None)

    async def test_get_reviews_pagination_and_sorting(
        self,
        client,
        session_factory,
    ):
        ids = await seed_catalog_for_reviews(session_factory)

        first_user = await create_test_user(
            session_factory,
            "ivanov@mail.ru",
        )
        second_user = await create_test_user(
            session_factory,
            "pupkin@mail.ru",
        )

        async with session_factory() as session:
            session.add_all(
                [
                    Review(
                        user_id=first_user.id,
                        product_id=ids["active_product_id"],
                        rating=3,
                        text="Average",
                    ),
                    Review(
                        user_id=second_user.id,
                        product_id=ids["active_product_id"],
                        rating=5,
                        text="Excellent",
                    ),
                ]
            )
            await session.commit()

        response = await client.get(
            f"/api/v1/products/{ids['active_product_id']}/reviews",
            params={
                "sort": "rating_desc",
                "page": 1,
                "page_size": 1,
            },
        )

        assert response.status_code == status.HTTP_200_OK

        data = response.json()

        assert data["total"] == 2
        assert data["pages"] == 2
        assert len(data["items"]) == 1
        assert data["items"][0]["rating"] == 5

    async def test_get_reviews_inactive_product_returns_404(
        self,
        client,
        session_factory,
    ):
        ids = await seed_catalog_for_reviews(session_factory)

        response = await client.get(f"/api/v1/products/{ids['inactive_product_id']}/reviews")

        assert response.status_code == status.HTTP_404_NOT_FOUND

    async def test_get_reviews_nonexistent_product_returns_404(
        self,
        client,
    ):
        response = await client.get(f"/api/v1/products/{uuid.uuid4()}/reviews")

        assert response.status_code == status.HTTP_404_NOT_FOUND

    async def test_get_reviews_invalid_query_parameters(
        self,
        client,
        session_factory,
    ):
        ids = await seed_catalog_for_reviews(session_factory)

        invalid_page = await client.get(
            f"/api/v1/products/{ids['active_product_id']}/reviews",
            params={"page": 0},
        )

        invalid_sort = await client.get(
            f"/api/v1/products/{ids['active_product_id']}/reviews",
            params={"sort": "invalid_sort"},
        )

        assert invalid_page.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT
        assert invalid_sort.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT


class TestCreateReview:
    async def test_create_review_as_user(
        self,
        client,
        session_factory,
    ):
        ids = await seed_catalog_for_reviews(session_factory)
        headers = await get_auth_headers(
            client,
            session_factory,
            UserRole.USER,
        )

        response = await create_review(
            client,
            ids["active_product_id"],
            headers,
            rating=5,
            text="Excellent product!",
        )

        assert response.status_code == status.HTTP_201_CREATED

        data = response.json()

        assert data["rating"] == 5
        assert data["text"] == "Excellent product!"
        assert data["product_id"] == str(ids["active_product_id"])

    async def test_create_review_as_admin(
        self,
        client,
        session_factory,
    ):
        ids = await seed_catalog_for_reviews(session_factory)
        headers = await get_auth_headers(
            client,
            session_factory,
            UserRole.ADMIN,
        )

        response = await create_review(
            client,
            ids["active_product_id"],
            headers,
            rating=4,
        )

        assert response.status_code == status.HTTP_201_CREATED
        assert response.json()["rating"] == 4

    async def test_create_review_without_authentication(
        self,
        client,
        session_factory,
    ):
        ids = await seed_catalog_for_reviews(session_factory)

        response = await create_review(
            client,
            ids["active_product_id"],
            {},
            rating=5,
        )

        assert response.status_code == status.HTTP_401_UNAUTHORIZED

    async def test_create_review_duplicate(
        self,
        client,
        session_factory,
    ):
        ids = await seed_catalog_for_reviews(session_factory)
        headers = await get_auth_headers(
            client,
            session_factory,
        )

        first_response = await create_review(
            client,
            ids["active_product_id"],
            headers,
            rating=5,
        )

        assert first_response.status_code == status.HTTP_201_CREATED

        second_response = await create_review(
            client,
            ids["active_product_id"],
            headers,
            rating=4,
        )

        assert second_response.status_code == status.HTTP_409_CONFLICT
        assert "already reviewed" in second_response.json()["detail"].lower()

    async def test_create_review_for_inactive_product(
        self,
        client,
        session_factory,
    ):
        ids = await seed_catalog_for_reviews(session_factory)
        headers = await get_auth_headers(client, session_factory)

        response = await create_review(
            client,
            ids["inactive_product_id"],
            headers,
            rating=5,
        )

        assert response.status_code == status.HTTP_404_NOT_FOUND

    async def test_create_review_for_nonexistent_product(
        self,
        client,
        session_factory,
    ):
        headers = await get_auth_headers(client, session_factory)

        response = await create_review(
            client,
            uuid.uuid4(),
            headers,
            rating=5,
        )

        assert response.status_code == status.HTTP_404_NOT_FOUND

    @pytest.mark.parametrize(
        "payload",
        [
            {"rating": 0},
            {"rating": 6},
            {"rating": None},
            {"rating": 5, "text": "a" * 5001},
            {},
        ],
    )
    async def test_create_review_validation_errors(
        self,
        client,
        session_factory,
        payload,
    ):
        ids = await seed_catalog_for_reviews(session_factory)
        headers = await get_auth_headers(client, session_factory)

        response = await client.post(
            f"/api/v1/products/{ids['active_product_id']}/reviews",
            json=payload,
            headers=headers,
        )

        assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT


class TestUpdateReview:
    async def test_update_review_success(
        self,
        client,
        session_factory,
    ):
        ids = await seed_catalog_for_reviews(session_factory)
        headers = await get_auth_headers(client, session_factory)

        create_response = await create_review(
            client,
            ids["active_product_id"],
            headers,
            rating=3,
            text="Old text",
        )

        assert create_response.status_code == status.HTTP_201_CREATED

        review_id = create_response.json()["id"]

        update_response = await client.patch(
            f"/api/v1/reviews/{review_id}",
            json={
                "rating": 5,
                "text": "Updated text",
            },
            headers=headers,
        )

        assert update_response.status_code == status.HTTP_200_OK

        data = update_response.json()

        assert data["rating"] == 5
        assert data["text"] == "Updated text"

    async def test_update_review_partial_update(
        self,
        client,
        session_factory,
    ):
        ids = await seed_catalog_for_reviews(session_factory)
        headers = await get_auth_headers(client, session_factory)

        create_response = await create_review(
            client,
            ids["active_product_id"],
            headers,
            rating=3,
            text="Old text",
        )

        review_id = create_response.json()["id"]

        update_response = await client.patch(
            f"/api/v1/reviews/{review_id}",
            json={"text": "Only text changed"},
            headers=headers,
        )

        assert update_response.status_code == status.HTTP_200_OK
        assert update_response.json()["rating"] == 3
        assert update_response.json()["text"] == "Only text changed"

    async def test_update_review_without_authentication(
        self,
        client,
        session_factory,
    ):
        ids = await seed_catalog_for_reviews(session_factory)
        headers = await get_auth_headers(client, session_factory)

        create_response = await create_review(
            client,
            ids["active_product_id"],
            headers,
        )
        review_id = create_response.json()["id"]

        response = await client.patch(
            f"/api/v1/reviews/{review_id}",
            json={"rating": 4},
        )

        assert response.status_code == status.HTTP_401_UNAUTHORIZED

    async def test_update_another_users_review_forbidden(
        self,
        client,
        session_factory,
    ):
        ids = await seed_catalog_for_reviews(session_factory)

        owner_headers = await get_auth_headers(client, session_factory)
        other_headers = await get_auth_headers(client, session_factory)

        create_response = await create_review(
            client,
            ids["active_product_id"],
            owner_headers,
        )
        review_id = create_response.json()["id"]

        response = await client.patch(
            f"/api/v1/reviews/{review_id}",
            json={"rating": 1},
            headers=other_headers,
        )

        assert response.status_code == status.HTTP_403_FORBIDDEN

    async def test_admin_cannot_update_another_users_review(
        self,
        client,
        session_factory,
    ):
        ids = await seed_catalog_for_reviews(session_factory)

        owner_headers = await get_auth_headers(client, session_factory)
        admin_headers = await get_auth_headers(
            client,
            session_factory,
            UserRole.ADMIN,
        )

        create_response = await create_review(
            client,
            ids["active_product_id"],
            owner_headers,
        )
        review_id = create_response.json()["id"]

        response = await client.patch(
            f"/api/v1/reviews/{review_id}",
            json={"rating": 1},
            headers=admin_headers,
        )

        assert response.status_code == status.HTTP_403_FORBIDDEN

    async def test_update_review_not_found(
        self,
        client,
        session_factory,
    ):
        headers = await get_auth_headers(client, session_factory)

        response = await client.patch(
            f"/api/v1/reviews/{uuid.uuid4()}",
            json={"rating": 5},
            headers=headers,
        )

        assert response.status_code == status.HTTP_404_NOT_FOUND

    @pytest.mark.parametrize(
        "payload",
        [
            {},
            {"rating": None},
            {"rating": 0},
            {"rating": 6},
            {"text": "a" * 5001},
        ],
    )
    async def test_update_review_validation_errors(
        self,
        client,
        session_factory,
        payload,
    ):
        ids = await seed_catalog_for_reviews(session_factory)
        headers = await get_auth_headers(client, session_factory)

        create_response = await create_review(
            client,
            ids["active_product_id"],
            headers,
        )
        review_id = create_response.json()["id"]

        response = await client.patch(
            f"/api/v1/reviews/{review_id}",
            json=payload,
            headers=headers,
        )

        assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT


class TestDeleteReview:
    async def test_delete_review_success(
        self,
        client,
        session_factory,
    ):
        ids = await seed_catalog_for_reviews(session_factory)
        headers = await get_auth_headers(client, session_factory)

        create_response = await create_review(
            client,
            ids["active_product_id"],
            headers,
        )
        review_id = create_response.json()["id"]

        response = await client.delete(
            f"/api/v1/reviews/{review_id}",
            headers=headers,
        )

        assert response.status_code == status.HTTP_204_NO_CONTENT

        async with session_factory() as session:
            result = await session.execute(select(Review).where(Review.id == UUID(review_id)))

            assert result.scalar_one_or_none() is None

    async def test_delete_review_without_authentication(
        self,
        client,
        session_factory,
    ):
        ids = await seed_catalog_for_reviews(session_factory)
        headers = await get_auth_headers(client, session_factory)

        create_response = await create_review(
            client,
            ids["active_product_id"],
            headers,
        )
        review_id = create_response.json()["id"]

        response = await client.delete(f"/api/v1/reviews/{review_id}")

        assert response.status_code == status.HTTP_401_UNAUTHORIZED

    async def test_delete_another_users_review_forbidden(
        self,
        client,
        session_factory,
    ):
        ids = await seed_catalog_for_reviews(session_factory)

        owner_headers = await get_auth_headers(client, session_factory)
        other_headers = await get_auth_headers(client, session_factory)

        create_response = await create_review(
            client,
            ids["active_product_id"],
            owner_headers,
        )
        review_id = create_response.json()["id"]

        response = await client.delete(
            f"/api/v1/reviews/{review_id}",
            headers=other_headers,
        )

        assert response.status_code == status.HTTP_403_FORBIDDEN

    async def test_delete_review_not_found(
        self,
        client,
        session_factory,
    ):
        headers = await get_auth_headers(client, session_factory)

        response = await client.delete(
            f"/api/v1/reviews/{uuid.uuid4()}",
            headers=headers,
        )

        assert response.status_code == status.HTTP_404_NOT_FOUND


class TestAdminDeleteReview:
    async def test_admin_delete_review_success(
        self,
        client,
        session_factory,
    ):
        ids = await seed_catalog_for_reviews(session_factory)

        user_headers = await get_auth_headers(client, session_factory)
        admin_headers = await get_auth_headers(
            client,
            session_factory,
            UserRole.ADMIN,
        )

        create_response = await create_review(
            client,
            ids["active_product_id"],
            user_headers,
        )
        review_id = create_response.json()["id"]

        response = await client.delete(
            f"/api/v1/admin/reviews/{review_id}",
            headers=admin_headers,
        )

        assert response.status_code == status.HTTP_204_NO_CONTENT

    async def test_regular_user_cannot_delete_as_admin(
        self,
        client,
        session_factory,
    ):
        headers = await get_auth_headers(client, session_factory)

        response = await client.delete(
            f"/api/v1/admin/reviews/{uuid.uuid4()}",
            headers=headers,
        )

        assert response.status_code == status.HTTP_403_FORBIDDEN

    async def test_admin_delete_review_not_found(
        self,
        client,
        session_factory,
    ):
        headers = await get_auth_headers(
            client,
            session_factory,
            UserRole.ADMIN,
        )

        response = await client.delete(
            f"/api/v1/admin/reviews/{uuid.uuid4()}",
            headers=headers,
        )

        assert response.status_code == status.HTTP_404_NOT_FOUND


class TestReviewRating:
    async def test_average_rating_recalculated_after_creation(
        self,
        client,
        session_factory,
    ):
        ids = await seed_catalog_for_reviews(session_factory)

        first_headers = await get_auth_headers(client, session_factory)
        second_headers = await get_auth_headers(client, session_factory)

        first_response = await create_review(
            client,
            ids["active_product_id"],
            first_headers,
            rating=2,
        )
        assert first_response.status_code == status.HTTP_201_CREATED

        second_response = await create_review(
            client,
            ids["active_product_id"],
            second_headers,
            rating=4,
        )
        assert second_response.status_code == status.HTTP_201_CREATED

        response = await client.get(f"/api/v1/products/{ids['active_product_id']}/reviews")

        assert response.status_code == status.HTTP_200_OK

        data = response.json()

        assert data["total"] == 2
        assert data["rating_count"] == 2
        assert_average_rating(data, "3.0")

    async def test_rating_resets_after_last_review_deleted(
        self,
        client,
        session_factory,
    ):
        ids = await seed_catalog_for_reviews(session_factory)
        headers = await get_auth_headers(client, session_factory)

        create_response = await create_review(
            client,
            ids["active_product_id"],
            headers,
            rating=5,
        )
        review_id = create_response.json()["id"]

        delete_response = await client.delete(
            f"/api/v1/reviews/{review_id}",
            headers=headers,
        )

        assert delete_response.status_code == status.HTTP_204_NO_CONTENT

        response = await client.get(f"/api/v1/products/{ids['active_product_id']}/reviews")

        assert response.status_code == status.HTTP_200_OK

        data = response.json()

        assert data["total"] == 0
        assert data["rating_count"] == 0
        assert_average_rating(data, None)
