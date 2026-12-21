from dataclasses import dataclass
from typing import get_args

from sqlalchemy import Select, and_, false, func, literal, or_, select
from sqlalchemy.orm.util import AliasedClass
from sqlalchemy.sql.elements import ColumnElement

from app.core.identity import CATALOGUE_ALLERGENS, Diet
from app.guardrails.context import SpendingLimit
from app.guardrails.decisions import PolicyDecision
from app.models.catalog import Dish, DishAllergen
from app.models.identity import Allergen
from app.schemas.catalog import VegType

DIET_TYPES = {
    Diet.JAIN: ("veg",),
    Diet.VEG: ("veg",),
    Diet.EGGETARIAN: ("veg", "egg"),
    Diet.NONVEG: get_args(VegType.__value__),
}


def allergen_tag_query(dish_id: ColumnElement[str]) -> Select[tuple[str]]:
    return select(DishAllergen.dish_id).join(Allergen).where(DishAllergen.dish_id == dish_id)


def diet_eligibility(
    diet: Diet | None, dish: type[Dish] | AliasedClass[Dish] = Dish
) -> ColumnElement[bool]:
    egg = allergen_tag_query(dish.id).where(Allergen.name == "egg").exists()
    valid = and_(
        dish.veg_type.in_(DIET_TYPES[Diet.NONVEG]),
        dish.jain_friendly.is_not(None),
        or_(~dish.jain_friendly, dish.veg_type == "veg"),
        or_(
            ~dish.allergen_metadata_known,
            and_(dish.veg_type != "veg", dish.veg_type != "egg"),
            and_(dish.veg_type == "veg", ~egg),
            and_(dish.veg_type == "egg", egg),
        ),
    )
    match = dish.veg_type.in_(DIET_TYPES.get(diet, DIET_TYPES[Diet.NONVEG]))
    if diet == Diet.JAIN:
        match = and_(match, dish.jain_friendly)
    return func.coalesce(valid & match, false())


@dataclass(frozen=True, slots=True)
class AllergenChecks:
    known: ColumnElement[bool]
    conflict: ColumnElement[bool]


def allergen_checks(exclusions: frozenset[str]) -> AllergenChecks:
    if not exclusions:
        return AllergenChecks(literal(True), literal(False))
    known_tags = frozenset(CATALOGUE_ALLERGENS)
    tags = allergen_tag_query(Dish.id)
    if exclusions - known_tags:
        known = literal(False)
    else:
        known = (
            Dish.allergen_metadata_known
            & ~tags.where(Allergen.name.not_in(sorted(known_tags))).exists()
        )
    conflict = tags.where(Allergen.name.in_(sorted(exclusions & known_tags))).exists()
    return AllergenChecks(known, conflict)


def dish_decision(
    *, diet_ok: bool, allergen_info_known: bool, allergen_conflict: bool, available: bool
) -> PolicyDecision:
    if not available:
        return PolicyDecision(
            "availability", "dish_unavailable", "This dish is unavailable.", "select_alternative"
        )
    if not diet_ok:
        return PolicyDecision(
            "diet",
            "diet_violation",
            "This dish cannot satisfy your dietary restrictions.",
            "select_alternative",
        )
    if allergen_conflict:
        return PolicyDecision(
            "allergens",
            "allergen_conflict",
            "This dish lists an allergen that conflicts with your restrictions.",
            "select_alternative",
        )
    if not allergen_info_known:
        return PolicyDecision(
            "allergens",
            "allergen_information_unknown",
            "The catalogue cannot establish compatibility with your allergy restrictions.",
            "select_alternative",
        )
    return PolicyDecision("dish_eligibility")


def delivery_decision(availability: str, city: str | None, restaurant_city: str) -> PolicyDecision:
    if availability != "open":
        return PolicyDecision(
            "availability",
            "restaurant_unavailable",
            "The restaurant is closed or its hours are unavailable.",
            "select_alternative",
        )
    if city != restaurant_city:
        return PolicyDecision(
            "location",
            "delivery_city_mismatch",
            "Choose a delivery location in the restaurant's city.",
            "choose_delivery_address",
        )
    return PolicyDecision("delivery_eligibility")


def budget_decision(
    total_paise: int, limit: SpendingLimit | None, scope: str = "order"
) -> PolicyDecision:
    if limit is None or total_paise <= limit.maximum_paise:
        return PolicyDecision("budget")
    return PolicyDecision(
        "budget",
        "budget_exceeded",
        "The amount exceeds the applicable spending limit.",
        "reduce_cart_or_approve_budget_revision" if scope == "order" else "select_alternative",
        (
            ("limit_paise", limit.limit_paise),
            ("maximum_payable_paise", limit.maximum_paise),
            ("current_total_paise", total_paise),
            ("excess_paise", total_paise - limit.maximum_paise),
            ("comparison", limit.comparison),
            ("scope", scope),
        ),
    )
