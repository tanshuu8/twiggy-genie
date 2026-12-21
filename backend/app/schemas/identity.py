from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import (
    AfterValidator,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    EmailStr,
    Field,
    SecretStr,
    StringConstraints,
    model_validator,
)

from app.core.identity import (
    AccountType,
    City,
    Cuisine,
    Diet,
    TokenPurpose,
    normalize_allergen,
    normalize_city,
)

type CityInput = Annotated[City, BeforeValidator(normalize_city)]
type FullName = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)
]
type Label = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=60)]
type AddressDetails = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)
]
type PostalCode = Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^[0-9]{6}$")]
type Latitude = Annotated[float, Field(ge=-90, le=90, allow_inf_nan=False)]
type Longitude = Annotated[float, Field(ge=-180, le=180, allow_inf_nan=False)]
type Rupees = Annotated[Decimal, Field(ge=0, max_digits=12, decimal_places=2, allow_inf_nan=False)]
type Allergens = Annotated[
    list[Annotated[str, StringConstraints(max_length=100), AfterValidator(normalize_allergen)]],
    Field(max_length=30),
    AfterValidator(lambda values: list(dict.fromkeys(values))),
]
type PreferredCuisines = Annotated[list[Cuisine], Field(max_length=8)]
type SpiceLevel = Annotated[int, Field(ge=0, le=5, strict=True)]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)


class SignUp(Input):
    email: EmailStr
    full_name: FullName
    password: SecretStr = Field(min_length=15, max_length=128)


class Login(Input):
    email: EmailStr
    password: SecretStr = Field(min_length=1, max_length=128)


class PublicUser(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    email: EmailStr | None
    full_name: str
    account_type: AccountType


class BrowserSessionResponse(BaseModel):
    user: PublicUser
    csrf_token: str


class ProfileUpdate(Input):
    full_name: FullName | None = None
    city: CityInput | None = None
    diet: Diet | None = None
    allergens: Allergens | None = None
    budget: Rupees | None = None
    preferred_spice_level: SpiceLevel | None = None
    preferred_cuisines: PreferredCuisines | None = None

    @model_validator(mode="after")
    def validate_non_nullable_fields(self) -> Self:
        for field in ("full_name", "allergens", "preferred_cuisines"):
            if field in self.model_fields_set and getattr(self, field) is None:
                raise ValueError(f"{field} cannot be null")
        return self


class ProfileResponse(BaseModel):
    full_name: str
    city: City | None
    diet: Diet | None
    allergens: list[str]
    budget: Decimal | None
    preferred_spice_level: int | None
    preferred_cuisines: list[Cuisine]


class AddressFields(Input):
    latitude: Latitude | None = None
    longitude: Longitude | None = None

    @model_validator(mode="after")
    def validate_coordinates(self) -> Self:
        if (self.latitude is None) != (self.longitude is None):
            raise ValueError("Provide latitude and longitude together")
        return self


class AddressCreate(AddressFields):
    label: Label
    details: AddressDetails
    city: CityInput
    postal_code: PostalCode | None = None
    is_default: bool | None = None


class AddressUpdate(AddressFields):
    label: Label | None = None
    details: AddressDetails | None = None
    city: CityInput | None = None
    postal_code: PostalCode | None = None
    is_default: bool | None = None

    @model_validator(mode="after")
    def validate_changed_fields(self) -> Self:
        for field in ("label", "details", "city", "is_default"):
            if field in self.model_fields_set and getattr(self, field) is None:
                raise ValueError(f"{field} cannot be null")
        if len(self.model_fields_set & {"latitude", "longitude"}) == 1:
            raise ValueError("Send both coordinate fields when updating coordinates")
        return self


class AddressResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    label: str
    details: str
    city: City
    postal_code: str | None
    latitude: float | None
    longitude: float | None
    coordinate_source: Literal["manual", "evaluation_city_reference"] | None
    is_default: bool
    created_at: datetime
    updated_at: datetime


class TokenCreate(Input):
    label: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]


class TokenMetadata(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    prefix: str
    label: str
    purpose: TokenPurpose
    created_at: datetime
    expires_at: datetime
    revoked_at: datetime | None
    last_used_at: datetime | None


class TokenCreated(BaseModel):
    token: str
    metadata: TokenMetadata


class EvaluationProfile(Input):
    diet: Diet
    allergens: Allergens
    city: CityInput
    budget: Rupees
    address: AddressCreate | None = None

    @model_validator(mode="after")
    def validate_address_city(self) -> Self:
        if self.address is not None and self.address.city != self.city:
            raise ValueError("Address city must match the evaluation profile city")
        return self


class EvaluationToken(BaseModel):
    token: str
