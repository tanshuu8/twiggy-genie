# Phase 2 API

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
