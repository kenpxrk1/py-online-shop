import secrets

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_name: str = "Py Online Shop"
    app_version: str = "0.1.0"
    debug: bool = False

    database_url: str
    jwt_secret_key: str
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 15
    refresh_token_expire_days: int = 30

    create_admin_account_on_startup: bool = False
    admin_account_login: str | None = None
    admin_account_password: str | None = None

    @field_validator("jwt_secret_key")
    @classmethod
    def resolve_jwt_secret(cls, value: str) -> str:
        return value if value.strip() else secrets.token_urlsafe(32)

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )


settings = Settings()
