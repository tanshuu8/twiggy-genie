from collections.abc import Iterable
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field

from app.core.identity import Diet, normalize_allergen
from app.guardrails.decisions import PolicyDecision
from app.schemas.identity import Allergens


class SpendingLimit(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    limit_paise: Annotated[int, Field(strict=True, ge=0, le=999_999_999_999)]
    comparison: Literal["under", "up_to"] = "up_to"

    @property
    def maximum_paise(self) -> int:
        return self.limit_paise - (self.comparison == "under")


def tighter(*limits: SpendingLimit | None) -> SpendingLimit | None:
    present = (limit for limit in limits if limit is not None)
    return min(present, key=lambda limit: limit.maximum_paise, default=None)


# Each successive profile adds allowed dishes to the preceding set.
DIET_ORDER = (Diet.JAIN, Diet.VEG, Diet.EGGETARIAN, Diet.NONVEG)


def narrow_diet(*diets: Diet | None) -> Diet | None:
    return next((diet for diet in DIET_ORDER if diet in diets), None)


def merge_allergens(*groups: Iterable[str]) -> frozenset[str]:
    return frozenset(normalize_allergen(tag) for group in groups for tag in group)


class RequestConstraints(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    diet: Diet | None = None
    exclude_allergens: Allergens = Field(default_factory=list)
    order_budget: SpendingLimit | None = None
    item_budget: SpendingLimit | None = None

    def narrowed(self, extra: Self | None) -> Self:
        if extra is None:
            return self
        exclusions = merge_allergens(self.exclude_allergens, extra.exclude_allergens)
        if len(exclusions) > 30:
            PolicyDecision(
                "allergens",
                "too_many_allergen_restrictions",
                "A cart can store up to 30 temporary allergen restrictions.",
                "review_restrictions",
                status=422,
            ).enforce("update_cart_constraints")
        return type(self)(
            diet=narrow_diet(self.diet, extra.diet),
            exclude_allergens=sorted(exclusions),
            order_budget=tighter(self.order_budget, extra.order_budget),
            item_budget=tighter(self.item_budget, extra.item_budget),
        )


class BudgetRevision(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    limit: SpendingLimit
    profile_budget_paise: int | None
