from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.exceptions import HTTPException

from app.core.identity import UserContext
from app.guardrails.confirmation import invalidate_user_previews
from app.models.identity import Address, utc_now
from app.schemas.identity import AddressCreate, AddressUpdate
from app.services.profiles import lock_user


async def read_address(db: AsyncSession, context: UserContext, address_id: UUID) -> Address:
    address = await db.scalar(
        select(Address).where(Address.id == address_id, Address.user_id == context.user_id)
    )
    if address is None:
        raise HTTPException(404)
    return address


async def list_addresses(db: AsyncSession, context: UserContext) -> list[Address]:
    return list(
        await db.scalars(
            select(Address)
            .where(Address.user_id == context.user_id)
            .order_by(Address.is_default.desc(), Address.created_at, Address.id)
        )
    )


async def default_address(db: AsyncSession, context: UserContext) -> Address | None:
    return await db.scalar(
        select(Address).where(Address.user_id == context.user_id, Address.is_default)
    )


async def clear_default(db: AsyncSession, user_id: UUID) -> None:
    await db.execute(
        update(Address)
        .where(Address.user_id == user_id, Address.is_default)
        .values(is_default=False)
    )
    await invalidate_user_previews(db, user_id, utc_now(), default_only=True)


async def create_address(db: AsyncSession, context: UserContext, data: AddressCreate) -> Address:
    await lock_user(db, context.user_id)
    make_default = data.is_default
    if make_default is None:
        existing = await db.scalar(
            select(Address.id).where(Address.user_id == context.user_id).limit(1)
        )
        make_default = existing is None
    if make_default:
        await clear_default(db, context.user_id)
    address = Address(
        user_id=context.user_id,
        coordinate_source="manual" if data.latitude is not None else None,
        **data.model_dump(exclude={"is_default"}),
        is_default=make_default,
    )
    db.add(address)
    await db.commit()
    return address


async def update_address(
    db: AsyncSession, context: UserContext, address_id: UUID, data: AddressUpdate
) -> Address:
    await lock_user(db, context.user_id)
    address = await read_address(db, context, address_id)
    fields = data.model_dump(exclude_unset=True)
    if fields.get("is_default") and not address.is_default:
        await clear_default(db, context.user_id)
    if "latitude" in fields:
        address.coordinate_source = "manual" if data.latitude is not None else None
    elif any(
        fields[key] != getattr(address, key)
        for key in fields.keys() & {"city", "details", "postal_code"}
    ):
        # A changed street address cannot keep coordinates silently from the old address.
        address.latitude = None
        address.longitude = None
        address.coordinate_source = None
    for key, value in fields.items():
        setattr(address, key, value)
    await db.commit()
    return address


async def delete_address(db: AsyncSession, context: UserContext, address_id: UUID) -> None:
    await lock_user(db, context.user_id)
    await db.delete(await read_address(db, context, address_id))
    await db.commit()
