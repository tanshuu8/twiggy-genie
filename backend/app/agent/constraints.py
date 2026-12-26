import re
from decimal import Decimal
from typing import get_args

from app.agent.schemas import Intent
from app.core.identity import CITY_ALIASES, Cuisine, Diet
from app.guardrails.context import RequestConstraints, SpendingLimit

APPROVE = re.compile(
    r"(?:yes|yes please|yes confirm|confirm|confirm order|confirm the order|place it|"
    r"place the order|yes,? place the order|i approve|approved|haan|han|ha|haan karo|haan kar do|"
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
CHEAPER = re.compile(r"(?:(?:show|find)(?: me)? )?something cheaper")
REMOVE_ONE = re.compile(r"(?:remove|delete) (?:one|1)(?:(?: of| from)? (.+))?")
REFINE_DISCOVERY = re.compile(
    r"(?:(?:exclude|avoid|without|no)\s+.+|deliver(?:y)?\s+within\s+\d+\s+(?:minutes?|mins?))"
)
NAMED_VENUE = re.compile(r"(?:please )?order from ([^,]+)(?:,.*)?")
VAGUE_FOOD = re.compile(r"something (?:nice|good|tasty|delicious)")
MEAL_WORD = re.compile(
    r"\b(?:breakfast|lunch|dinner|snacks?|desserts?|vegetarian|jain|eggetarian|gluten free)\b"
)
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
        r"\b(find|show|search|recommend|menu|different|instead|switch|track|budget|address|checkout|preview)\b",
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


def quantity_value(token: str) -> int | None:
    result = (
        int(token)
        if token.isascii() and token.isdigit() and len(token) <= 2
        else NUMBER_WORDS.get(token)
    )
    return result if result in range(1, 100) else None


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
    venue = NAMED_VENUE.fullmatch(clean)
    if venue:
        return Intent(action="menu", reference=venue[1].strip()[:100])
    if VAGUE_FOOD.fullmatch(clean):
        return Intent(action="question")
    if consent(clean) in {"approve", "decline"} or re.fullmatch(
        r"hi|hello|hey|namaste|thanks|thank you", clean
    ):
        return Intent(action="question")
    match = re.search(
        r"\b(?:make (?:it|that)|actually(?: just)?|just|quantity(?: to)?|sirf)\s+(\w+)\b", clean
    )
    if match and (quantity := quantity_value(match[1])) is not None:
        return Intent(action="quantity", quantity=quantity, checkout_after=pending_edit)
    if authorized_mutation("quantity", clean) and re.search(
        r"\b(?:change|set|update) (?:the |my |its )?quantity\b", clean
    ):
        return Intent(action="quantity", checkout_after=pending_edit)
    if authorized_mutation("reorder", clean):
        return Intent(action="reorder")
    if authorized_mutation("clear", clean):
        return Intent(action="clear")
    if authorized_mutation("replace", clean) and re.search(r"\b(?:less spicy|mild)\b", clean):
        source = re.search(r"\b(?:replace|swap) (.+?) (?:with|for)\b", clean)
        return Intent(
            action="replace",
            reference=source[1][:100] if source else None,
            checkout_after=pending_edit,
        )
    if authorized_mutation("remove", clean):
        reference = re.split(r"\b(?:remove|delete|hatao|hata)\s+", clean, maxsplit=1)
        one = REMOVE_ONE.fullmatch("remove " + reference[-1]) if len(reference) > 1 else None
        if one:
            target = one[1]
            return Intent(
                action="remove",
                quantity=1,
                reference=target[:100] if target and target not in {"item", "item first"} else None,
                checkout_after=pending_edit,
            )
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
    if re.search(
        r"\b(?:view|show|check|what.s in)\s+(?:my |the )?cart\b|"
        r"\b(?:what(?: is|'s)|show(?: me)?) (?:my|the) (?:cart )?total\b",
        clean,
    ):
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
    if CHEAPER.fullmatch(clean) or clean in {
        "show more",
        "more",
        "something less spicy",
        "same restaurant",
    }:
        return Intent(action="discover")
    if clean in {"surprise me", "recommend something", "what should i eat"}:
        return Intent(action="recommend")
    return None


def local_discovery(message: str) -> Intent | None:
    request = re.match(
        r"^(?:please )?(?:find|show|search(?: for)?|i need|i want|looking for|get me)\s+",
        message,
    )
    bare_dish = re.fullmatch(r"(?:dosa|biryani|pizza|paneer|pani puri)", message)
    order = re.match(
        r"^(?:please )?order\s+(?=\d|something\b|.+ for (?:one|two|three|four|five|\d+)$)"
        r"(?:(\d{1,2})\s+)?",
        message,
    )
    cuisine = next(
        (
            item
            for item in get_args(Cuisine.__value__)
            if re.match(
                rf"(?:an? )?{re.escape(item.casefold())}(?: food| cuisine| dish| under|,|$)",
                message,
            )
        ),
        None,
    )
    if re.match(r"(?:an? )?desserts?\b", message):
        cuisine = "Desserts"
    short_dish = message.endswith(" please") or bool(
        re.search(r"\bfor (?:one|two|three|four|five|\d{1,2})$", message)
    )
    if not (
        request
        or order
        or bare_dish
        or cuisine
        or short_dish
        or MEAL_WORD.search(message)
        or message.startswith(("something ", "food "))
    ):
        return None
    prefix = request or order
    query = message[prefix.end() :] if prefix else message
    query = re.sub(r"^(?:me\s+)?(?:an?\s+|some\s+)?", "", query)
    query = query.removesuffix(" please")
    query = re.split(
        r",|\s+(?:under|below|less than|up to|at most|no more than|within|without|"
        r"excluding|that|in|for the|for (?:one|two|three|four|five|\d+)$)\b",
        query,
        maxsplit=1,
    )[0]
    generic_words = {
        "and",
        "spicy",
        "mild",
        "veg",
        "vegetarian",
        "jain",
        "eggetarian",
        "food",
        "dish",
        "dishes",
        "meal",
        "meals",
        "something",
        "breakfast",
        "lunch",
        "dinner",
        "snack",
        "snacks",
        "light",
        "lighter",
        "quick",
    }
    generic = set(query.split()) <= generic_words
    quantity = quantity_value(order[1]) if order and order[1] else None
    if quantity and query.endswith("s"):
        query = query[:-1]
    return Intent(
        action="discover",
        cuisine=cuisine,
        quantity=quantity,
        query=query[:100]
        if query and len(query.split()) <= 4 and not generic and not cuisine
        else None,
    )


def delegated_quantity(message: str, intent: Intent) -> int | None:
    """Only the current human request can delegate a selection for review."""
    clean = words(message)
    # Unrecognised exclusions must never turn into an unrestricted cart edit.
    remaining = ALLERGEN.sub("", clean)
    if (
        intent.action != "discover"
        or "?" in message
        or re.search(r"\b(?:no|without|exclude|avoid|except|allergic|allergy|free)\b", remaining)
        or re.search(r"\b(?:under|below|budget|within|less than)\b", clean)
        and intent.constraints.order_budget is None
        and intent.constraints.item_budget is None
        and intent.max_eta_minutes is None
        or re.search(
            r"\b(?:if|or|instead|only show|recommend|suggest|options|compare|"
            r"do not|don't|never|without ordering|before ordering|not yet|"
            r"intolerant|but|hold|skip)\b",
            clean,
        )
    ):
        return None
    # A short menu request with a headcount can be quoted as one unit per diner.
    # Match the entire dish phrase so browsing and hypothetical questions stay read-only.
    if intent.query:
        diners = re.fullmatch(
            rf"(?:(?:please )?(?:order|get me) )?{re.escape(intent.query)} "
            r"for (one|two|three|four|five|[1-9]\d?)",
            clean,
        )
        if diners:
            return quantity_value(diners[1])
    if intent.quantity and intent.query and re.match(r"^(?:please )?order \d+\s", clean):
        return intent.quantity
    if not re.match(r"^(?:please )?(?:order|get me)\s+", clean):
        return None
    if intent.query:
        return None
    if re.search(r"\b(?:breakfast|lunch|dinner|snack|meal|dessert)\b", clean):
        return 1
    if re.match(r"^(?:please )?order something\b", clean) and (
        intent.min_spice is not None
        or intent.max_spice is not None
        or intent.max_eta_minutes is not None
        or intent.constraints.order_budget
        or intent.constraints.diet
        or intent.cuisine
    ):
        return 1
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
