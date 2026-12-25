from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from app.guardrails.context import RequestConstraints, SpendingLimit
from app.models.commerce import OrderStatus
from app.schemas.catalog import AvailabilityStatus, CatalogueId
from app.schemas.identity import Input

type Quantity = Annotated[int, Field(strict=True, ge=1, le=99)]
type ApprovalSecret = Annotated[str, StringConstraints(min_length=1, max_length=100)]


class Destination(Input):
    address_id: UUID | None = None


class CartRequest(Destination):
    constraints: RequestConstraints | None = None


class AddItem(CartRequest):
    dish_id: CatalogueId
    quantity: Quantity = 1


class SwitchRestaurant(AddItem):
    cart_id: UUID
    cart_version: int = Field(strict=True, ge=0)


class UpdateItem(CartRequest):
    quantity: Quantity


class ReplaceItem(CartRequest):
    dish_id: CatalogueId
    quantity: Quantity | None = None


class ConfirmationRequest(Input):
    confirmation_id: ApprovalSecret | None = None


class HighValueRequest(ConfirmationRequest):
    expected_total_paise: int = Field(strict=True, ge=0)


class HighValueApprovalRequest(HighValueRequest):
    warning_id: ApprovalSecret | None = None


class PlaceOrderRequest(ConfirmationRequest):
    approval_id: ApprovalSecret | None = None


class BudgetRevisionRequest(Destination):
    cart_version: int = Field(strict=True, ge=0)
    expected_total_paise: int = Field(strict=True, ge=0)
    approved_limit: SpendingLimit


class HistoryQuery(Input):
    page: int = Field(default=1, ge=1, le=100000)
    page_size: int = Field(default=20, ge=1, le=100)


class Pricing(BaseModel):
    subtotal_paise: int
    delivery_paise: int
    additional_paise: int
    total_paise: int
    currency: Literal["INR"] = "INR"


class BudgetStatus(BaseModel):
    status: Literal["within_budget", "over_budget", "not_set"]
    budget_paise: int | None
    remaining_paise: int | None
    comparison: Literal["under", "up_to"] | None = None


class DeliveryAddress(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    label: str
    details: str
    city: str
    postal_code: str | None
    latitude: float | None
    longitude: float | None
    coordinate_source: str | None


class RestaurantSummary(BaseModel):
    id: str
    name: str


class CartRestaurant(RestaurantSummary):
    city: str
    availability: AvailabilityStatus


class CommerceLine(BaseModel):
    id: UUID
    dish_id: str
    name: str
    quantity: int
    unit_price_paise: int
    line_total_paise: int
    preparation_minutes: int


class CartView(BaseModel):
    id: UUID | None
    version: int
    restaurant: CartRestaurant | None
    items: list[CommerceLine]
    pricing: Pricing
    budget: BudgetStatus
    eta_minutes: int | None
    constraints: RequestConstraints = Field(default_factory=RequestConstraints)


class OrderPreview(BaseModel):
    confirmation_id: str
    cart_version: int
    restaurant: CartRestaurant
    items: list[CommerceLine]
    pricing: Pricing
    budget: BudgetStatus
    delivery_address: DeliveryAddress
    eta_minutes: int | None
    expires_at: datetime
    additional_confirmation_required: bool
    constraints: RequestConstraints = Field(default_factory=RequestConstraints)


class HighValueWarning(BaseModel):
    state: Literal["awaiting_high_value_approval"] = "awaiting_high_value_approval"
    message: Literal["This order exceeds ₹2,000. Review and approve the displayed total again."] = (
        "This order exceeds ₹2,000. Review and approve the displayed total again."
    )
    total_paise: int
    expires_at: datetime
    warning_id: str


class HighValueApproval(BaseModel):
    approval_id: str
    expires_at: datetime


class OrderView(BaseModel):
    id: UUID
    status: OrderStatus
    placed_at: datetime
    restaurant: RestaurantSummary
    items: list[CommerceLine]
    delivery_address: DeliveryAddress
    pricing: Pricing
    budget: BudgetStatus
    eta_minutes: int | None


class TimelineEvent(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    status: OrderStatus
    occurred_at: datetime
    recorded_at: datetime


class Tracking(BaseModel):
    order_id: UUID
    status: OrderStatus
    simulated: Literal[True] = True
    next_transition_at: datetime | None
    events: list[TimelineEvent]
