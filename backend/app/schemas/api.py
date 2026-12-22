from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr, Field

from app.models import Diet, OrderStatus


class ApiModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class SignupRequest(ApiModel):
    name: str = Field(min_length=1, max_length=120)
    email: EmailStr
    password: str = Field(min_length=10, max_length=128)
    city: str = Field(min_length=2, max_length=80)
    diet: Diet
    allergens: list[str] = Field(default_factory=list, max_length=20)
    address: str = Field(min_length=5, max_length=500)
    latitude: float | None = Field(None, ge=-90, le=90)
    longitude: float | None = Field(None, ge=-180, le=180)
    budget: int | None = Field(None, ge=0, le=100000)


class LoginRequest(ApiModel):
    email: EmailStr
    password: str


class EvalTokenRequest(ApiModel):
    diet: Diet
    allergens: list[str] = Field(default_factory=list, max_length=20)
    city: str = Field(min_length=2, max_length=80)
    budget: int | None = Field(None, ge=0, le=100000)


class TokenResponse(ApiModel):
    token: str
    token_type: str = "bearer"


class ProfileResponse(ApiModel):
    id: UUID
    email: str
    name: str
    city: str
    diet: Diet
    allergens: list[str]
    budget: int | None
    prefer_spicy: bool | None = None
    address: dict[str, Any] | None


class ProfileUpdate(ApiModel):
    name: str | None = Field(None, min_length=1, max_length=120)
    city: str | None = Field(None, min_length=2, max_length=80)
    diet: Diet | None = None
    allergens: list[str] | None = Field(None, max_length=20)
    budget: int | None = Field(None, ge=0, le=100000)
    prefer_spicy: bool | None = None
    address: str | None = Field(None, min_length=5, max_length=500)
    latitude: float | None = Field(None, ge=-90, le=90)
    longitude: float | None = Field(None, ge=-180, le=180)


class SearchFilters(ApiModel):
    text: str | None = Field(None, max_length=120)
    city: str | None = Field(None, max_length=80)
    cuisine: str | None = Field(None, max_length=80)
    dietary_preference: Diet | None = None
    allergens: list[str] = Field(default_factory=list, max_length=20)
    min_price: int | None = Field(None, ge=0)
    max_price: int | None = Field(None, ge=0)
    min_rating: float | None = Field(None, ge=0, le=5)
    spice_level: int | None = Field(None, ge=0, le=5)
    max_spice_level: int | None = Field(None, ge=0, le=5)
    order_quantity: int | None = Field(None, ge=1, le=50)
    max_eta_minutes: int | None = Field(None, ge=1, le=300)
    available_only: bool = True
    limit: int = Field(10, ge=1, le=50)
    offset: int = Field(0, ge=0)


class CartAddRequest(ApiModel):
    dish_id: str = Field(pattern=r"^D\d{4}$")
    quantity: int = Field(1, ge=1, le=50)
    hard_budget: int | None = Field(None, ge=0, le=100000)
    request_allergens: list[str] = Field(default_factory=list, max_length=20)
    dietary_preference: Diet | None = None
    max_eta_minutes: int | None = Field(None, ge=1, le=300)


class CartUpdateRequest(ApiModel):
    quantity: int = Field(ge=1, le=50)


class PlaceOrderRequest(ApiModel):
    confirmation_id: str = Field(min_length=20, max_length=100)
    idempotency_key: str = Field(min_length=8, max_length=100)
    high_value_confirmation_id: str | None = Field(None, min_length=20, max_length=100)


class DishResult(ApiModel):
    id: str
    restaurant_id: str
    name: str
    veg_type: str
    jain_friendly: bool
    spice_level: int
    allergens: list[str]
    price: float
    prep_minutes: int
    rating: float
    eta_minutes: int | None = None


class RestaurantResult(ApiModel):
    id: str
    name: str
    city: str
    cuisine: str
    rating: float
    open_hours: str
    available: bool
    distance_km: float | None = None
    matching_dishes: list[DishResult]


class CartItemResult(ApiModel):
    id: UUID
    dish_id: str
    dish_name: str
    restaurant_id: str
    quantity: int
    unit_price: float
    spice_level: int
    line_total: float
    allergens: list[str]
    veg_type: str


class CartResult(ApiModel):
    id: UUID
    version: int
    items: list[CartItemResult]
    subtotal: float
    service_fee: float
    delivery_fee: float
    tax: float
    total: float
    hard_budget: int | None
    remaining_budget: float | None
    estimated_delivery_minutes: int | None
    validation_status: Literal["valid", "invalid"]
    warnings: list[str]


class PreviewResult(ApiModel):
    cart: CartResult
    delivery_address: dict[str, Any]
    confirmation_id: str
    expires_at: datetime
    additional_confirmation_required: bool


class OrderResult(ApiModel):
    id: UUID
    status: OrderStatus
    total: float
    estimated_delivery_at: datetime
    created_at: datetime
    history: list[dict[str, Any]]


class ChatRequest(ApiModel):
    conversation_id: UUID | None = None
    request_id: UUID | None = None
    message: str = Field(min_length=1, max_length=2000)


class ChatResponse(ApiModel):
    conversation_id: UUID
    message: str
    recommendations: list[RestaurantResult] = Field(default_factory=list)
    tool_trace: list[dict[str, Any]] = Field(default_factory=list)
    asks_confirmation: bool = False
    asks_clarification: bool = False
    preview: PreviewResult | None = None
    cart: CartResult | None = None
    order_id: UUID | None = None
    order_status: OrderStatus | None = None
    show_orders: bool = False
    constraints: dict[str, Any] = Field(default_factory=dict)
    provider_used: str = "deterministic"

