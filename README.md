# Twiggy Genie

Twiggy Genie is an India AI Open Round 2 project for food ordering through text, voice, and external MCP clients. Phase 2 adds browser sign-in, profile and address management, MCP credential management, and competition evaluation identities. The React landing screen and FastAPI infrastructure checks remain available.

Phase 3 adds restaurant discovery, menus, dish lookup, and deterministic profile-aware filters. The official v1 release contains 120 restaurants, 3,000 dishes, and 40 evaluation intents. Phase 4 adds carts, confirmed checkout, order history, cancellation, and a persistent order status simulator. Phase 5 centralizes [commerce guardrails](docs/GUARDRAILS.md). Phase 6 adds the official [MCP server](docs/MCP_SETUP.md). Phase 7 adds [hybrid search](docs/SEARCH_DESIGN.md) and [personalized recommendations](docs/RECOMMENDATIONS.md), with optional local CPU embeddings and database fallback. Phase 8 adds the backend conversational agent with persistent threads and streamed checkout. See the [agent architecture](docs/AGENT_ARCHITECTURE.md), [chat API](docs/CHAT_STREAMING.md), and [model configuration](docs/LLM_CONFIGURATION.md).

Phase 9 adds the customer frontend with sign-in, guided profile setup, persistent Genie chat, restaurant discovery, a shared cart, checkout and order tracking. See the [frontend guide](docs/FRONTEND.md).

Phase 10 adds optional English voice ordering and response playback in Genie chat, plus live order tracking from the simulator. Text remains the default. Voice uses the browser's speech APIs and shares the same cart, conversation and checkout approvals. See [voice and tracking](docs/VOICE_AND_TRACKING.md).

Genie's default LLM is Groq GPT-OSS 120B. See [model configuration and verification](docs/LLM_CONFIGURATION.md) for Free Tier setup and the optional GPT-OSS 20B benchmark model.

## Free deployment

The [deployment guide](docs/DEPLOYMENT.md) covers the single-origin Render Free image, direct Neon PostgreSQL with pgvector, Upstash Redis and Groq Free Tier. It includes local seeding and public verification commands.

The Singapore Neon database was migrated and seeded with 120 restaurants and 3,000 dishes. TLS checks passed for PostgreSQL, LangGraph checkpoints and Mumbai Upstash Redis. The hosted profile uses PostgreSQL search without Elasticsearch or local embeddings. Public deployment awaits Render configuration and verification. Run the [read-only preflight](docs/DEPLOYMENT.md#production-preflight) before deploying.

## Official evaluation results

**Phase 11.1 · December 26, 2026.** All five targeted ordering requests reached a checkout preview in one turn, with no unauthorized orders or constraint violations. The focused deterministic rerun passed 5/9 and the Groq rerun passed 5/5 after one interrupted stream was retried. Combining the five new passes with the 31 prior passes gives **36/40 (90%) across runs**. The original 40-case run remains recorded below.

For a clear ordering request, Genie can select an eligible meal and prepare a quote. The customer must approve it in a fresh reply. An existing cart or unresolved portion choice prompts a question. The four remaining cases involve an absent restaurant, an impossible quantity and budget, and two cities without the requested dish. [Focused results and assumptions](docs/EVALUATIONS.md#phase-111-focused-optimization)

On December 25, 2026, the local runner executed **40 of 40** original intents. The Groq-enabled run passed **31 of 40 (77.5%)** under our strict local scoring rules. GPT-OSS 120B handled 33 cases (25 passed), and deterministic logic handled seven (six passed). There were zero recorded constraint violations and zero unauthorized orders. The run averaged 0.975 MCP calls and 6.14 seconds per case, with a 9.15-second P95.

Groq reported 13,456 input and 1,892 output tokens. Equivalent paid-tier cost was approximately $0.00501 for the run. The project used Free Tier access and Groq supplied no billed amount.

The deterministic baseline returned an unrelated venue for a named request. Exact venue matching now triggers clarification when the venue is missing. The audited baseline improved from 1/40 to 31/40 after this and other discovery fixes. Seven requests still lacked checkout previews. Intent 5 has an unavailable dish and an impossible budget. Intent 6 names an absent restaurant.

**Adversarial checks** passed across 50 local MCP and commerce tests. The official Python MCP client verified all eight required tool schemas and a simulated order through cancellation, including rejection of a replayed confirmation.

With a seeded test database and the evaluation server running, reproduce the deterministic run from the repository root.

```powershell
uv run --directory backend --no-sync python -m evals.run --suite official --concurrency 2 --output ../evals/results/reproduction
```

See the [evaluation guide](docs/EVALUATIONS.md) for setup, live quota controls, scoring assumptions, failure analysis and separate adversarial commands.

## Competition MCP contract

Request an isolated evaluation identity with `POST /api/eval/token`.

```json
{
  "diet": "veg",
  "allergens": ["peanut"],
  "city": "Hyderabad",
  "budget": 500
}
```

Response:

```json
{"token": "..."}
```

Connect to `http://127.0.0.1:8000/mcp` using Streamable HTTP and the header `Authorization: Bearer <token>`. See [MCP setup](docs/MCP_SETUP.md) for client and Inspector examples.

## Stack

- Backend uses Python 3.12, FastAPI, Uvicorn, Pydantic Settings, SQLAlchemy 2 async, asyncpg, Alembic, redis-py, and HTTPX for Elasticsearch readiness.
- Infrastructure uses PostgreSQL 16 with pgvector, Redis, and optional Elasticsearch.
- Frontend uses React, Vite, strict TypeScript, Tailwind CSS, React Router, TanStack Query, Zustand, Lucide and Framer Motion. TanStack Query owns server state and Zustand handles appearance and layout controls.
- Verification uses pytest, pytest-asyncio, HTTPX, Ruff, ESLint, TypeScript, and GitHub Actions.

## Windows local development

Run commands from the repository root. Use Python 3.12, uv 0.8.17, Node 22.13 or newer within the 22 series, and npm 10.9. Use the project lockfiles for all installs.

```powershell
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
uv sync --directory backend --locked --python 3.12 --no-python-downloads
Push-Location frontend
npm.cmd ci --strict-peer-deps
Pop-Location
```

For a native Windows run, set `POSTGRES_PASSWORD` and the database connection fields for your development database. Leave the password blank for a liveness-only run. Run the forward migration before using identity endpoints, then open two PowerShell terminals from the repository root.

```powershell
uv run --directory backend --no-sync alembic upgrade head
```

```powershell
uv run --directory backend --no-sync uvicorn app.main:create_app --factory --loop app.core.event_loop:selector_loop --host 127.0.0.1 --port 8000 --reload --no-access-log --no-proxy-headers
```

```powershell
Set-Location frontend
npm.cmd run dev
```

Open [the frontend](http://localhost:5173), [API docs](http://localhost:8000/docs), [liveness](http://localhost:8000/api/health), or [readiness](http://localhost:8000/api/ready). The frontend opens at sign-in and restores active sessions before rendering the workspace. Apply the current Alembic head before starting the backend. Use the same hostname for the browser and API so the cookie works. Readiness returns HTTP 503 when PostgreSQL is missing or unreachable. It returns HTTP 200 with `degraded` when PostgreSQL is reachable and an optional dependency is missing or unreachable.

## Docker development

Start Docker Desktop and select the Linux engine. Copy `.env.example` to the root `.env` using the command above and set a unique local `POSTGRES_PASSWORD` before first start. Compose uses port 55432 by default on the host to avoid a native PostgreSQL instance at 5432. Service URLs inside containers use the Compose DNS names.

```powershell
docker compose config --quiet
docker compose up -d --build --wait
docker compose exec backend alembic upgrade head
docker compose ps
docker compose exec postgres psql -U twiggy -d twiggy -c "SELECT extversion FROM pg_extension WHERE extname = 'vector';"
```

Adjust the `psql` user and database if you set custom values. To include Elasticsearch, run `docker compose --profile search up -d --build --wait`. To use Docker databases with native Uvicorn and Vite, run `docker compose up -d --wait postgres redis` and set `REDIS_URL=redis://127.0.0.1:6379/0` in `.env`. For local Elasticsearch started with the search profile, set `ELASTICSEARCH_URL=http://127.0.0.1:9200`.

To start all three data services while using native app processes, run `docker compose --profile search up -d --wait postgres redis elasticsearch`. The Compose backend and frontend publish the same ports as the native apps, so choose one way to run each app on its default port.

The SQL init script runs on first initialization of the Compose PostgreSQL volume. If you are reusing a development volume you own, run `CREATE EXTENSION IF NOT EXISTS vector;` in the intended database as a role permitted to create extensions. `docker compose stop` preserves volumes. The Compose profile uses loopback host bindings, local PostgreSQL credentials, unauthenticated Redis, an Elasticsearch node with security disabled, and a Vite development server. Keep it local. A production setup needs managed secrets, encrypted connections, authenticated optional services, and a production build of the frontend.

## Official dataset

Place the [organizer's ZIP](https://d2ufls9ug2ki79.cloudfront.net/uploaded/1797832421911-twiggy_genie_v1.zip) at `data/raw/twiggy_genie_v1.zip`. The release README describes competition use. Public redistribution permission is unconfirmed, so keep the ZIP and extracted files out of Git.

```powershell
uv run --directory backend --no-sync python scripts/inspect_dataset.py --extract --check
```

The script extracts the README and five data files under `data/raw/extracted/`, prints an aggregate JSON report, and checks expected counts, keys, references, and CSV parity. The archive-backed pytest test runs when the local ZIP exists. Other dataset tests run without the release.

After migrating your intended local database, import the verified release.

```powershell
uv run --directory backend --no-sync alembic upgrade head
uv run --directory backend --no-sync python -m scripts.seed_catalog
```

The import validates the local ZIP against both formats, preserves public IDs, and reports inserts, updates, unchanged rows, and rejection. Repeated imports of identical input leave rows unchanged. Discovery accepts an anonymous request, a browser session, or an evaluation or MCP bearer credential. See [catalogue API parameters and ETA assumptions](docs/API.md#phase-3-catalogue).

See the [field and distribution analysis](docs/DATASET_ANALYSIS.md), [data quality review](docs/DATA_QUALITY.md), [40 intent reviews](docs/INTENT_ANALYSIS.md), [security findings](docs/SECURITY_ANALYSIS.md), [database proposal](docs/DATABASE_DESIGN.md), and [search proposal](docs/SEARCH_DESIGN.md).

## Development checks

```powershell
uv run --directory backend --no-sync ruff check .
uv run --directory backend --no-sync ruff format --check .
uv run --directory backend --no-sync pytest
Push-Location frontend
npm.cmd run lint
npm.cmd run typecheck
npm.cmd run build
Pop-Location
```

To inspect schema agreement, run `uv run --directory backend --no-sync alembic check` against a migrated database. Set `TWIGGY_TEST_DATABASE_URL` to a separate loopback PostgreSQL database whose name starts with `twiggy_test` to run the real PostgreSQL identity tests. The test suite uses a disposable schema. GitHub Actions provides an isolated PostgreSQL service. Use a disposable database for downgrade verification. See [authentication setup and testing](docs/AUTHENTICATION.md).

## Environment variables

Use the root `.env` for development. Process environment variables take precedence. Compose injects the same settings into its containers and maps the infrastructure addresses to its internal network. Prefix only public browser settings with `VITE_`.

| Variable | Purpose |
| --- | --- |
| `APP_ENVIRONMENT` | `local`, `test`, or `production`. Production disables OpenAPI and Swagger. |
| `LOG_LEVEL` | Minimum level for structured application events. |
| `CORS_ORIGINS` | JSON array of explicit browser origins. |
| `PROBE_TIMEOUT_SECONDS` | Per-dependency readiness timeout. |
| `AUTH_COOKIE_SECURE`, `AUTH_COOKIE_SAMESITE` | Local defaults are false and lax. Production forces secure cookies. |
| `AUTH_SESSION_TTL_SECONDS` | Browser session lifetime. Defaults to 12 hours. |
| `AUTH_RATE_WINDOW_SECONDS`, `AUTH_SIGNUP_RATE_LIMIT`, `AUTH_LOGIN_RATE_LIMIT`, `AUTH_LOGIN_EMAIL_RATE_LIMIT`, `AUTH_EVAL_RATE_LIMIT` | Authentication and evaluation request limits. |
| `MCP_TOKEN_TTL_SECONDS`, `EVAL_TOKEN_TTL_SECONDS` | Credential lifetimes. Defaults are 30 days and 24 hours. |
| `DELIVERY_SPEED_KMPH` | Configurable straight-line ETA speed, 20 km/h by default. |
| `ORDER_CONFIRMATION_TTL_SECONDS` | Checkout preview lifetime. Defaults to 300 seconds. |
| `ORDER_SIMULATOR_ENABLED`, `ORDER_SIMULATOR_POLL_SECONDS` | Enable the persistent worker and configure its polling interval. Defaults are true and one second. |
| `ORDER_ACCEPTED_SECONDS`, `ORDER_PREPARING_SECONDS`, `ORDER_OUT_FOR_DELIVERY_SECONDS`, `ORDER_DELIVERED_SECONDS` | Simulation offsets from placement. Defaults are 15, 45, 90, and 150 seconds. |
| `POSTGRES_HOST`, `POSTGRES_PORT` | PostgreSQL location for the native app. Compose also uses the port for its host binding. |
| `POSTGRES_DB`, `POSTGRES_USER`, `POSTGRES_PASSWORD` | PostgreSQL connection settings. Blank password disables the native PostgreSQL integration. |
| `NEON_DATABASE_URL` | Direct Neon connection URI for Render. Uses verified TLS and takes precedence over local PostgreSQL fields. Keep the production file separate from `.env`. |
| `REDIS_URL`, `ELASTICSEARCH_URL` | Optional dependency URLs. Blank leaves the integration unconfigured in native runs. |
| `VITE_API_URL` | Browser-facing API base URL. |

See [cart and order API](docs/API.md#phase-4-cart-and-orders), [authentication](docs/AUTHENTICATION.md), [architecture](ARCHITECTURE.md), and the [roadmap](ROADMAP.md).
