from sqlalchemy.ext.asyncio import AsyncSession

from app.core.identity import CITY_LOCATIONS, AccountType, TokenPurpose, UserContext
from app.models.identity import Address, User, UserProfile
from app.schemas.identity import EvaluationProfile
from app.services.accounts import issue_api_token
from app.services.profiles import replace_allergens, to_paise


async def create_evaluation_identity(db: AsyncSession, data: EvaluationProfile, ttl: int) -> str:
    user = User(full_name="Evaluation user", account_type=AccountType.EVALUATION)
    db.add(user)
    await db.flush()
    db.add(
        UserProfile(
            user_id=user.id, diet=data.diet, city=data.city, budget_paise=to_paise(data.budget)
        )
    )
    await replace_allergens(db, user.id, data.allergens)
    supplied = data.address
    latitude, longitude = CITY_LOCATIONS[data.city]
    source = "evaluation_city_reference"
    if supplied is not None and supplied.latitude is not None and supplied.longitude is not None:
        latitude, longitude = supplied.latitude, supplied.longitude
        source = "manual"
    db.add(
        Address(
            user_id=user.id,
            label=supplied.label if supplied else "Evaluation destination",
            details=supplied.details if supplied else f"Approximate city reference in {data.city}",
            postal_code=supplied.postal_code if supplied else None,
            city=data.city,
            latitude=latitude,
            longitude=longitude,
            coordinate_source=source,
            is_default=True,
        )
    )
    _, raw = await issue_api_token(
        db, UserContext(user.id, AccountType.EVALUATION), TokenPurpose.EVALUATION, "Evaluation", ttl
    )
    await db.commit()
    return raw
