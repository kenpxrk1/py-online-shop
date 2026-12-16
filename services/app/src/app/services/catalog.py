from dataclasses import dataclass
from decimal import Decimal
from uuid import UUID

from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.category import Category
from app.models.product import Product
from app.repositories.categories import CategoryRepository
from app.repositories.products import ProductRepository, RatedProduct
from app.schemas.catalog import (
    CategoryCreate,
    CategoryUpdate,
    PaginatedProducts,
    ProductCreate,
    ProductListQuery,
    ProductRead,
    ProductUpdate,
    ProductViewPage,
    ProductViewRead,
)


class ProductNotFoundError(Exception):
    pass


class CategoryNotFoundError(Exception):
    pass


class CategoriesNotFoundError(Exception):
    pass


class ResourceConflictError(Exception):
    pass


class CategoryInUseError(Exception):
    pass


def product_read(item: RatedProduct) -> ProductRead:
    product = item.product
    rating = Decimal(str(item.rating)) if item.rating is not None else None
    return ProductRead(
        id=product.id,
        name=product.name,
        slug=product.slug,
        description=product.description,
        price=product.price,
        stock_quantity=product.stock_quantity,
        image_url=product.image_url,
        categories=product.categories,
        rating=rating,
        created_at=product.created_at,
        updated_at=product.updated_at,
    )


@dataclass
class CatalogService:
    session: AsyncSession

    def __post_init__(self) -> None:
        self.products = ProductRepository(self.session)
        self.categories = CategoryRepository(self.session)

    async def list_products(self, query: ProductListQuery) -> PaginatedProducts:
        items, total = await self.products.list_active(query)
        return PaginatedProducts(
            items=[product_read(item) for item in items],
            total=total,
            page=query.page,
            page_size=query.page_size,
            pages=(total + query.page_size - 1) // query.page_size,
        )

    async def get_product(self, product_id: UUID, user_id: UUID | None = None) -> ProductRead:
        product = await self.products.get_with_rating(product_id, active_only=True)
        if product is None:
            raise ProductNotFoundError
        result = product_read(product)
        if user_id is not None:
            try:
                await self.products.record_view(user_id, product_id)
                await self.session.commit()
            except SQLAlchemyError:
                await self.session.rollback()
                raise
        return result

    async def history(self, user_id: UUID, page: int, page_size: int) -> ProductViewPage:
        rows, total = await self.products.history(user_id, page, page_size)
        return ProductViewPage(
            items=[
                ProductViewRead(
                    product_id=item.product.id, viewed_at=date, product=product_read(item)
                )
                for date, item in rows
            ],
            total=total,
            page=page,
            page_size=page_size,
            pages=(total + page_size - 1) // page_size,
        )

    async def create_product(self, payload: ProductCreate) -> ProductRead:
        categories = await self._categories_for_ids(payload.category_ids)
        product = Product(
            name=payload.name,
            slug=payload.slug,
            description=payload.description,
            price=payload.price,
            stock_quantity=payload.stock_quantity,
            image_url=payload.image_url,
            categories=categories,
        )
        self.products.add(product)
        await self._commit_or_conflict()
        created = await self.products.get_with_rating(product.id, active_only=False)
        assert created is not None
        return product_read(created)

    async def update_product(self, product_id: UUID, payload: ProductUpdate) -> ProductRead:
        product = await self.products.get_by_id(product_id)
        if product is None:
            raise ProductNotFoundError

        changes = payload.model_dump(exclude_unset=True, exclude={"category_ids"})
        for field, value in changes.items():
            setattr(product, field, value)
        if "category_ids" in payload.model_fields_set:
            product.categories = await self._categories_for_ids(payload.category_ids or [])
        await self._commit_or_conflict()
        updated = await self.products.get_with_rating(product.id, active_only=False)
        assert updated is not None
        return product_read(updated)

    async def deactivate_product(self, product_id: UUID) -> None:
        product = await self.products.get_by_id(product_id)
        if product is None:
            raise ProductNotFoundError
        product.is_active = False
        await self._commit_or_conflict()

    async def list_categories(self) -> list[Category]:
        return await self.categories.list_all()

    async def get_category(self, category_id: UUID) -> Category:
        category = await self.categories.get_by_id(category_id)
        if category is None:
            raise CategoryNotFoundError
        return category

    async def create_category(self, payload: CategoryCreate) -> Category:
        category = Category(**payload.model_dump())
        self.categories.add(category)
        await self._commit_or_conflict()
        await self.session.refresh(category)
        return category

    async def update_category(self, category_id: UUID, payload: CategoryUpdate) -> Category:
        category = await self.get_category(category_id)
        for field, value in payload.model_dump(exclude_unset=True).items():
            setattr(category, field, value)
        await self._commit_or_conflict()
        await self.session.refresh(category)
        return category

    async def delete_category(self, category_id: UUID) -> None:
        category = await self.get_category(category_id)
        if await self.categories.product_count(category.id):
            await self.session.rollback()
            raise CategoryInUseError
        await self.categories.delete(category)
        await self._commit_or_conflict()

    async def _categories_for_ids(self, category_ids: list[UUID]) -> list[Category]:
        categories = await self.categories.get_by_ids(category_ids)
        if len(categories) != len(category_ids):
            await self.session.rollback()
            raise CategoriesNotFoundError
        categories_by_id = {category.id: category for category in categories}
        return [categories_by_id[category_id] for category_id in category_ids]

    async def _commit_or_conflict(self) -> None:
        try:
            await self.session.commit()
        except IntegrityError as error:
            await self.session.rollback()
            raise ResourceConflictError from error
