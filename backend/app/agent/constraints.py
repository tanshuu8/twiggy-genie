import re
from decimal import Decimal

from app.agent.schemas import Intent
from app.core.identity import CITY_ALIASES, Diet
from app.guardrails.context import RequestConstraints, SpendingLimit

APPROVE = re.compile(
    r"(?:yes|yes please|yes confirm|confirm|confirm order|confirm the order|place it|"
    r"place the order|i approve|approved|haan|han|ha|haan karo|haan kar do|"
    r"haan confirm karo|haan order karo|theek hai|thik hai|ok confirm)"
)
DECLINE = re.compile(r"(?:no|no thanks|not now|decline|nah|nahi|nahin|mat karo|nope)")
HINGLISH = re.compile(r"\b(bhai|kuch|dikhao|dikha|wala|karo|haan|nahi|mujhe|chahiye|sasta|kam)\b")
AMOUNT = re.compile(
    r"\b(under|below|less than|up to|at most|within|no more than|budget(?: of| is(?: now)?)?)\s*"
    r"(?:₹\s*|rs\.?\s*|inr\s*)?((?:\d{1,3}(?:,\d{3}){1,2}|\d{1,7})(?:\.\d{1,2})?)\b"
)
ETA = re.compile(r"\b(?:within|under|in)\s+(\d{1,3})\s*(?:minutes?|mins?)\b")
TIME_UNIT = re.compile(r"^\s*(?:minutes?|mins?|hours?|hrs?)\b")
ORDINALS = {
    "first": 0,
    "second": 1,
    "third": 2,
    "fourth": 3,
    "fifth": 4,
    "1st": 0,
    "2nd": 1,
    "3rd": 2,
    "4th": 3,
    "5th": 4,
    "pehla": 0,
    "dusra": 1,
    "teesra": 2,
}
ALLERGEN = re.compile(
    r"\b(?:no|without|exclude|avoid)\s+(peanuts?|groundnuts?|dairy|milk|eggs?|"
    r"gluten|soy|soya|shellfish|tree nuts?|sesame)\b"
)
INGREDIENT_EXCLUSION = re.compile(
    r"\b(?:no|without|exclude|avoid)\s+(onions?|garlic|tomatoes?|potato(?:es)?|"
    r"mushrooms?|coriander|cilantro|ginger|paneer|chilli(?:es)?|chili(?:es)?)\b"
)
NUMBER_WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "ek": 1, "do": 2}
WRITE_WORDS = {
    "add": r"\b(add|put|order|mangao|daal|dalo)\b",
    "quantity": r"\b(make|quantity|change|increase|decrease|actually|just|sirf|kar)\b",
    "remove": r"\b(remove|delete|hatao|hata)\b",
    "replace": r"\b(swap|replace|instead|badlo|badal)\b",
    "clear": r"\b(clear|empty)\s+(?:(?:my|the|whole|entire)\s+)?(?:cart|basket)\b",
    "cancel": r"\b(cancel|radd)\b",
    "reorder": r"\b(reorder|order.*again|repeat.*order|phir.*order)\b",
}


def words(message: str) -> str:
    return " ".join(message.casefold().strip().rstrip(".!?।").split())


def consent(message: str) -> str:
    clean = words(message)
    if APPROVE.fullmatch(clean):
        return "approve"
    if DECLINE.fullmatch(clean):
        return "decline"
    # A message containing an edit or distinct topic returns to planning.
    if any(re.search(pattern, clean) for pattern in WRITE_WORDS.values()) or re.search(
        r"\b(find|show|search|recommend|menu|different|instead|switch|track|budget|address)\b",
        clean,
    ):
        return "change"
    return "ambiguous"


def ordinal(reference: str) -> int | None:
    return next(
        (
            ORDINALS[word]
            for word in re.findall(r"\b\w+\b", reference.casefold())
            if word in ORDINALS
        ),
        None,
    )


def authorized_mutation(action: str, message: str) -> bool:
    clean = words(message)
    if re.match(r"(?:what if|what happens|what would|how do|how would|suppose|imagine)\b", clean):
        return False
    if re.search(
        r"\b(?:don.t|do not|never|without|mat)\s+"
        r"(?:add|put|remove|swap|replace|clear|cancel|change|place|order|reorder|increase|decrease)\b",
        clean,
    ):
        return False
    return bool(re.search(WRITE_WORDS[action], clean))


def local_intent(message: str, *, pending_edit: bool = False) -> Intent | None:
    clean = words(message)
    if consent(clean) in {"approve", "decline"} or re.fullmatch(
        r"hi|hello|hey|namaste|thanks|thank you", clean
    ):
        return Intent(action="question")
    quantity = None
    match = re.search(
        r"\b(?:make (?:it|that)|actually(?: just)?|just|quantity(?: to)?|sirf)\s+(\w+)\b", clean
    )
    if match:
        token = match[1]
        quantity = int(token) if token.isdigit() and len(token) <= 2 else NUMBER_WORDS.get(token)
        if quantity in range(1, 100):
            return Intent(action="quantity", quantity=quantity, checkout_after=pending_edit)
    if authorized_mutation("reorder", clean):
        return Intent(action="reorder")
    if authorized_mutation("clear", clean):
        return Intent(action="clear")
    if authorized_mutation("replace", clean) and re.search(r"\b(?:less spicy|mild)\b", clean):
        return Intent(action="replace", reference=clean[:100], checkout_after=pending_edit)
    if authorized_mutation("remove", clean):
        reference = re.split(r"\b(?:remove|delete|hatao|hata)\s+", clean, maxsplit=1)
        return Intent(action="remove", reference=reference[-1][:100], checkout_after=pending_edit)
    if authorized_mutation("add", clean) and ordinal(clean) is not None:
        return Intent(action="add", reference=clean[:100])
    if authorized_mutation("cancel", clean):
        return Intent(action="cancel", reference=clean[:100])
    if re.search(r"\b(track|order status|where.*order)\b", clean):
        return Intent(action="track", reference=clean[:100])
    if re.search(r"\b(my usual|last (?:meal|order)|what did i order last)\b", clean):
        return Intent(action="usual")
    if re.search(r"\b(order history|past orders|previous orders)\b", clean):
        return Intent(action="history")
    if re.search(
        r"\b(checkout|preview order|place my order|just order it|order my cart|order directly)\b",
        clean,
    ):
        return Intent(action="checkout")
    if re.search(r"\b(?:view|show|check|what.s in)\s+(?:my |the )?cart\b", clean):
        return Intent(action="cart")
    menu = re.fullmatch(r"(?:(?:show|view|open) )?(?:the )?menu(?: (?:for|at|of) (.+))?", clean)
    if menu:
        return Intent(action="menu", reference=menu[1][:100] if menu[1] else None)
    similar = re.match(
        r"(?:find |show |try )?(?:something |dishes? )?similar\b(?: to (.+))?", clean
    )
    if similar:
        reference = similar[1].split(" but ", 1)[0][:100] if similar[1] else None
        return Intent(action="similar", reference=reference)
    if clean in {
        "show more",
        "more",
        "something cheaper",
        "something less spicy",
        "same restaurant",
    }:
        return Intent(action="discover")
    if clean in {"surprise me", "recommend something", "what should i eat"}:
        return Intent(action="recommend")
    return None


def extract_explicit(message: str, intent: Intent) -> Intent:
    clean = words(message)
    amount = next(
        (match for match in AMOUNT.finditer(clean) if not TIME_UNIT.match(clean[match.end() :])),
        None,
    )
    budget = None
    if amount:
        budget = SpendingLimit(
            limit_paise=int(Decimal(amount[2].replace(",", "")) * 100),
            comparison="under" if amount[1] in {"under", "below", "less than"} else "up_to",
        )
    diet = None
    if re.search(r"\bjain\b", clean):
        diet = Diet.JAIN
    elif re.search(r"\beggetarian\b", clean):
        diet = Diet.EGGETARIAN
    elif re.search(r"(?<!non[- ])\b(?:veg|vegetarian)\b", clean):
        diet = Diet.VEG
    additions = RequestConstraints(
        diet=diet,
        exclude_allergens=ALLERGEN.findall(clean),
        item_budget=budget if re.search(r"\b(?:each|per (?:dish|item))\b", clean) else None,
        order_budget=budget if not re.search(r"\b(?:each|per (?:dish|item))\b", clean) else None,
    )
    eta = ETA.search(clean)
    city = next(
        (
            actual
            for alias, actual in CITY_ALIASES.items()
            if re.search(rf"\b{re.escape(alias)}\b", clean)
        ),
        None,
    )
    return intent.model_copy(
        update={
            "constraints": intent.constraints.narrowed(additions)
            if budget or diet or additions.exclude_allergens
            else intent.constraints,
            "excluded_ingredients": list(
                dict.fromkeys([*intent.excluded_ingredients, *INGREDIENT_EXCLUSION.findall(clean)])
            )[:10],
            "city": city or intent.city,
            "max_eta_minutes": int(eta[1]) if eta else intent.max_eta_minutes,
            "min_spice": 3
            if re.search(r"\bspicy\b", clean) and "less spicy" not in clean
            else intent.min_spice,
            "max_spice": 2
            if re.search(r"\b(?:less spicy|mild|kam spicy)\b", clean)
            else intent.max_spice,
        }
    )
