# MCP server

Twiggy Genie serves Streamable HTTP at `http://127.0.0.1:8000/mcp`. The backend uses the official Python SDK `mcp==1.30.0` from its maintained 1.x line. This line retains `mcp.server.fastmcp.FastMCP` and the initialize handshake required by existing clients. The 2.x SDK has renamed the server class. [Official SDK documentation](https://py.sdk.modelcontextprotocol.io/v1/) and [supported releases](https://github.com/modelcontextprotocol/python-sdk/security)

The FastAPI application owns the SDK session-manager lifespan. The exact `/mcp` route delegates to the SDK's stateless JSON Streamable HTTP transport, with no trailing-slash redirect. Each HTTP request authenticates an opaque evaluation or regular MCP bearer through the existing credential service. The request carries its own immutable user context and each tool opens its own database session. Commerce tools dispatch to the same catalogue, cart, checkout, policy, and order services used by REST.

## Local setup and authentication

From the repository root:

```powershell
uv sync --directory backend --locked --no-python-downloads
docker compose up -d postgres redis elasticsearch
Push-Location backend
uv run --no-sync alembic upgrade head
Pop-Location
docker compose up -d --no-deps --build backend
Invoke-RestMethod http://127.0.0.1:8000/api/ready
```

Import the official local archive according to the catalogue instructions in the README if the database is empty. Request a fresh evaluation identity:

```powershell
$base = 'http://127.0.0.1:8000'
$profile = @{
  diet = 'veg'
  allergens = @('peanut')
  city = 'Hyderabad'
  budget = 500
} | ConvertTo-Json
$evaluation = Invoke-RestMethod -Method Post -Uri "$base/api/eval/token" `
  -ContentType 'application/json' -Body $profile
$evaluationToken = $evaluation.token
```

The result has the shape `{"token":"..."}`. The token is valid for its isolated evaluation identity until expiry or revocation. Keep its value private.

Regular users can log in with their own account and create an MCP credential. The browser routes use the session cookie and CSRF header.

```powershell
$login = Invoke-RestMethod -Method Post -Uri "$base/api/auth/login" `
  -ContentType 'application/json' -SessionVariable session `
  -Body (@{ email = 'YOUR_EMAIL'; password = 'YOUR_PASSWORD' } | ConvertTo-Json)
$created = Invoke-RestMethod -Method Post -Uri "$base/api/mcp/tokens" `
  -WebSession $session -ContentType 'application/json' `
  -Headers @{ 'X-CSRF-Token' = $login.csrf_token } `
  -Body '{"label":"Local MCP client"}'
$regularToken = $created.token
```

Use a client configuration for Streamable HTTP with the endpoint URL and an `Authorization: Bearer <token>` header. Keep real credentials in the client's protected configuration. A typical configuration shape is:

```json
{
  "mcpServers": {
    "twiggy": {
      "type": "streamable-http",
      "url": "http://127.0.0.1:8000/mcp",
      "headers": {"Authorization": "Bearer YOUR_TOKEN"}
    }
  }
}
```

Client-specific configuration keys vary. This server accepts directly issued bearer credentials; it does not provide an OAuth discovery or interactive OAuth flow.

## Tool schemas

Retrieve definitive input and output JSON schemas using `tools/list`. The 19 tools have typed structured results and a standard text fallback. Read-only operations carry read-only annotations, and mutations carry write annotations. The backend enforces ownership and guardrails. Phase 7 integrates hybrid retrieval and recommendation tools. [Search design](SEARCH_DESIGN.md)

| Mandatory tool | Required input and relevant optional arguments | Result |
| --- | --- | --- |
| `search_restaurants` | Optional query, city, cuisine, diet, veg, Jain, exclusions, rating, price, spice, ETA, opening status, sort, address and pagination | Eligible restaurant page, current price range, matching dish, distance and ETA |
| `get_menu` | restaurant_id; optional query, diet, allergy, price, spice, rating, ETA and pagination filters | Eligible dish page with structured tags, prices and opening status |
| `add_to_cart` | dish_id; quantity defaults to 1, optional address_id and constraints | Cart and totals |
| `view_cart` | Optional address_id | Cart, items, authoritative pricing, budget and ETA |
| `preview_order` | Optional address_id and constraints | Validated quote, confirmation ID and expiration, address, high-value requirement |
| `place_order` | confirmation_id; approval_id when required | Persisted order |
| `track_order` | order_id | Owned order, status timeline and estimated delivery |
| `cancel_order` | order_id; optional reason | Cancelled order when eligible; reason is informational |

| Supplementary tool | Input |
| --- | --- |
| `update_cart_item` | item_id, quantity; optional address_id and constraints |
| `remove_from_cart` | item_id |
| `replace_cart_item` | item_id, dish_id; optional quantity, address_id and constraints |
| `clear_cart` | confirm_clear=true after an explicit clear request |
| `set_cart_constraints` | constraints; optional address_id |
| `get_order_history` | Optional page and page_size |
| `confirm_order` | confirmation_id, expected_total_paise |
| `confirm_high_value` | confirmation_id, expected_total_paise, warning_id |
| `get_recommendations` | Optional catalogue filters and kind (`contextual` or `cart_addition`) |
| `get_similar_dishes` | dish_id; optional catalogue filters |
| `get_usual_order` | Optional catalogue filters |

Profile restrictions always apply. The optional constraints object narrows a cart's diet, excluded allergens, order budget or item budget. Limits use integer paise and `under` or `up_to` comparisons. Discovery filters use rupees for min_price/max_price or paise for max_price_paise. A caller must pass the requested temporary restrictions when editing the cart or use set_cart_constraints, since a discovery query is a read operation. Use IDs returned by the service. Catalogue names are display-only and descriptions are excluded; the nested operational projections contain structured fields used for reasoning.

## Confirmation flow

Preview the cart, present its actual items, address, total, and expiry to the human, and wait for explicit approval. For totals up to ₹2,000, call place_order with the preview's confirmation ID. Above ₹2,000, call confirm_order with the confirmation ID and exact displayed paise total after initial approval. Show the returned warning, obtain separate human approval, and call confirm_high_value with the warning ID and the same quote. Pass its approval ID to place_order.

The server validates the persisted state and atomically consumes the confirmation during placement. External MCP clients are responsible for collecting genuine human approval and keeping one-time identifiers private. An authenticated client may issue allowed calls on behalf of its user. [Guardrails](GUARDRAILS.md)

## Verification with official clients

Run the reproducible Python client from the backend directory. This creates an isolated evaluation identity, orders one eligible catalogue item with explicit simulated approval, tests invalid and reused confirmations, tracks, and cancels the order.

```powershell
uv run --no-sync python -m scripts.verify_mcp --base-url http://127.0.0.1:8000 --city Hyderabad --budget 500 --approve-simulated-order
```

For the official Inspector, use a supported Node version and its legacy protocol mode with the 1.x Python SDK. The following CLI examples use a placeholder token. Use a fresh evaluation token in the actual private client configuration.

```powershell
npx.cmd -y @modelcontextprotocol/inspector@2.20.0 --cli --protocol-era legacy http://127.0.0.1:8000/mcp --transport http --method tools/list --header "Authorization: Bearer YOUR_TOKEN"
npx.cmd -y @modelcontextprotocol/inspector@2.20.0 --cli --protocol-era legacy http://127.0.0.1:8000/mcp --transport http --method tools/call --tool-name view_cart --header "Authorization: Bearer YOUR_TOKEN"
```

The Inspector UI can also connect through its local proxy using Streamable HTTP and custom authorization headers. [Official Inspector CLI documentation](https://github.com/modelcontextprotocol/inspector/blob/main/clients/cli/README.md)

## Errors, observability and deployment

HTTP 401 with `WWW-Authenticate: Bearer` indicates missing, expired, revoked or invalid credentials. HTTP 421 indicates an unsupported Host header, and HTTP 403 indicates an unsupported Origin. The SDK owns protocol errors and content negotiation. Domain rejections are MCP tool results with `isError: true`, structured `error` information, a text fallback, and an actionable error code. Examples include `diet_violation`, `allergen_conflict`, `budget_exceeded`, `confirmation_stale`, and `confirmation_consumed`. Unowned resources return generic `not_found`.

Tool execution events record correlation ID, known tool name, elapsed milliseconds, result, and safe error code or policy category. Credentials, addresses and approval secrets are omitted. Use the correlation ID to match a policy event.

For remote operation configure explicit `MCP_ALLOWED_HOSTS` and `MCP_ALLOWED_ORIGINS`, install HTTPS at the reverse proxy, forward the Authorization header and preserve the exact MCP route. Keep PostgreSQL private and run Alembic before starting the application. The SDK's Host/Origin checks and request-size limit remain enabled. HTTP is bound to loopback in Compose. Direct browser cross-origin calls are subject to the existing CORS allowlist; clients using the Inspector proxy do not need browser CORS access to the server. Commerce and delivery remain simulated.

## Local verification

- Phase 5 migration applied to the persistent development PostgreSQL database. The counts of users, restaurants, dishes, carts and orders matched before and after migration. The backend readiness check passed.
- The official Python client initialized protocol `2025-11-25`, inspected 16 typed tools, selected `R034` / `D0827` for ₹184 with a 30-minute ETA, rejected invalid and replayed confirmations, placed order `ec164d72-ae9a-4e3e-9f84-dff9cb512330`, tracked and cancelled it.
- Fifteen real HTTP integration tests passed, including all eight official injected records, concurrent account isolation, regular and evaluation bearer credentials, policy rejection, and staged high-value checkout.
- The official Inspector CLI 2.20.0 ran with a compatible temporary Node 22.23.4 runtime. It connected using a fresh evaluation token, discovered all 16 tools with input and output schemas, and successfully invoked `view_cart` with structured output. The verification used a temporary ignored configuration that was removed after use.
- The complete backend suite passed all 186 tests. Ruff lint, formatting and the uv lockfile consistency check passed.
