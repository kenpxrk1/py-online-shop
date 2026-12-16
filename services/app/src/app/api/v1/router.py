from fastapi import APIRouter

from app.api.v1.routers.auth import router as auth_router
from app.api.v1.routers.cart import router as cart_router
from app.api.v1.routers.categories import router as categories_router
from app.api.v1.routers.order_promotions import router as order_promotions_router
from app.api.v1.routers.orders import admin_router as admin_orders_router
from app.api.v1.routers.orders import router as orders_router
from app.api.v1.routers.products import router as products_router
from app.api.v1.routers.products import views_router
from app.api.v1.routers.promotions import router as promotions_router
from app.api.v1.routers.reviews import router as reviews_router
from app.api.v1.routers.users import router as users_router

api_router = APIRouter()
api_router.include_router(auth_router, prefix="/auth")
api_router.include_router(users_router, prefix="/users")
api_router.include_router(products_router, prefix="/products")
api_router.include_router(categories_router, prefix="/categories")
api_router.include_router(reviews_router)
api_router.include_router(cart_router)
api_router.include_router(orders_router)
api_router.include_router(order_promotions_router)
api_router.include_router(promotions_router)
api_router.include_router(views_router)
api_router.include_router(admin_orders_router)
