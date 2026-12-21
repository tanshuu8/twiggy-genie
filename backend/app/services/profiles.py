from decimal import Decimal
from uuid import UUID

from sqlalchemy import delete, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.exceptions import HTTPException

from app.core.identity import UserContext
from app.guardrails.confirmation import invalidate_user_previews
from app.models.commerce import Cart
from app.models.identity import Allergen, User, UserAllergen, UserProfile, utc_now
from app.schemas.identity import ProfileResponse, ProfileUpdate


def to_paise(budget: Decimal) -> int:
    return int(budget * 100)


async def lock_user(db: AsyncSession, user_id: UUID) -> User:
    user = await db.scalar(select(User).where(User.id == user_id, User.is_active).with_for_update())
    if user is None:
        raise HTTPException(401)
    return user


async def replace_allergens(db: AsyncSession, user_id: UUID, names: list[str]) -> None:
    await db.execute(delete(UserAllergen).where(UserAllergen.user_id == user_id))
    if names:
        names = sorted(set(names))
        await db.execute(
            insert(Allergen)
            .values([{"name": name} for name in names])
            .on_conflict_do_nothing(index_elements=[Allergen.name])
        )
        ids = await db.scalars(select(Allergen.id).where(Allergen.name.in_(names)))
        db.add_all(UserAllergen(user_id=user_id, allergen_id=allergen_id) for allergen_id in ids)


async def read_profile(db: AsyncSession, context: UserContext) -> ProfileResponse:
    # Read the name, profile and declarations from a single statement snapshot.
    result = (
        await db.execute(
            select(User.full_name, UserProfile, Allergen.name)
            .join(UserProfile, UserProfile.user_id == User.id)
            .outerjoin(UserAllergen, UserAllergen.user_id == User.id)
            .outerjoin(Allergen, Allergen.id == UserAllergen.allergen_id)
            .where(User.id == context.user_id, User.is_active)
            .order_by(Allergen.name)
        )
    ).all()
    if not result:
        raise HTTPException(404)
    full_name, profile, _ = result[0]
    return ProfileResponse(
        full_name=full_name,
        city=profile.city,
        diet=profile.diet,
        allergens=[name for _, _, name in result if name is not None],
        budget=Decimal(profile.budget_paise).scaleb(-2)
        if profile.budget_paise is not None
        else None,
        preferred_spice_level=profile.preferred_spice_level,
        preferred_cuisines=profile.preferred_cuisines,
    )


async def update_profile(
    db: AsyncSession, context: UserContext, changes: ProfileUpdate
) -> ProfileResponse:
    user = await lock_user(db, context.user_id)
    profile = await db.get(UserProfile, user.id)
    previous = await read_profile(db, context) if profile is not None else None
    if profile is None:
        profile = UserProfile(user_id=user.id)
        db.add(profile)
    fields = changes.model_dump(exclude_unset=True)
    if "full_name" in fields:
        user.full_name = fields.pop("full_name")
    if "allergens" in fields:
        await replace_allergens(db, user.id, fields.pop("allergens"))
    if "budget" in fields:
        budget = fields.pop("budget")
        profile.budget_paise = to_paise(budget) if budget is not None else None
    for key, value in fields.items():
        setattr(profile, key, list(dict.fromkeys(value)) if key == "preferred_cuisines" else value)
    profile.updated_at = utc_now()
    await db.flush()
    result = await read_profile(db, context)
    if previous is not None and (
        previous.diet != result.diet
        or previous.allergens != result.allergens
        or previous.city != result.city
        or previous.budget != result.budget
    ):
        await invalidate_user_previews(db, context.user_id, utc_now())
    if previous is not None and previous.budget != result.budget:
        await db.execute(
            update(Cart).where(Cart.user_id == context.user_id).values(budget_revision=None)
        )
    await db.commit()
    return result
