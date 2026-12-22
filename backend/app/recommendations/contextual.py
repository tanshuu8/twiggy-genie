from datetime import datetime

from app.recommendations.schemas import MealPeriod
from app.search.normalization import verified_food_name
from app.services.catalog_rules import LOCAL_ZONE

PERIODS: tuple[MealPeriod, ...] = ("breakfast", "lunch", "evening_snacks", "dinner", "late_night")
MEAL_FOODS = {
    "breakfast": {
        "idli sambar",
        "rava upma",
        "masala dosa",
        "mysore masala dosa",
        "medu vada",
        "aloo paratha",
    },
    "lunch": {
        "veg thali (coastal)",
        "dal makhani",
        "millet khichdi",
        "jeera rice",
        "lemon rice",
        "chole bhature",
        "veg dum biryani",
        "paneer biryani",
        "hyderabadi chicken biryani",
        "mutton biryani",
        "egg biryani",
        "grilled chicken bowl",
    },
    "evening_snacks": {
        "bhel puri",
        "pani puri",
        "vada pav",
        "dabeli",
        "pav bhaji",
        "sprouts chaat",
        "peanut chikki",
        "chilli paneer",
        "chicken kathi roll",
    },
    "dinner": {
        "dal makhani",
        "paneer butter masala",
        "kadai paneer",
        "butter chicken",
        "chettinad chicken",
        "rogan josh",
        "veg hakka noodles",
        "veg manchurian",
        "prawn curry",
        "veg dum biryani",
        "paneer biryani",
        "hyderabadi chicken biryani",
    },
    "late_night": {
        "millet khichdi",
        "lemon rice",
        "vada pav",
        "fruit custard",
        "quinoa salad",
        "sprouts chaat",
        "chicken kathi roll",
    },
}


def meal_period(now: datetime, starts: list[int]) -> MealPeriod:
    hour = now.astimezone(LOCAL_ZONE).hour
    return next(
        (
            period
            for start, period in reversed(list(zip(starts, PERIODS, strict=True)))
            if hour >= start
        ),
        "late_night",
    )


def meal_match(name: str, period: MealPeriod) -> bool:
    return verified_food_name(name) in MEAL_FOODS[period]
