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
| `min_price`, `max_price` | Inclusive rupee limits with up to two decimal places. Responses include a decimal string in rupees and integer paise on dishes. |
| `min_rating`, `min_spice`, `max_spice` | Inclusive cutoffs. Rating uses restaurant ratings for restaurant discovery and dish ratings for menus and dish discovery. Spice accepts observed levels 0–5. |
| `open_now` | True selects currently open venues. False selects non-orderable venues, including unknown hours. Omission returns either. |
| `address_id`, `max_eta_minutes` | Select an address owned by the authenticated caller or use the default. Maximum ETA is inclusive and requires an open restaurant and a known estimate. Details accept `address_id` only. |
| `sort_by`, `page`, `page_size` | Sorts are `rating_desc` (default), `price_asc`, `price_desc`, `eta_asc`, `distance_asc`, and `name_asc`. ID breaks ties. Page starts at 1 and size defaults to 20, with a maximum of 100. Results include `items`, `page`, `page_size`, `total`, and `total_pages`. |

For example, use `/api/dishes?diet=veg&max_price=299.99&sort_by=price_asc` to browse vegetarian dishes under ₹300. Restaurant price sorting uses the minimum matching price. The preview is the cheapest matching dish unless sorting by ETA, which selects the fastest matching dish. All conditions are applied before pagination.

**Availability** uses a daily window in `Asia/Kolkata` with inclusive opening and exclusive closing. Overnight windows continue after midnight. A false release flag always closes the restaurant. Missing or malformed times produce `unknown`. The orderable flag describes catalogue opening status.

**ETA** uses unrounded Haversine distance from the restaurant to a usable same-city address, then rounds up `distance_km / delivery_speed_kmph × 60` for travel and adds the matching dish's preparation time. The default speed is 20 km/h because the release supplies no routing speed. Response fields are `distance_km`, `preparation_minutes`, `travel_minutes`, and `eta_minutes`. Distance is displayed to three decimals. Closed venues and unavailable locations have no ETA. The estimate does not establish road routing, stock, or a delivery guarantee.
