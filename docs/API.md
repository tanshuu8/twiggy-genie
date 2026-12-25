# Twiggy Genie API

The local API publishes OpenAPI at `/docs`. Error responses use an `error` object with `code`, `message`, and `request_id`. Identity responses have `Cache-Control: no-store`.

| Method and path | Access | Result |
| --- | --- | --- |
| `POST /api/auth/signup` | Anonymous JSON | 201 with safe user data and a CSRF token. Sets the session cookie. Normalized duplicate emails return 409. |
| `POST /api/auth/login` | Anonymous JSON | 200 with user data and a CSRF token. Rotates the session. Invalid credentials return 401. |
| `GET /api/auth/me` | Session cookie | 200 with user data and the current CSRF token. |
| `POST /api/auth/logout` | Session cookie and CSRF | 204. Revokes the session and clears the cookie. |
| `GET /api/profile` | Session cookie | 200 with the current user's profile. |
| `PATCH /api/profile` | Session cookie and CSRF | 200 with the changed profile. Omitted fields retain their values. |
| `POST /api/addresses` | Session cookie and CSRF | 201 with the new delivery address. |
| `GET /api/addresses` | Session cookie | 200 with the owner's addresses. |
| `GET /api/addresses/{address_id}` | Session cookie | 200 with the owner's address, otherwise 404. |
| `PATCH /api/addresses/{address_id}` | Session cookie and CSRF | 200 with the changed address, otherwise 404. |
| `DELETE /api/addresses/{address_id}` | Session cookie and CSRF | 204 after deletion, otherwise 404. |
| `POST /api/mcp/tokens` | Session cookie and CSRF | 201 with one-time raw credential and its metadata. |
| `GET /api/mcp/tokens` | Session cookie | 200 with masked metadata, including expiry and revocation times. |
| `DELETE /api/mcp/tokens/{token_id}` | Session cookie and CSRF | 204 after revocation, otherwise 404. |
| `POST /api/eval/token` | Anonymous JSON | 200 containing exactly the new bearer token. |

### Browser account

Send `email`, `full_name` and `password` for signup, or just `email` and `password` for login. Keep the cookie through ordinary browser credential handling. Use the returned CSRF field in the `X-CSRF-Token` header when sending a mutation.

```json
{
  "user": {"id": "c84b451f-52b6-423e-96ae-4c182a26c93e", "email": "person@example.com", "full_name": "Example Person", "account_type": "regular"},
  "csrf_token": "<session-bound value>"
}
```

Profile patch example

```json
{"city":"Bangalore","diet":"eggetarian","budget":"500.75","allergens":["Peanuts","sesame"],"preferred_spice_level":2,"preferred_cuisines":["South Indian"]}
```

The response uses the canonical city `Bengaluru`, normalized tags `peanut` and `sesame`, and rupees as a decimal string with two fractional digits. Whole numbers and decimal strings are supported for requests. Send an empty list to remove all declarations or cuisine preferences. Diet, city, budget, and spice preference can be null when unspecified. Cities, cuisines, and canonical allergens follow the audited release.

Address creation example

```json
{"label":"Home","details":"Example delivery address","city":"Pune","postal_code":"411001","is_default":true}
```

Provide `latitude` and `longitude` together, or omit them. To clear a point in a patch, send both values as null. Postal codes are optional six-digit strings. The API uses 404 for missing and cross-user records.

### MCP credentials

Create with `{"label":"Desktop client"}`. The result looks like this:

```json
{
  "token": "<one-time bearer value>",
  "metadata": {
    "id": "06b382d7-ec1f-42a9-8773-8d114117336a",
    "prefix": "<display prefix>",
    "label": "Desktop client",
    "purpose": "mcp",
    "created_at": "2026-12-21T09:00:00Z",
    "expires_at": "2027-01-20T09:00:00Z",
    "revoked_at": null,
    "last_used_at": null
  }
}
```

Listing returns just metadata. The reusable bearer dependency reads `Authorization: Bearer …` and rejects invalid, expired, or revoked values. Browser management uses the session cookie rather than a bearer credential. Phase 2 supplies the credential service for the later MCP transport.

### Competition evaluation

```json
{"diet":"veg","allergens":["peanut"],"city":"Hyderabad","budget":500}
```

```json
{"token":"<evaluation bearer token>"}
```

Each request receives its own persisted identity. All four diets and an empty allergen array are supported. An optional `address` uses the creation fields above and must match the profile city. With no supplied coordinates, the default delivery location is an approximate city reference derived from the official dataset. See [authentication and identity](AUTHENTICATION.md) for expiry, rate limits, and cleanup.

## Phase 3 catalogue

| Method and path | Result |
| --- | --- |
| `GET /api/restaurants` | Restaurants with at least one matching dish. Each includes the matching count, minimum eligible unit price, and one matching dish. |
| `GET /api/restaurants/{restaurant_id}` | Restaurant and current availability. The eligible count can be zero. |
| `GET /api/restaurants/{restaurant_id}/menu` | Page of the restaurant's matching dishes. An unknown restaurant returns 404. |
| `GET /api/dishes` | Page of matching dishes across restaurants. |
| `GET /api/dishes/{dish_id}` | Dish details. Unknown or profile-ineligible dishes return 404. |

Requests may be anonymous. A browser session cookie or a valid `Authorization: Bearer …` credential applies that user's restrictions. An explicitly presented invalid credential returns 401. A bearer header takes precedence if a cookie is also present. The selected or default address supplies the discovery city when available, then the profile city. An explicit city selects a different market. Profile diet and requested diet are intersected. Exclusions are combined. The lower of the profile budget and requested maximum caps the unit price. Details and menus can be opened by ID without the implicit discovery city, while retaining dietary, allergy, and budget restrictions.

| Query parameter | Meaning |
| --- | --- |
| `q`, `city`, `cuisine` | Case-insensitive text containment in names, canonical city or alias, and canonical cuisine. |
| `diet`, `veg`, `jain_friendly` | Diet accepts `veg`, `jain`, `eggetarian`, or `nonveg`. `veg=true` selects vegetarian, while `veg=false` selects egg and nonvegetarian records. Jain requires vegetarian and the explicit flag. |
| `exclude_allergens` | Repeated or comma-separated names, normalized with the profile rules. Missing declaration metadata or an exclusion outside the catalogue vocabulary produces no eligible match for that dish. An empty declared list makes no ingredient or cross-contact assurance. |
| `min_price`, `max_price` | Unit-price limits in rupees with up to two decimal places. Responses include a decimal string in rupees and integer paise on dishes. |
| `max_price_paise`, `price_comparison` | Additional unit-price cap in integer paise. For both maximum parameters, `under` is exclusive and `up_to` is inclusive by default. |
| `min_rating`, `min_spice`, `max_spice` | Inclusive cutoffs. Rating uses restaurant ratings for restaurant discovery and dish ratings for menus and dish discovery. Spice accepts observed levels 0–5. |
| `open_now` | True selects currently open venues. False selects non-orderable venues, including unknown hours. Omission returns either. |
| `address_id`, `max_eta_minutes` | Select an address owned by the authenticated caller or use the default. Maximum ETA is inclusive and requires an open restaurant and a known estimate. Details accept `address_id` only. |
| `sort_by`, `page`, `page_size` | Sorts are `rating_desc` (default), `price_asc`, `price_desc`, `eta_asc`, `distance_asc`, and `name_asc`. ID breaks ties. Page starts at 1 and size defaults to 20, with a maximum of 100. Results include `items`, `page`, `page_size`, `total`, and `total_pages`. |

For example, use `/api/dishes?diet=veg&max_price=299.99&sort_by=price_asc` to browse vegetarian dishes under ₹300. Restaurant price sorting uses the minimum matching price. The preview is the cheapest matching dish unless sorting by ETA, which selects the fastest matching dish. All conditions are applied before pagination.

**Availability** uses a daily window in `Asia/Kolkata` with inclusive opening and exclusive closing. Overnight windows continue after midnight. A false release flag always closes the restaurant. Missing or malformed times produce `unknown`. The orderable flag describes catalogue opening status.

**ETA** uses unrounded Haversine distance from the restaurant to a usable same-city address, then rounds up `distance_km / delivery_speed_kmph × 60` for travel and adds the matching dish's preparation time. The default speed is 20 km/h because the release supplies no routing speed. Response fields are `distance_km`, `preparation_minutes`, `travel_minutes`, and `eta_minutes`. Distance is displayed to three decimals. Closed venues and unavailable locations have no ETA. The estimate does not establish road routing, stock, or a delivery guarantee.

## Cart, orders, and guardrails

Every route requires an authenticated identity. Browser writes require the session's CSRF header. An explicitly supplied evaluation or MCP bearer credential uses the same owner-scoped services. Commerce responses are private and have `Cache-Control: no-store`.

| Method and path | Result |
| --- | --- |
| `GET /api/cart` | Current cart, restaurant status, item prices and quantities, totals, budget status, and ETA when available. Optional `address_id` selects an owned location for the estimate. |
| `POST /api/cart/items` | Add `dish_id` and optional `quantity` (default 1). Adding the same dish increases that line's quantity. |
| `POST /api/cart/switch-restaurant` | Replace the reviewed cart with one dish from another restaurant after explicit browser confirmation. Requires the browser session, CSRF, `cart_id`, `cart_version`, and `dish_id`. |
| `PATCH /api/cart/items/{item_id}` | Set the line's `quantity`. |
| `DELETE /api/cart/items/{item_id}` | Remove the owned line. |
| `POST /api/cart/items/{item_id}/replace` | Atomically replace the owned line with `dish_id`. Optional `quantity` defaults to the old line's quantity. A replacement already in the cart receives the incoming quantity. |
| `DELETE /api/cart` | Explicitly clear the active cart. |
| `PATCH /api/cart/constraints` | Persist narrower temporary diet, allergen, order-total, or unit-price limits. |
| `POST /api/cart/approve-budget` | Approve a cart-specific order cap using a browser session and CSRF. Requires `cart_version`, `expected_total_paise`, and `approved_limit`. |
| `POST /api/orders/preview` | Return a quote and an expiring one-time `confirmation_id`. Request body may contain `address_id`. |
| `POST /api/orders/confirm` | Record initial approval above ₹2,000 using `confirmation_id` and `expected_total_paise`. Returns a high-value warning and `warning_id`. |
| `POST /api/orders/confirm-high-value` | Approve the warning using `confirmation_id`, `expected_total_paise`, and `warning_id`. Returns a one-time `approval_id`. |
| `POST /api/orders` | Place using `confirmation_id` and, for a high-value order, the matching `approval_id`. |
| `GET /api/orders` | Paginated owned history. Page starts at 1 and page size is at most 100. |
| `GET /api/orders/{order_id}` | Read an owned order's confirmed item, price and address snapshots. |
| `GET /api/orders/{order_id}/track` | Read order status, next scheduled simulation time, and the persisted timeline. |
| `POST /api/orders/{order_id}/cancel` | Cancel while the order is in `PLACED` or `ACCEPTED`. |

Item operations use cart-line UUIDs returned by the API. Add, quantity update, replacement and switching accept an optional owned `address_id`, with the default address or profile city used for unaddressed cart operations. Checkout requires an owned same-city delivery address. Each cart covers one restaurant. The browser offers to keep the cart or switch when the selected dish belongs to another restaurant. The switch verifies the reviewed cart version and validates the dish before committing. It retains cart restrictions and clears any prior budget exception. Replacing the sole remaining line can also switch restaurants. Failed edits preserve the cart. Successful edits advance its version and invalidate previous previews.

Totals use authoritative prices and integer paise. Delivery and additional charges are zero in the simulator. Cart edits and preview accept a `constraints` object with optional `diet`, `exclude_allergens`, `order_budget`, and `item_budget`. These combine with saved restrictions and persist for the cart. A spending limit contains `limit_paise` and an optional `comparison` of `under` or `up_to` (default). Order limits apply to the complete payable amount. Item limits apply per unit. A CSRF-protected browser approval can revise the order cap without changing the profile. It invalidates prior previews. Cart ETA adds straight-line travel time to the slowest item preparation time, assuming parallel preparation. When an otherwise usable owned address lacks coordinates, ETA is null.

### Explicit confirmation

1. Call `POST /api/orders/preview` and show the user the dishes, quantities, address, total, and expiry. Invalid or over-budget carts receive an actionable error. The default confirmation lifetime is five minutes.
2. Obtain the user's initial approval of the displayed quote. Above ₹2,000, call `/api/orders/confirm` with that quote and its total, then display the returned warning. Obtain a separate approval from the user before sending the returned `warning_id` to `/api/orders/confirm-high-value`. Exactly ₹2,000 requires only ordinary confirmation.
3. Pass the one-time confirmation ID and any required approval ID to `POST /api/orders`. IDs are opaque and stored as digests. A boolean cannot substitute for either credential. The server verifies the authenticated owner and both credentials, rechecks the order terms, consumes the confirmation, writes the order and event, and clears the cart in one transaction. HTTP authentication alone cannot tell whether a human or an agent initiated a request, so tool clients must enforce the human interaction before sending it.

```json
{"confirmation_id":"<one-time confirmation>","approval_id":"<separate high-value receipt when required>"}
```

An unknown or cross-user resource returns 404. Expired, stale, or consumed confirmations, an over-budget cart, a restaurant closure, and missing high-value approval return a structured conflict. Policy errors can include `required_action` and `details`, such as the applicable spending limit and excess in paise. Review a fresh quote and obtain fresh consent after a stale preview. Future MCP `preview_order` and `place_order` tools will use the shared services and the same authorization boundaries. [Guardrails](GUARDRAILS.md)

### Tracking and cancellation

Orders start in `PLACED` and persist events for `ACCEPTED`, `PREPARING`, `OUT_FOR_DELIVERY`, and `DELIVERED`. The defaults are 15, 45, 90, and 150 seconds after placement. The next due time and timing offsets survive restarts. The worker advances missed statuses under PostgreSQL row locks. Tracking returns a cursor ID per event for future SSE. Cancellation shares the order lock, processes any due transitions, and permits `CANCELLED` only before preparation begins. The lifecycle simulates order handling locally and never contacts a merchant, courier, or payment provider.
