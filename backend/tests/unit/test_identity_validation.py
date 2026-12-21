from decimal import Decimal

import pytest
from pydantic import ValidationError

from app.core.config import Settings
from app.core.identity import normalize_allergen
from app.schemas.identity import AddressUpdate, EvaluationProfile, ProfileUpdate
from app.services.accounts import csrf_for_session, token_digest
from app.services.profiles import to_paise


def test_normalization_preserves_unknown_allergies_and_normalizes_cities() -> None:
    data = ProfileUpdate(
        city="  New Delhi ", allergens=[" Tree-Nuts  ", " sesame seed ", "tree_nut"]
    )
    assert data.city == "Delhi"
    assert data.allergens == ["tree_nut", "sesame seed"]
    with pytest.raises(ValueError):
        normalize_allergen("peanut\x00")


@pytest.mark.parametrize("value,paise", [("0", 0), ("0.01", 1), ("499.99", 49999)])
def test_decimal_conversion(value: str, paise: int) -> None:
    assert to_paise(Decimal(value)) == paise


def test_coordinate_pair_patch_and_evaluation_city_match() -> None:
    with pytest.raises(ValidationError):
        AddressUpdate(latitude=None)
    with pytest.raises(ValidationError):
        EvaluationProfile(
            city="Pune",
            diet="jain",
            budget=500,
            allergens=[],
            address={"label": "Home", "details": "Synthetic address", "city": "Delhi"},
        )


def test_csrf_is_session_bound_and_cookie_config_validated() -> None:
    assert csrf_for_session("one") != csrf_for_session("two")
    assert csrf_for_session("one") != token_digest("one").hex()
    assert Settings(_env_file=None, app_environment="production").secure_auth_cookie
    with pytest.raises(ValidationError):
        Settings(_env_file=None, app_environment="local", auth_cookie_samesite="none")
