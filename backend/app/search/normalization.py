import re
import unicodedata

SPELLINGS = {
    "piza": "pizza",
    "biriyani": "biryani",
    "panner": "paneer",
    "chiken": "chicken",
    "dosai": "dosa",
    "biriani": "biryani",
}


def normalize_query(value: str) -> str:
    normalized = " ".join(unicodedata.normalize("NFKC", value).casefold().split())
    return re.sub(r"\b\w+\b", lambda match: SPELLINGS.get(match.group(), match.group()), normalized)


# Reviewed base names in the official catalogue. Only whole validated names feed embeddings.
FOOD_NAMES = frozenset(
    name.casefold()
    for name in (
        "Aloo Paratha",
        "Bhel Puri",
        "Butter Chicken",
        "Chettinad Chicken",
        "Chicken Kathi Roll",
        "Chilli Paneer",
        "Chocolate Brownie",
        "Chole Bhature",
        "Crab Masala",
        "Dabeli",
        "Dal Makhani",
        "Egg Biryani",
        "Egg Fried Rice",
        "Fish Fry",
        "Fruit Custard",
        "Grilled Chicken Bowl",
        "Gulab Jamun",
        "Hyderabadi Chicken Biryani",
        "Idli Sambar",
        "Jeera Rice",
        "Kadai Paneer",
        "Kung Pao Chicken",
        "Lemon Rice",
        "Masala Dosa",
        "Medu Vada",
        "Millet Khichdi",
        "Mutton Biryani",
        "Mysore Masala Dosa",
        "Paneer Biryani",
        "Paneer Butter Masala",
        "Paneer Tikka Salad",
        "Pani Puri",
        "Pav Bhaji",
        "Peanut Chikki",
        "Prawn Curry",
        "Quinoa Salad",
        "Rasmalai",
        "Rava Upma",
        "Rogan Josh",
        "Schezwan Fried Rice",
        "Sprouts Chaat",
        "Vada Pav",
        "Veg Dum Biryani",
        "Veg Hakka Noodles",
        "Veg Manchurian",
        "Veg Thali (Coastal)",
    )
)


def verified_food_name(name: str) -> str:
    base = re.sub(r"\s+\((regular|combo|special|large)\)$", "", normalize_query(name))
    return base if base in FOOD_NAMES else ""


def public_food_query(query: str) -> bool:
    """Only cache reviewed food vocabulary, avoiding arbitrary user text."""
    vocabulary = {token for name in FOOD_NAMES for token in re.findall(r"\w+", name)}
    vocabulary.update(
        {
            "vegetarian",
            "veg",
            "jain",
            "nonveg",
            "egg",
            "breakfast",
            "lunch",
            "dinner",
            "snacks",
            "south",
            "north",
            "indian",
            "healthy",
            "chinese",
            "seafood",
            "street",
            "food",
            "desserts",
            "pizza",
        }
    )
    tokens = re.findall(r"\w+", query)
    return bool(tokens) and all(token in vocabulary for token in tokens)
