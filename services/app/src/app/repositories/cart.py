from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.cart import Cart, CartStatus
from app.models.cart_item import CartItem
from app.models.product import Product
from app.models.user import User


class CartRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def lock_user(self, user_id: UUID) -> None:
        await self.session.execute(select(User.id).where(User.id == user_id).with_for_update())

    async def find(self, user_id: UUID | None, token_hash: str | None) -> Cart | None:
        condition = (
            (Cart.user_id == user_id) & (Cart.status == CartStatus.ACTIVE)
            if user_id
            else Cart.guest_token_hash == token_hash
        )
        return await self.session.scalar(select(Cart).where(condition).with_for_update())

    async def items(self, cart: Cart) -> list[CartItem]:
        return list(
            await self.session.scalars(
                select(CartItem)
                .where(CartItem.cart_id == cart.id)
                .options(selectinload(CartItem.product))
                .order_by(CartItem.id)
                .execution_options(populate_existing=True)
            )
        )

    async def product(self, product_id: UUID) -> Product | None:
        return await self.session.get(Product, product_id)

    async def create(self, **values) -> Cart:
        cart = Cart(**values)
        self.session.add(cart)
        await self.session.flush()
        return cart
