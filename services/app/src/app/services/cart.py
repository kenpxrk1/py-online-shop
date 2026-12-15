import hashlib
import secrets
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.cart import Cart, CartStatus
from app.models.cart_item import CartItem
from app.models.product import Product
from app.repositories.cart import CartRepository
from app.schemas.cart import CartItemRead, CartProductRead, CartRead


class CartError(Exception):
    def __init__(self, status: int, detail: str):
        self.status = status
        self.detail = detail


def generate_guest_token() -> str:
    return secrets.token_urlsafe(32)


def hash_guest_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


class CartService:
    def __init__(self, session: AsyncSession):
        self.session = session
        self.repo = CartRepository(session)

    async def current(
        self, user_id: UUID | None, token: str | None, create: bool = False
    ) -> tuple[Cart, str | None, bool]:
        if user_id:
            await self.repo.lock_user(user_id)
        elif token is None and not create:
            raise CartError(401, "Cart token required")
        cart = (
            await self.repo.find(user_id, hash_guest_token(token) if token is not None else None)
            if user_id or token is not None
            else None
        )
        if cart:
            expiry = cart.expires_at
            if expiry and expiry.replace(tzinfo=UTC) <= datetime.now(UTC):
                cart.status = CartStatus.EXPIRED
                await self.session.commit()
                raise CartError(410, "Cart expired")
            if cart.status == CartStatus.EXPIRED:
                raise CartError(410, "Cart expired")
            if cart.status != CartStatus.ACTIVE:
                raise CartError(409, "Cart already converted")
            return cart, None, False
        if token is not None and not user_id:
            raise CartError(404, "Cart not found")
        if not create:
            raise CartError(404, "Cart not found")
        raw = None if user_id else generate_guest_token()
        cart = await self.repo.create(
            user_id=user_id,
            guest_token_hash=hash_guest_token(raw) if raw else None,
            expires_at=datetime.now(UTC) + timedelta(days=30) if raw else None,
        )
        return cart, raw, True

    @staticmethod
    def available(product: Product | None, quantity: int, merging: bool = False) -> None:
        if product is None or not product.is_active:
            raise CartError(409 if merging else 404, "Product unavailable")
        if quantity > min(product.stock_quantity, 2147483647):
            raise CartError(409, "Insufficient stock")

    async def read(self, cart: Cart, token: str | None = None) -> CartRead:
        items = [
            CartItemRead(
                id=i.id,
                product=CartProductRead.model_validate(i.product),
                quantity=i.quantity,
                unit_price=i.product.price,
                line_total=i.product.price * i.quantity,
                is_available=i.product.is_active and i.product.stock_quantity >= i.quantity,
            )
            for i in await self.repo.items(cart)
        ]
        return CartRead(
            id=cart.id,
            status=cart.status,
            items=items,
            items_count=sum(i.quantity for i in items),
            subtotal=sum((i.line_total for i in items), Decimal("0.00")),
            created_at=cart.created_at,
            updated_at=cart.updated_at,
            expires_at=cart.expires_at,
            guest_token=token,
        )

    async def save(self, cart: Cart) -> None:
        cart.updated_at = datetime.now(UTC)
        await self.session.flush()
        await self.session.commit()

    async def add(self, cart: Cart, product_id: UUID, quantity: int) -> CartRead:
        items = await self.repo.items(cart)
        item = next((i for i in items if i.product_id == product_id), None)
        total = quantity + (item.quantity if item else 0)
        self.available(await self.repo.product(product_id), total)
        if item:
            item.quantity = total
        else:
            self.session.add(CartItem(cart_id=cart.id, product_id=product_id, quantity=total))
        await self.save(cart)
        return await self.read(cart)

    async def change(self, cart: Cart, item_id: UUID, quantity: int | None) -> CartRead | None:
        item = next((i for i in await self.repo.items(cart) if i.id == item_id), None)
        if item is None:
            raise CartError(404, "Cart item not found")
        if quantity is None:
            await self.session.delete(item)
        else:
            self.available(item.product, quantity)
            item.quantity = quantity
        await self.save(cart)
        return await self.read(cart) if quantity is not None else None

    async def clear(self, cart: Cart) -> None:
        for item in await self.repo.items(cart):
            await self.session.delete(item)
        await self.save(cart)

    async def merge(self, user_id: UUID, token: str | None) -> CartRead:
        guest, _, _ = await self.current(None, token)
        target, _, _ = await self.current(user_id, None, create=True)
        existing = {i.product_id: i for i in await self.repo.items(target)}
        source = await self.repo.items(guest)
        for item in source:
            quantity = item.quantity + (
                existing[item.product_id].quantity if item.product_id in existing else 0
            )
            self.available(item.product, quantity, merging=True)
        for item in source:
            if item.product_id in existing:
                existing[item.product_id].quantity += item.quantity
            else:
                self.session.add(
                    CartItem(cart_id=target.id, product_id=item.product_id, quantity=item.quantity)
                )
        guest.status = CartStatus.CONVERTED
        await self.save(target)
        return await self.read(target)
