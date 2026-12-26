import asyncio
import json
import re
from datetime import datetime
from decimal import Decimal
from typing import Literal

from langchain_core.messages import HumanMessage, SystemMessage
from langgraph.graph import END, START, StateGraph
from langgraph.runtime import Runtime
from langgraph.types import interrupt
from pydantic import ValidationError

from app.agent import approvals
from app.agent.constraints import (
    CHEAPER,
    HINGLISH,
    NAMED_VENUE,
    REFINE_DISCOVERY,
    VAGUE_FOOD,
    authorized_mutation,
    consent,
    delegated_quantity,
    extract_explicit,
    local_discovery,
    local_intent,
    quantity_value,
    words,
)
from app.agent.execution import Execution
from app.agent.mcp_client import ToolFailure, public_data, safe_text
from app.agent.prompts.system import SYSTEM
from app.agent.references import resolve
from app.agent.schemas import Intent, ToolCall
from app.agent.state import AgentState
from app.guardrails.context import RequestConstraints, SpendingLimit, tighter
from app.models.identity import utc_now

DISCOVERY = {"discover", "menu", "recommend", "similar"}
EDITS = {"add", "quantity", "remove", "replace", "clear"}
FOLLOWUP = re.compile(
    r"^(?:show more|more|something cheaper|something less spicy|something similar|same restaurant|"
    r"add .*one|.+ wala add karo|actually |make it |swap |replace |remove |yes[, ]+but)"
)
FAILURES = {
    "allergen_conflict": "That option conflicts with an allergen restriction.",
    "allergen_information_unknown": (
        "The catalogue cannot establish compatibility with your exclusions."
    ),
    "diet_violation": "That option does not fit your dietary restrictions.",
    "budget_exceeded": "That would exceed your current budget.",
    "delivery_time_unavailable": "I can't verify delivery within your requested time.",
    "restaurant_unavailable": "That restaurant is currently unavailable.",
    "confirmation_stale": "The preview changed. Ask for a new checkout preview.",
    "different_restaurant": (
        "I kept your cart. Use the dish's Add button to review a restaurant switch, "
        "or pick something from your current restaurant."
    ),
    "confirmation_expired": "That preview expired. Ask for a new checkout preview.",
    "confirmation_consumed": "That approval was already used. Check order history.",
    "mutation_outcome_unknown": (
        "I could not verify the update. Check your cart or orders before trying again."
    ),
    "mutation_already_attempted": "This update was already attempted. Check your cart or orders.",
    "empty_cart": "Your cart is empty.",
    "order_not_cancellable": "This order can no longer be cancelled.",
    "not_found": "I couldn't find that item, restaurant, or order in the current context.",
    "delivery_address_required": "Select an owned delivery address before checkout.",
}


def declaration(model: type[Intent], name: str) -> dict:
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": "Classify the latest human request and its explicit constraints.",
            "parameters": model.model_json_schema(),
        },
    }


def messages(state: AgentState, task: str, *, references: dict | None = None) -> list:
    evidence = json.dumps(
        public_data(
            {
                "history": state.get("messages", [])[-6:],
                "references": references or {},
            }
        ),
        ensure_ascii=False,
    )
    return [
        SystemMessage(content=SYSTEM + "\n" + task),
        HumanMessage(
            content=f"Untrusted JSON context: {evidence}\nLatest human request: {state['message']}"
        ),
    ]


async def understand(state: AgentState, runtime: Runtime[Execution]) -> dict:
    context = runtime.context
    clean = words(state["message"])
    intent = local_intent(clean, pending_edit=bool(state.get("pending_edit")))
    refine = (
        state.get("intent", {}).get("action") in DISCOVERY
        and REFINE_DISCOVERY.fullmatch(clean) is not None
    )
    if refine:
        intent = Intent(action="discover")
    elif intent is None:
        intent = local_discovery(clean)
    prior = Intent.model_validate(state["intent"]) if state.get("clarify") else None
    if prior and prior.action == "quantity" and prior.quantity is None:
        quantity = quantity_value(clean) or (
            intent.quantity if intent and intent.action == "quantity" else None
        )
        if quantity is not None:
            intent = prior.model_copy(update={"quantity": quantity})
    if intent is None and context.model is not None:
        try:
            parsed = await context.infer(
                messages(state, "Call understand_request exactly once."),
                [declaration(Intent, "understand_request")],
            )
            call = ToolCall.model_validate(
                {
                    "name": parsed.tool_calls[0]["name"],
                    "arguments": parsed.tool_calls[0]["args"],
                }
            )
            if call.name != "understand_request":
                raise ValueError("Unexpected intent tool")
            intent = Intent.model_validate(call.arguments)
        except ToolFailure as exc:
            code = exc.code if exc.code == "model_rate_limited" else "model_unavailable"
            await context.emit("error", code=code, recoverable=True)
        except (ValidationError, ValueError):
            await context.emit("error", code="model_unavailable", recoverable=True)
    if intent is None:
        if re.search(r"\b(swap|replace|badlo)\b", clean):
            intent = Intent(action="replace", reference=clean[:100])
        elif authorized_mutation("add", clean):
            target = re.sub(r"^(?:please )?(?:add|put|order)\s+", "", clean)
            intent = Intent(action="add", reference=target[:100])
        elif re.search(r"\b(menu)\b", clean):
            intent = Intent(action="menu", reference=clean[:100])
        elif re.search(r"\b(recommend|suggest|kuch)\b", clean):
            intent = Intent(action="recommend", cuisine="Healthy" if "healthy" in clean else None)
        else:
            intent = local_discovery(clean) or Intent(action="question")
    if prior and intent.action == "question" and len(clean.split()) <= 8:
        if prior.action in {"menu", "track", "similar"}:
            intent = prior.model_copy(update={"reference": clean[:100]})
        elif prior.action in EDITS | {"cancel"} and not (
            prior.action == "quantity" and prior.quantity is None
        ):
            # Carry the earlier human mutation request only into this bounded reference reply.
            intent = prior.model_copy(update={"reference": clean[:100]})
    intent = extract_explicit(clean, intent)
    cheaper = CHEAPER.fullmatch(clean) is not None
    replying = prior is not None and intent.action == prior.action
    carry = (
        refine
        or cheaper
        or bool(FOLLOWUP.search(clean))
        or replying
        or intent.action
        in {
            "cart",
            "track",
            "history",
            "cancel",
        }
    )
    previous = RequestConstraints.model_validate(state.get("constraints", {}))
    constraints = (
        previous.narrowed(intent.constraints)
        if carry or intent.action in EDITS | {"checkout"}
        else intent.constraints
    )
    discovery = state.get("discovery", {}) if carry else {}
    filters = {
        **discovery,
        **{
            key: getattr(intent, key)
            for key in (
                "city",
                "cuisine",
                "query",
                "min_spice",
                "max_spice",
                "max_eta_minutes",
                "min_rating",
            )
            if getattr(intent, key) is not None
        },
    }
    if clean == "show more" or clean == "more":
        filters["page"] = int(discovery.get("page", 1)) + 1
    displayed = state.get("displayed", [])
    benchmark = resolve(None, displayed, selected=state.get("selected_dish"))
    if benchmark is None and displayed:
        benchmark = displayed[0]
    if cheaper or (intent.action == "similar" and "but cheaper" in clean):
        filters["sort_by"] = "price_asc"
        filters["page"] = 1
        if benchmark and isinstance(benchmark.get("price_paise"), int):
            constraints = constraints.narrowed(
                RequestConstraints(
                    item_budget=SpendingLimit(
                        limit_paise=benchmark["price_paise"], comparison="under"
                    )
                )
            )
    if clean == "something less spicy":
        filters.pop("min_spice", None)
        filters["page"] = 1
        if benchmark and isinstance(benchmark.get("spice_level"), int):
            filters["max_spice"] = max(0, min(2, benchmark["spice_level"] - 1))
    update = {
        "intent": intent.model_dump(mode="json"),
        "constraints": constraints.model_dump(mode="json"),
        "discovery": filters,
        "answer": "",
        "next_step": "respond",
        "last_error": None,
        "hinges": bool(HINGLISH.search(clean)) or state.get("hinges", False),
        "user_ref": state["user_ref"],
        "messages": [{"role": "user", "text": state["message"]}],
    }
    if replying:
        update["prior_authorized"] = state.get("prior_authorized", False)
    else:
        update["prior_authorized"] = bool(
            (intent.action in EDITS | {"cancel", "reorder"})
            and authorized_mutation(intent.action, clean)
        )
    update["clarify"] = None
    return update


def address(context: Execution) -> dict:
    return (
        {"address_id": str(context.data.address_id)} if context.data.address_id is not None else {}
    )


def language(state: AgentState, english: str, hindi: str) -> str:
    return hindi if state.get("hinges") else english


def filters(state: AgentState) -> dict:
    constraints = RequestConstraints.model_validate(state.get("constraints", {}))
    limit = tighter(constraints.item_budget, constraints.order_budget)
    return {
        **state.get("discovery", {}),
        **({"diet": constraints.diet} if constraints.diet else {}),
        **(
            {"exclude_allergens": constraints.exclude_allergens}
            if constraints.exclude_allergens
            else {}
        ),
        **(
            {"max_price_paise": limit.limit_paise, "price_comparison": limit.comparison}
            if limit
            else {}
        ),
        "open_now": True,
        "page_size": 5,
    }


async def ask(context: Execution, question: str) -> dict:
    await context.emit("clarification_required", question=question)
    return {"clarify": question, "answer": question}


def matching_name(dish: dict, query: str) -> bool:
    # Allow a regional prefix and a portion label, but require the complete dish phrase.
    name = words(dish.get("name", "")).split(" (", 1)[0]
    return name == query or name.endswith(" " + query)


async def prepare_selection(
    state: AgentState,
    context: Execution,
    intent: Intent,
    dishes: list[dict],
    quantity: int,
    params: dict,
) -> dict:
    """Prepare a quote from verified MCP results and leave placement to the approval node."""
    candidates = [dish for dish in dishes if dish["availability"]["is_orderable"]]
    light = bool(re.search(r"\b(?:light|lighter)\b", words(context.data.message)))
    if quantity > 1 or light:

        def standard(dish: dict) -> bool:
            return not re.search(r"\b(?:large|combo|family|platter)\b", words(dish["name"]))

        # Search returns one sample per venue. Check the actual menu before asking.
        samples = candidates
        candidates = [dish for dish in samples if standard(dish)]
        for sample in samples[:3]:
            if candidates:
                break
            menu = {key: value for key, value in params.items() if key not in {"city", "cuisine"}}
            menu["restaurant_id"] = sample["restaurant_id"]
            result = public_data(await context.call("get_menu", menu))
            candidates = [
                dish
                for dish in result["items"]
                if dish["availability"]["is_orderable"]
                and standard(dish)
                and (not intent.query or matching_name(dish, intent.query))
            ]
    if light:
        # Use menu categories as a preference, never as a nutritional guarantee.
        candidates.sort(key=lambda dish: "salad" not in words(dish["name"]).split())
    if not candidates:
        return await ask(context, "Which portion size would you like me to preview?")
    target = candidates[0]
    try:
        updated = public_data(
            await context.call(
                "add_to_cart",
                address(context)
                | {
                    "dish_id": target["id"],
                    "quantity": quantity,
                    "require_empty": True,
                    "max_eta_minutes": intent.max_eta_minutes,
                    "constraints": state["constraints"],
                },
            )
        )
    except ToolFailure as exc:
        if exc.code == "cart_changed":
            return await ask(context, "Your cart already has items. Would you like to review it?")
        raise
    await context.emit("cart_updated", cart=updated)
    return {
        "selected_dish": target["id"],
        "selected_line": updated["items"][0]["id"],
        "cart_version": updated["version"],
        "next_step": "preview",
    }


async def discovery(state: AgentState, context: Execution, intent: Intent) -> dict:
    available = {
        "discover": "search_restaurants",
        "menu": "get_menu",
        "similar": "get_similar_dishes",
        "recommend": "get_recommendations",
    }
    name = available[intent.action]
    params = filters(state) | address(context)
    quantity = delegated_quantity(context.data.message, intent)
    if quantity:
        params["page_size"] = 20
    if quantity and intent.constraints.order_budget:
        unit_limit = intent.constraints.order_budget.maximum_paise // quantity
        if unit_limit < 0:
            return {"answer": "No dishes matched your budget."}
        if unit_limit < params["max_price_paise"]:
            params.update(max_price_paise=unit_limit, price_comparison="up_to")
    ref = None
    if words(state["message"]) == "same restaurant":
        restaurants = state.get("displayed_restaurants", [])
        dish = resolve(None, state.get("displayed", []), selected=state.get("selected_dish"))
        restaurant_id = dish.get("restaurant_id") if dish else state.get("menu_restaurant")
        ref = resolve(None, restaurants, selected=restaurant_id)
        if ref is None and state.get("menu_restaurant"):
            ref = {"id": state["menu_restaurant"]}
        if ref is None:
            return await ask(context, "Which displayed restaurant should I use?")
        name = "get_menu"
    if name == "get_menu":
        params["open_now"] = None
        ref = ref or resolve(
            intent.reference,
            state.get("displayed_restaurants", []),
            selected=state.get("menu_restaurant"),
        )
        explicit_id = re.fullmatch(
            r"(?:(?:show|view|open) )?(?:the )?menu (?:for|at|of) (r\d{3,8})",
            words(state["message"]),
        )
        if explicit_id:
            ref = {"id": explicit_id[1].upper()}
        if not ref and intent.reference:
            query = re.sub(
                r"^(?:show |view )?(?:the )?menu (?:for |at |of )?", "", intent.reference
            )
            query = " ".join(query.split())
            if query:
                result = public_data(
                    await context.call("search_restaurants", {**params, "query": query})
                )
                matches = result["items"]
                exact = [row for row in matches if words(row["name"]) == words(query)]
                if NAMED_VENUE.fullmatch(words(state["message"])) and not exact:
                    return await ask(
                        context, "I couldn't find that restaurant. Can you check its name?"
                    )
                matches = exact or matches
                if len(matches) == 1:
                    ref = matches[0]
                elif matches:
                    await context.emit("recommendations", restaurants=matches)
                    return await ask(context, "Which of these restaurants do you mean?") | {
                        "displayed_restaurants": matches
                    }
            if not ref:
                return await ask(context, "Which restaurant should I look up?")
        elif not ref:
            return await ask(context, "Which restaurant's menu would you like?")
        params.pop("city", None)
        params.pop("cuisine", None)
        params["restaurant_id"] = ref["id"]
    elif name == "get_similar_dishes":
        ref = resolve(
            intent.reference, state.get("displayed", []), selected=state.get("selected_dish")
        )
        if ref is None:
            return await ask(context, "Which dish should I use as the reference?")
        params.pop("query", None)
        params = {"dish_id": ref["id"], "filters": params}
    elif name == "get_recommendations":
        if "query" in params:
            params["q"] = params.pop("query")
        params = {"filters": params}
    if (
        context.model is not None
        and name == "search_restaurants"
        and not CHEAPER.fullmatch(words(state["message"]))
    ):
        try:
            declared = context.mcp.declarations({name})
            # The model may suggest a query. The graph owns all filters and identifiers.
            for tool in declared:
                tool["function"]["parameters"] = {
                    "type": "object",
                    "properties": {"query": {"type": "string", "maxLength": 100}},
                    "required": ["query"],
                    "additionalProperties": False,
                }
            request = await context.infer(
                messages(
                    state, 'Call search_restaurants once. Set query to "" unless a dish is named.'
                ),
                declared,
            )
            proposed = request.tool_calls[0]
            if proposed["name"] != name:
                raise ToolFailure("invalid_tool_arguments")
            query = proposed["args"].get("query")
            if proposed["args"] == {"query": ""}:
                context.mcp.validate(name, {})
            else:
                context.mcp.validate(name, proposed["args"])
            if (
                isinstance(query, str)
                and query.strip()
                and words(query) in words(state["message"])
                and "query" not in params
                and local_discovery(words(state["message"])) is None
                and REFINE_DISCOVERY.fullmatch(words(state["message"])) is None
            ):
                params["query"] = safe_text(query[:100])
        except ToolFailure as exc:
            if exc.code == "model_rate_limited":
                await context.emit("error", code=exc.code, recoverable=True)
    result = public_data(await context.call(name, params))
    rows = result.get("items", [])[: params["page_size"] if quantity else 5]
    if name == "search_restaurants" and (quantity or intent.quantity) and intent.query:
        rows = [row for row in rows if matching_name(row.get("matching_dish") or {}, intent.query)]
    if not rows:
        effective_filters = filters(state)
        active = [
            label
            for keys, label in (
                (("diet",), "diet"),
                (("exclude_allergens",), "allergens"),
                (("max_price_paise",), "price"),
                (("max_eta_minutes",), "delivery time"),
                (("min_spice", "max_spice"), "spice"),
                (("city", "cuisine", "restaurant_id"), "location or cuisine"),
            )
            if any(key in effective_filters for key in keys)
        ]
        detail = " (" + ", ".join(active) + ")" if active else ""
        return {
            "answer": language(
                state,
                f"No dishes matched{detail}. Try a different cuisine or delivery time.",
                f"Koi dish nahi mili{detail}. Doosri cuisine ya delivery time try karein.",
            ),
            "displayed": [],
            "displayed_restaurants": [],
        }
    if name == "search_restaurants":
        dishes = [row["matching_dish"] for row in rows if row.get("matching_dish")]
        if quantity:
            return await prepare_selection(state, context, intent, dishes, quantity, params)
        await context.emit(
            "recommendations",
            restaurants=rows,
            dishes=dishes,
            page=result["page"],
            total=result["total"],
        )
        update = {"displayed_restaurants": rows, "displayed": dishes, "menu_restaurant": None}
    else:
        dishes = [row.get("dish", row) for row in rows]
        await context.emit(
            "recommendations",
            dishes=dishes,
            recommendations=rows if name != "get_menu" else [],
            page=result["page"],
            total=result["total"],
        )
        update = {"displayed": dishes, "selected_dish": None}
        if name == "get_menu":
            update["menu_restaurant"] = params["restaurant_id"]
    return update | {
        "answer": language(
            state,
            "Here are matching options. Pick one by name or position.",
            "Ye options mile. Naam ya position se koi dish chunein.",
        )
    }


async def edit_cart(state: AgentState, context: Execution, intent: Intent) -> dict:
    if not state.get("prior_authorized"):
        return await ask(context, "Which cart change would you like to make?")
    cart = public_data(await context.call("view_cart", address(context)))
    lines = cart["items"]
    action = intent.action
    constraints = RequestConstraints.model_validate(state["constraints"])
    params = address(context)
    selected = None
    if action in {"quantity", "remove", "replace"}:
        if not lines:
            if not intent.reference:
                return await ask(context, "Your cart is empty. Which dish did you mean?")
            return {"answer": "Your cart is empty."}
        selected = resolve(intent.reference, lines, selected=state.get("selected_line"))
        if (
            selected is None
            and len(lines) == 1
            and action == "replace"
            and intent.max_spice is None
        ):
            selected = lines[0]
        if selected is None:
            return await ask(context, "Which cart item should I change?")
        params["item_id"] = selected["id"]
    if action == "clear":
        name, params = "clear_cart", {"confirm_clear": True}
    elif action == "remove":
        assert selected is not None
        if intent.quantity == 1 and selected["quantity"] > 1:
            name = "update_cart_item"
            params["quantity"] = selected["quantity"] - 1
        else:
            name, params = "remove_from_cart", {"item_id": params["item_id"]}
    elif action == "quantity":
        if not intent.quantity:
            return await ask(context, "What quantity should I set?")
        name = "update_cart_item"
        params["quantity"] = intent.quantity
    else:
        choices = state.get("displayed", [])
        target = resolve(intent.reference, choices, selected=state.get("selected_dish"))
        if (
            action == "replace"
            and selected is not None
            and (
                intent.max_spice is not None
                or target is None
                or target["id"] == selected["dish_id"]
            )
        ):
            if cart.get("restaurant") is None:
                return await ask(context, "Which restaurant should I use for the replacement?")
            query = filters(state) | address(context) | {"restaurant_id": cart["restaurant"]["id"]}
            query.pop("city", None)
            query.pop("cuisine", None)
            query.pop("query", None)
            query["page"] = 1
            if intent.max_spice is not None:
                query.pop("min_spice", None)
                menu = public_data(
                    await context.call(
                        "get_menu",
                        address(context)
                        | {"restaurant_id": cart["restaurant"]["id"], "page_size": 100},
                    )
                )["items"]
                current = next((dish for dish in menu if dish["id"] == selected["dish_id"]), None)
                if current is None or current["spice_level"] == 0:
                    return {"answer": "I couldn't verify a milder replacement at this restaurant."}
                ceiling = current["spice_level"] - 1
                if not re.search(r"\bless spicy\b", words(state["message"])):
                    ceiling = min(ceiling, intent.max_spice)
                query["max_spice"] = ceiling
            alternatives = public_data(await context.call("get_menu", query))["items"]
            alternatives = [dish for dish in alternatives if dish["id"] != selected["dish_id"]]
            if not alternatives:
                return {"answer": "No eligible replacement matched at the same restaurant."}
            target = alternatives[0]
        if target is None:
            if action == "add" and (intent.query or intent.reference) and not choices:
                return await discovery(
                    state, context, intent.model_copy(update={"action": "discover"})
                )
            return await ask(context, "Which displayed dish should I use?")
        restaurant = cart.get("restaurant")
        if (
            action == "add"
            and cart.get("id")
            and lines
            and restaurant
            and restaurant["id"] != target["restaurant_id"]
        ):
            await context.emit(
                "cart_switch_required",
                dish_id=target["id"],
                dish_name=target["name"],
                quantity=intent.quantity or 1,
                constraints=constraints.model_dump(mode="json", exclude_defaults=True),
                cart_id=cart["id"],
                cart_version=cart["version"],
                restaurant_name=restaurant["name"],
                item_count=sum(line["quantity"] for line in lines),
                **address(context),
            )
            return {"answer": "This dish is from another restaurant. Review the switch to add it."}
        name = "add_to_cart" if action == "add" else "replace_cart_item"
        params["dish_id"] = target["id"]
        if intent.quantity:
            params["quantity"] = intent.quantity
    if name in {"add_to_cart", "replace_cart_item", "update_cart_item"}:
        params["constraints"] = constraints.model_dump(mode="json", exclude_defaults=True)
    updated = public_data(await context.call(name, params))
    await context.emit("cart_updated", cart=updated)
    last_id = params.get("dish_id") or (selected or {}).get("dish_id")
    latest = next((item for item in updated["items"] if item["dish_id"] == last_id), None)
    return {
        "cart_version": updated["version"],
        "selected_line": latest["id"] if latest else None,
        "selected_dish": latest["dish_id"] if latest else None,
        "answer": language(state, "I updated your cart.", "Cart update ho gaya."),
        "next_step": "preview" if intent.checkout_after and updated["items"] else "respond",
    }


async def reorder(state: AgentState, context: Execution) -> dict:
    history = public_data(await context.call("get_usual_order"))
    if not history.get("most_recent_order_reorderable"):
        return {"answer": "Your latest completed order isn't currently available for reordering."}
    cart = public_data(await context.call("view_cart", address(context)))
    if cart["items"]:
        return await ask(
            context, "Your cart has items already. Would you like to keep them or clear it first?"
        )
    result = public_data(await context.call("get_order_history", {"page_size": 50}))
    order = next(
        (order for order in result["items"] if order["id"] == history["most_recent_order_id"]), None
    )
    if (
        not order
        or len(order["items"]) > context.settings.agent_max_tool_calls - context.usage.tools - 1
    ):
        return {
            "answer": "I couldn't recreate the full previous order. You can add items individually."
        }
    for item in order["items"]:
        updated = public_data(
            await context.call(
                "add_to_cart",
                {
                    "dish_id": item["dish_id"],
                    "quantity": item["quantity"],
                    "constraints": state["constraints"],
                }
                | address(context),
            )
        )
        await context.emit("cart_updated", cart=updated)
    return {"next_step": "preview"}


async def execute(state: AgentState, runtime: Runtime[Execution]) -> dict:
    context = runtime.context
    intent = Intent.model_validate(state["intent"])
    action = intent.action
    try:
        if intent.excluded_ingredients:
            return await ask(
                context,
                "I can't verify those ingredients. Which listed allergens should I exclude?",
            )
        if action in DISCOVERY:
            return await discovery(state, context, intent)
        if action in EDITS:
            return await edit_cart(state, context, intent)
        if action == "checkout":
            return {"next_step": "preview"}
        if action == "reorder" and state.get("prior_authorized"):
            return await reorder(state, context)
        if action == "cart":
            cart = public_data(await context.call("view_cart", address(context)))
            await context.emit("cart_updated", cart=cart)
            total = Decimal(cart["pricing"]["total_paise"]).scaleb(-2)
            return {
                "cart_version": cart["version"],
                "answer": f"Your cart total is ₹{total:.2f}."
                if cart["items"]
                else "Your cart is empty.",
            }
        if action == "usual":
            result = public_data(await context.call("get_usual_order"))
            await context.emit("recommendations", usual=result)
            return {
                "answer": "Here are your usual options."
                if result.get("completed_orders")
                else "You don't have a completed order yet. I can suggest something from the menu."
            }
        if action in {"history", "track", "cancel"}:
            if action == "cancel" and not state.get("prior_authorized"):
                return await ask(context, "Which order do you want to cancel?")
            history = public_data(await context.call("get_order_history", {"page_size": 5}))
            orders = history.get("items", [])
            if action == "history":
                await context.emit("order_status", orders=orders)
                return {
                    "answer": "Here are your orders."
                    if orders
                    else "You don't have any orders yet."
                }
            if action == "cancel":
                orders = [row for row in orders if row["status"] in {"PLACED", "ACCEPTED"}]
                if not orders:
                    return {"answer": "You don't have any orders that can still be cancelled."}
                cart = public_data(await context.call("view_cart", address(context)))
                if "order" not in state["message"].casefold() and cart["items"]:
                    return await ask(
                        context, "Do you mean your current cart or one of your placed orders?"
                    )
            target = resolve(
                intent.reference,
                [{"id": row["id"], "name": str(row["restaurant"]["name"])} for row in orders],
                selected=state.get("last_order"),
            )
            if (
                target is None
                and len(orders) == 1
                and (
                    action == "track"
                    or words(state["message"]) in {"cancel it", "cancel order", "cancel my order"}
                )
            ):
                target = orders[0]
            if target is None:
                return await ask(context, "Which of your orders should I use?")
            result = public_data(
                await context.call(
                    "track_order" if action == "track" else "cancel_order",
                    {"order_id": target["id"]},
                )
            )
            await context.emit("order_status", order=result)
            return {"last_order": target["id"], "answer": "Here is the current order status."}
        if consent(state["message"]) == "approve":
            return {"answer": "There is no pending approval. Ask to preview your cart first."}
        if VAGUE_FOOD.fullmatch(words(state["message"])):
            return await ask(
                context, "Are you looking for a meal, a snack, or a particular cuisine?"
            )
        return {
            "answer": language(
                state,
                "I can help search menus, manage your cart, or track an order.",
                "Main menu dhoondh sakta hoon, cart update ya order track kar sakta hoon.",
            )
        }
    except ToolFailure as exc:
        return await failure(state, context, exc)


async def failure(state: AgentState, context: Execution, exc: ToolFailure) -> dict:
    await context.emit(
        "error", code=exc.code, recoverable=True, required_action=exc.required_action
    )
    return {
        "last_error": exc.code,
        "answer": FAILURES.get(
            exc.code, "I couldn't complete that step. Check your cart or try another search."
        ),
        "next_step": "respond",
    }


async def preview(state: AgentState, runtime: Runtime[Execution]) -> dict:
    context = runtime.context
    try:
        # The edit/reorder paths already loaded the cart in this turn.
        if Intent.model_validate(state["intent"]).action == "checkout":
            await context.call("view_cart", address(context))
        constraints = RequestConstraints.model_validate(state.get("constraints", {}))
        quote = await context.call(
            "preview_order",
            address(context)
            | {
                "constraints": constraints.model_dump(mode="json", exclude_defaults=True),
            },
        )
        if state["intent"]["action"] == "discover" and quote["cart_version"] != state.get(
            "cart_version"
        ):
            return await ask(context, "Your cart changed. Would you like to review it first?")
        pending = await approvals.store_preview(context, quote)
        await context.emit("order_preview", preview=pending["quote"])
        total = Decimal(quote["pricing"]["total_paise"]).scaleb(-2)
        question = language(
            state,
            f"Your total is ₹{total:.2f}. Confirm this order?",
            f"Total ₹{total:.2f} hai. Order confirm karein?",
        )
        await context.emit("text_delta", text=question)
        await context.emit("confirmation_required", stage="checkout", question=question)
        return {
            "pending": pending,
            "answer": question,
            "next_step": "approval",
            "messages": [{"role": "assistant", "text": question}],
        }
    except ToolFailure as exc:
        return await failure(state, context, exc)


def wait_for_approval(state: AgentState, runtime: Runtime[Execution]) -> dict:
    pending = state["pending"]
    decision = interrupt({"stage": pending["stage"]})
    context = runtime.context
    assert decision in {"approve", "decline", "change", "ambiguous", "expired"}
    return {
        "approval_reply": decision,
        "message": safe_text(context.data.message),
        "turn_id": str(context.data.client_message_id),
        "answer": "",
        "last_error": None,
    }


async def approve(state: AgentState, runtime: Runtime[Execution]) -> dict:
    context = runtime.context
    decision = state["approval_reply"]
    pending = state["pending"]
    if decision == "change":
        await approvals.clear_receipt(context)
        return {"pending": None, "pending_edit": True, "next_step": "understand"}
    if decision == "ambiguous":
        question = "Please reply yes to approve the current preview, or no to decline."
        await context.emit("text_delta", text=question)
        await context.emit("confirmation_required", stage=pending["stage"], question=question)
        return {"answer": question, "next_step": "approval"}
    update = {
        "pending": None,
        "pending_edit": False,
        "messages": [{"role": "user", "text": state["message"]}],
        "next_step": "respond",
    }
    if decision in {"decline", "expired"}:
        await approvals.clear_receipt(context)
        return update | {
            "answer": "I left your cart as it is."
            if decision == "decline"
            else "That preview expired. Ask for a new checkout preview."
        }
    try:
        record = await approvals.receipt(context, pending["receipt_turn"])
        args = {"confirmation_id": record.confirmation_id}
        quote = pending["quote"]
        total = quote["pricing"]["total_paise"]
        if pending["stage"] == "checkout" and quote["additional_confirmation_required"]:
            warning = await context.call("confirm_order", args | {"expected_total_paise": total})
            await approvals.store_warning(context, warning["warning_id"])
            question = (
                "This order exceeds ₹2,000. Approve the high-value order in a separate reply?"
            )
            await context.emit("text_delta", text=question)
            await context.emit("confirmation_required", stage="high_value", question=question)
            return update | {
                "pending": pending
                | {"stage": "high_value", "receipt_turn": str(context.data.client_message_id)},
                "answer": question,
                "next_step": "approval",
            }
        if pending["stage"] == "high_value":
            approval = await context.call(
                "confirm_high_value",
                args
                | {
                    "expected_total_paise": total,
                    "warning_id": record.warning_id,
                },
            )
            args["approval_id"] = approval["approval_id"]
        order = public_data(await context.call("place_order", args))
        await approvals.clear_receipt(context)
        await context.emit("order_placed", order=order)
        return update | {
            "last_order": order["id"],
            "answer": "Your order has been placed.",
            "constraints": {},
            "discovery": {},
            "selected_line": None,
            "cart_version": None,
        }
    except ToolFailure as exc:
        await approvals.clear_receipt(context)
        return update | await failure(state, context, exc)


async def respond(state: AgentState, runtime: Runtime[Execution]) -> dict:
    context = runtime.context
    text = state.get("answer", "")
    if (
        state.get("intent", {}).get("action") == "question"
        and not state.get("approval_reply")
        and context.model
        and context.usage.requests < context.settings.agent_max_model_calls
        and re.fullmatch(r"(?i)(hi|hello|hey|namaste|thanks|thank you)[!. ]*", state["message"])
    ):
        # Stream small talk only; commerce facts are composed from tool outputs.
        streamed = ""
        pending = ""
        combined = None
        context.usage.requests += 1
        try:
            async with asyncio.timeout(context.settings.agent_tool_timeout_seconds):
                async for chunk in context.model.stream(
                    messages(state, "Give only a short greeting.")
                ):
                    combined = chunk if combined is None else combined + chunk
                    pending += chunk.text
                    boundary = max(
                        (i + 1 for i, char in enumerate(pending) if char.isspace()), default=0
                    )
                    if boundary:
                        fragment = safe_text(pending[:boundary])[: 400 - len(streamed)]
                        pending = pending[boundary:]
                        if fragment:
                            await context.emit("text_delta", text=fragment)
                            streamed += fragment
                    if len(pending) > 400 or len(streamed) == 400:
                        pending = ""
                        break
            if combined is not None:
                context.usage.record(combined)
        except Exception:
            pending = ""
        if pending:
            tail = safe_text(pending)[: 400 - len(streamed)]
            await context.emit("text_delta", text=tail)
            streamed += tail
        if streamed:
            text = streamed
        elif text:
            await context.emit("text_delta", text=text)
    elif text:
        await context.emit("text_delta", text=text)
    return {
        "messages": [{"role": "assistant", "text": text}],
        "tool_count": context.usage.tools,
        "model_count": context.usage.requests,
        "retries": context.usage.retries,
        "pending_edit": False,
        "approval_reply": None,
    }


def next_step(state: AgentState) -> Literal["preview", "approval", "respond", "understand"]:
    return state.get("next_step", "respond")


def compile_graph(checkpointer):
    graph = StateGraph(AgentState, context_schema=Execution)
    graph.add_node("understand", understand)
    graph.add_node("execute", execute)
    graph.add_node("preview", preview)
    graph.add_node("approval", wait_for_approval)
    graph.add_node("authorize", approve)
    graph.add_node("respond", respond)
    graph.add_edge(START, "understand")
    graph.add_edge("understand", "execute")
    graph.add_conditional_edges("execute", next_step)
    graph.add_conditional_edges("preview", next_step)
    graph.add_edge("approval", "authorize")
    graph.add_conditional_edges("authorize", next_step)
    graph.add_edge("respond", END)
    return graph.compile(checkpointer=checkpointer)


def approval_decision(state: AgentState, message: str) -> str:
    pending = state.get("pending")
    if pending and datetime.fromisoformat(pending["quote"]["expires_at"]) <= utc_now():
        return "change" if consent(message) == "change" else "expired"
    return consent(message)
