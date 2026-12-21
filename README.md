# Twiggy Genie

Twiggy Genie is an India AI Open Round 2 project for food ordering through text, voice, and external MCP clients. Phase 1B provides a FastAPI service with liveness and readiness checks, an async database and migration setup, a React development landing screen, and local Compose infrastructure.

The official v1 competition dataset is available. The local release audit verified 120 restaurants, 3,000 dishes, and 40 evaluation intents. Catalogue models, user profiles, orders, MCP tools, recommendations, and conversational ordering are scheduled for later phases.

## Stack

- Backend uses Python 3.12, FastAPI, Uvicorn, Pydantic Settings, SQLAlchemy 2 async, asyncpg, Alembic, redis-py, and HTTPX for Elasticsearch readiness.
- Infrastructure uses PostgreSQL 16 with pgvector, Redis, and optional Elasticsearch.
- Frontend uses React, Vite, strict TypeScript, Tailwind CSS, React Router, TanStack Query, Lucide, and Framer Motion. Zustand is available for later client state. UI components follow shadcn-compatible local composition and class merging.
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

For a native Windows run, set `POSTGRES_PASSWORD` in `.env` if you have a development database. Leave it blank for a liveness-only run. Open two PowerShell terminals from the repository root.

```powershell
uv run --directory backend --no-sync uvicorn app.main:create_app --factory --host 127.0.0.1 --port 8000 --reload --no-access-log --no-proxy-headers
```

```powershell
Set-Location frontend
npm.cmd run dev
```

Open [the frontend](http://localhost:5173), [API docs](http://localhost:8000/docs), [liveness](http://localhost:8000/api/health), or [readiness](http://localhost:8000/api/ready). The landing screen checks liveness. Readiness returns HTTP 503 when PostgreSQL is missing or unreachable. It returns HTTP 200 with `degraded` when PostgreSQL is reachable and an optional dependency is missing or unreachable.

## Docker development

Start Docker Desktop and select the Linux engine. Copy `.env.example` to the root `.env` using the command above and set a unique local `POSTGRES_PASSWORD` before first start. Compose uses port 55432 by default on the host to avoid a native PostgreSQL instance at 5432. Service URLs inside containers use the Compose DNS names.

```powershell
docker compose config --quiet
docker compose up -d --build --wait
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

To inspect the migration foundation from the repository root, run `uv run --directory backend --no-sync alembic heads`. The history is empty until the first dataset-backed model is added.

## Environment variables

Use the root `.env` for development. Process environment variables take precedence. Compose injects the same settings into its containers and maps the infrastructure addresses to its internal network. Prefix only public browser settings with `VITE_`.

| Variable | Purpose |
| --- | --- |
| `APP_ENVIRONMENT` | `local`, `test`, or `production`. Production disables OpenAPI and Swagger. |
| `LOG_LEVEL` | Minimum level for structured application events. |
| `CORS_ORIGINS` | JSON array of explicit browser origins. |
| `PROBE_TIMEOUT_SECONDS` | Per-dependency readiness timeout. |
| `POSTGRES_HOST`, `POSTGRES_PORT` | PostgreSQL location for the native app. Compose also uses the port for its host binding. |
| `POSTGRES_DB`, `POSTGRES_USER`, `POSTGRES_PASSWORD` | PostgreSQL connection settings. Blank password disables the native PostgreSQL integration. |
| `REDIS_URL`, `ELASTICSEARCH_URL` | Optional dependency URLs. Blank leaves the integration unconfigured in native runs. |
| `VITE_API_URL` | Browser-facing API base URL. |

See [ARCHITECTURE.md](ARCHITECTURE.md) and [ROADMAP.md](ROADMAP.md) for planned work.
