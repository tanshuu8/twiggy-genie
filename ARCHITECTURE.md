# Twiggy Genie architecture

Twiggy Genie is a modular monolith. One backend owns HTTP entry points, infrastructure connections, business rules, and MCP tools. Redis and Elasticsearch are optional for readiness. PostgreSQL is required for a ready API.

```mermaid
flowchart LR
    Browser["React customer app"] -->|"REST and order SSE"| API["FastAPI"]
    Ops["Readiness caller"] -->|"GET /api/ready"| API
    API --> Probes["Infrastructure probes"]
    Browser -->|"Identity and profile routes"| API
    API --> Identity["Browser sessions and bearer identity"]
    Identity --> PG
    API --> Catalogue["Shared catalogue and eligibility services"]
    Catalogue --> PG
    Probes --> PG["PostgreSQL + pgvector"]
    Probes --> Redis["Redis (optional)"]
    Probes --> Elastic["Elasticsearch (optional)"]

    Browser -->|"Text and reviewed voice transcripts"| Agent["LangGraph"]
    Agent --> MCP["Streamable HTTP /mcp"]
    External["External MCP clients"] --> MCP
    MCP --> Services["Shared commerce services"]
    API --> Services
    Services --> PG
```

## Module responsibilities

| Module | Responsibility |
| --- | --- |
| `api`, `schemas` | HTTP routing and typed request or response contracts. |
| `core` | Settings, error envelopes, request correlation, and JSON application logging. |
| `database`, `migrations` | Async engine and session lifecycle, ORM metadata and Alembic schema history. |
| `infrastructure` | Independently check configured dependencies and report their availability. |
| `models`, `services` | Identity persistence, authentication, user-scoped profile and address operations, and atomic evaluation issuance. |
| `guardrails` | Deterministic eligibility, spending and confirmation policies, structured decisions, and catalogue data projections. |
| `mcp_server` | Official FastMCP Streamable HTTP transport, bearer authentication, typed tools and execution logging. |
| `agent`, `llm` | Planned conversation state machine and provider adapter. |
| `search`, `recommendations` | Optional retrieval, fusion, contextual and user-aware recommendations. |
| `frontend/src/features/chat`, `services/order_stream.py` | Browser speech input and playback, shared chat requests, and authenticated order event streaming. |
| `frontend/src` | Router, query cache, API client, shared UI, and feature boundaries. |

## Request flow

Uvicorn passes requests to FastAPI. The application accepts a UUID correlation ID or generates one, enforces CORS for configured browser origins, and routes the request. Liveness returns immediately. Readiness runs a PostgreSQL `SELECT 1`, Redis `PING`, and an Elasticsearch cluster-health request concurrently when configured. PostgreSQL failure yields 503. Redis and Elasticsearch failures are visible individually and allow degraded operation. The app logs a request ID, route template, and status. Responses and diagnostics omit infrastructure URLs, incoming tokens, and raw exception messages.

Application lifespan owns the connection pools, initializes them without eagerly contacting optional services, and closes them during shutdown. Alembic uses the same PostgreSQL settings. The Phase 2 migration installs identity tables and the canonical allergen vocabulary. The [catalogue schema proposal](docs/DATABASE_DESIGN.md) remains separate.

## Identity boundaries

Browser routes resolve the HTTP-only session cookie and require session-bound CSRF on mutations. MCP credentials and public evaluation issuance use expiring opaque bearer credentials with stored digests. Each authenticated request constructs its own user context. Services use that context to scope reads and writes. An evaluation identity is a fresh user with its own profile, restrictions, and delivery location, so later commerce services can apply the same rules to both account types. See [authentication and identity](docs/AUTHENTICATION.md) for the schema diagram and lifecycle.

## Catalogue query flow

Phase 3 HTTP catalogue routes call shared catalogue services. The SQL pipeline scopes restaurants by city, cuisine, and live hours, then applies every diet, allergen, price, spice, and ETA condition to the same dish before grouping restaurants or paging. Availability uses an injected time and source closure flag. Location comes from an owned selected or default address, and delivery estimates use an approximate straight-line model. Raw descriptions remain in the local archive and have no route into operational search or response schemas.

## MCP and planned conversation flow

External clients call the official FastMCP Streamable HTTP endpoint at `/mcp` with per-user bearer tokens. The server resolves authentication for each request, validates typed inputs, and delegates to shared commerce services in a request-scoped database session. Stateless transport avoids shared identity state. The future LangGraph workflow will connect to the same real endpoint. [MCP setup](docs/MCP_SETUP.md)

## Cart, checkout, and order lifecycle

Cart edits and checkout serialize on the owner and cart rows. Profile and address writes share the owner lock. Checkout additionally takes PostgreSQL share locks on the current restaurant and dishes, then reuses the catalogue eligibility and availability rules. Preview binds a canonical quote digest to the owner, cart version, items, prices, owned address and profile restrictions. Checkout re-derives the quote and compares it under lock. Order snapshots and the initial event, single-use confirmation consumption, and the versioned cart reset commit together. A unique confirmation FK and unique cart/version pair constrain duplicate creation.

Orders store simulation offsets and their next due time. Workers lock due orders with `FOR UPDATE SKIP LOCKED` and advance through any missed transitions from PostgreSQL. Cancellation uses the same order lock and accounts for due states before checking eligibility. Events are append-only and indexed by order and event ID for SSE replay. Simulated transition clocks are separate from estimated delivery time. [PostgreSQL queue locking](https://www.postgresql.org/docs/16/sql-select.html)

Text and speech share a user-scoped conversation ID and PostgreSQL checkpoints. LangGraph uses native tool declarations through a provider-independent interface. The default adapter uses Groq GPT-OSS 120B and keeps the model outside the checkout authorization path. The authenticated MCP client remains the only path from the agent to commerce services.

## Guardrails and search

Phase 5 shares dietary and allergen predicates across discovery, cart edits, and checkout. A cart persists narrowed request constraints and an optional browser-approved budget revision. A high-value warning has a distinct server-issued receipt and precedes the second approval. Operational catalogue projections expose structured fields, and raw descriptions remain confined to the local archive. See [commerce guardrails](docs/GUARDRAILS.md) and [security analysis](docs/SECURITY_ANALYSIS.md).

Phase 7 adds Elasticsearch lexical search, exact pgvector retrieval with optional local CPU embeddings, rank fusion and bounded caching. PostgreSQL eligibility scopes candidate retrieval and is reapplied during hydration. Recommendations use reviewed catalogue attributes, contextual meal periods, the authenticated user's delivered history, and minimum-support co-occurrences. Optional service outages retain SQL search and commerce. See [search design](docs/SEARCH_DESIGN.md) and [recommendations](docs/RECOMMENDATIONS.md).

Voice input stays in the browser until the user sends the reviewed transcript. The client changes only the chat request's `input_mode`. LangGraph, MCP calls, checkpoint storage and checkout approval are shared. The tracking stream reads the same persisted order history as the tracking REST endpoint. Each connection authenticates first and verifies ownership before emitting an event. Database connections are released between reads. Browser reconnects resume from `Last-Event-ID`. See [voice and tracking](docs/VOICE_AND_TRACKING.md).

Phase 8 adds an authenticated chat API, a LangGraph workflow, and PostgreSQL checkpoints. The graph reaches commerce through the existing Streamable HTTP MCP server using a scoped per-turn credential. Checkout uses server-side preview receipts and explicit approval across new user turns. See [agent architecture](docs/AGENT_ARCHITECTURE.md) and [chat streaming](docs/CHAT_STREAMING.md).

## Render Free deployment

One Uvicorn worker serves the compiled React application, API, chat and tracking SSE, and authenticated `/mcp` from a single HTTPS origin. The agent connects to the same MCP server through loopback on Render's assigned port. The production factory derives browser and MCP allowlists from `RENDER_EXTERNAL_URL` and requires secure cookies. The local Vite and Compose workflows remain separate.

The direct Neon connection uses certificate and hostname verification through asyncpg for application queries and psycopg for LangGraph checkpoints. The order simulator scans pending transitions at startup, sleeps until the next due time and wakes on a committed checkout. The liveness probe performs no database queries. Upstash Redis uses TLS. PostgreSQL handles retrieval in the free profile, which omits the Elasticsearch node and embedding runtime. The pgvector extension remains installed. [Deployment guide](docs/DEPLOYMENT.md)

## Trade-offs

A single Python application keeps deployment and transaction boundaries straightforward. PostgreSQL remains the source of truth. Redis and Elasticsearch add specialized capabilities and independent availability concerns. The health API reports those concerns explicitly. The browser supports account management, discovery, text and voice ordering, checkout and order tracking.
