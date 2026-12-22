from functools import lru_cache

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", case_sensitive=False)

    app_name: str = "Twiggy Genie"
    environment: str = "development"
    database_url: str = "sqlite+aiosqlite:///./twiggy.db"
    jwt_secret: str = "development-only-secret-change-me-32-characters"
    jwt_algorithm: str = "HS256"
    access_token_minutes: int = 120
    frontend_url: str = "http://localhost:3000"
    backend_url: str = "http://localhost:8000"
    confirmation_ttl_seconds: int = Field(300, ge=30, le=1800)
    order_simulator_enabled: bool = True
    order_simulator_interval_seconds: int = Field(15, ge=1)
    travel_speed_kmph: float = Field(20.0, gt=0)
    service_fee_paise: int = Field(2000, ge=0)
    delivery_fee_paise: int = Field(3000, ge=0)
    tax_bps: int = Field(500, ge=0, le=10000)
    eval_rate_limit_per_minute: int = Field(120, ge=1)
    llm_provider: str = "disabled"
    llm_base_url: str = "https://api.openai.com/v1"
    llm_api_key: str = ""
    llm_model: str = ""

    @field_validator("jwt_secret")
    @classmethod
    def secure_secret_in_production(cls, value: str, info):
        if info.data.get("environment") == "production" and len(value) < 32:
            raise ValueError("JWT_SECRET must contain at least 32 characters in production")
        return value


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()

