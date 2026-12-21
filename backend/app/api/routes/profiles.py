from uuid import UUID

from fastapi import APIRouter, Depends

from app.api.identity import CookieMutation, CookieUser, Db, no_store
from app.schemas.identity import (
    AddressCreate,
    AddressResponse,
    AddressUpdate,
    ProfileResponse,
    ProfileUpdate,
)
from app.services import addresses, profiles

router = APIRouter(tags=["profile"], dependencies=[Depends(no_store)])


@router.get("/profile")
async def profile(db: Db, user: CookieUser) -> ProfileResponse:
    return await profiles.read_profile(db, user)


@router.patch("/profile")
async def update_profile(data: ProfileUpdate, db: Db, user: CookieMutation) -> ProfileResponse:
    return await profiles.update_profile(db, user, data)


@router.get("/addresses")
async def list_addresses(db: Db, user: CookieUser) -> list[AddressResponse]:
    return [AddressResponse.model_validate(row) for row in await addresses.list_addresses(db, user)]


@router.post("/addresses", status_code=201)
async def create_address(data: AddressCreate, db: Db, user: CookieMutation) -> AddressResponse:
    return AddressResponse.model_validate(await addresses.create_address(db, user, data))


@router.get("/addresses/{address_id}")
async def read_address(address_id: UUID, db: Db, user: CookieUser) -> AddressResponse:
    return AddressResponse.model_validate(await addresses.read_address(db, user, address_id))


@router.patch("/addresses/{address_id}")
async def update_address(
    address_id: UUID, data: AddressUpdate, db: Db, user: CookieMutation
) -> AddressResponse:
    return AddressResponse.model_validate(
        await addresses.update_address(db, user, address_id, data)
    )


@router.delete("/addresses/{address_id}", status_code=204)
async def delete_address(address_id: UUID, db: Db, user: CookieMutation) -> None:
    await addresses.delete_address(db, user, address_id)
