from typing import Annotated

from fastapi import APIRouter, Depends

from app.api.v1.dependencies import get_current_user
from app.models.user import User
from app.schemas.auth import UserRead

router = APIRouter(tags=["Users"])


@router.get("/me", response_model=UserRead, summary="Get the current user")
async def read_current_user(
    current_user: Annotated[User, Depends(get_current_user)],
) -> UserRead:
    """Return the signed-in user’s profile."""
    return UserRead.model_validate(current_user)
