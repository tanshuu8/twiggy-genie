# Twiggy Genie on free hosting

The deployment uses one Render Free Docker web service in Singapore. It serves React, FastAPI, LangGraph and the authenticated Streamable HTTP MCP endpoint from the same HTTPS origin. Neon stores the catalogue, identities, orders and checkpoints. Upstash provides a TLS Redis connection. Groq uses the existing Free Tier project. PostgreSQL handles search. Local Elasticsearch and embedding support remain available through the development configuration.

## 1. Check the accounts

Use the existing Free plans. Keep billing disabled and stop if a provider requires a payment method. Check the dashboard usage before deploying. The published limits below were checked on December 26, 2026. The dashboards show your actual remaining allowances.

| Provider | Published Free allowance | What to check |
| --- | --- | --- |
| Render | 512 MB, 0.1 CPU and 750 instance hours per workspace per month | Workspace usage, bandwidth and build minutes. The service sleeps after 15 minutes without incoming traffic. Render estimates about a minute to wake. [Free services](https://render.com/docs/free) · [Compute](https://render.com/docs/compute-plans) |
| Neon | 100 CU-hours, 1 GB storage and 5 GB public transfer per project | Project usage and the five-minute idle timeout. At 0.25 CU, 100 CU-hours cover 400 active hours. The simulator waits for checkout or a scheduled transition to avoid continuous polling. [Neon plans](https://neon.com/docs/introduction/plans) |
| Upstash | 250 MB, 500,000 commands and 10 GB bandwidth monthly | Database usage and the Free plan. The cache is optional for PostgreSQL search. The deployed service checks connectivity during readiness. [Redis pricing](https://upstash.com/docs/redis/overall/pricing) |
| Groq | GPT-OSS 120B at 10 requests/minute, 100/day, 8,000 tokens/minute, 200,000/day | Project limits and remaining quota. A local probe returned 97 daily requests and 7,863 minute tokens remaining at that instant. [Groq limits](https://console.groq.com/docs/rate-limits) |

## 2. Prepare Neon

In the [Neon console](https://console.neon.tech/), create a dedicated Free project with a nearby region, preferably Singapore. Use the default branch and an empty database such as `neondb`. Choose **Connect**, disable connection pooling and copy the direct PostgreSQL URI. The host should end in `.neon.tech` without `-pooler`. Both the PostgreSQL driver and the LangGraph checkpoint driver verify the TLS certificate and host.

For a new empty database, open an interactive PowerShell terminal from the repository root. Keep the authorized archive at `data/raw/twiggy_genie_v1.zip` locally. The existing Singapore database has already been prepared. Use the preflight below for that database.

```powershell
uv run --directory backend --no-sync python -m scripts.prepare_neon
```

Paste the URI at the hidden prompt. Verify the reported host and database name before typing the name to proceed. The script runs Alembic against this connection, installs pgvector, imports the private release and prints the database size. Expect 120 restaurants and 3,000 dishes. The archive and credentials stay out of the Docker build and Git.

## 3. Prepare Upstash

In the [Upstash console](https://console.upstash.com/), create one regional Redis database on the Free plan in the nearest available region. Copy the TLS Redis connection string from the connection details. It uses `rediss://default:<password>@<endpoint>:<port>`. Use the Redis TCP connection, with the password URL-encoded if necessary. [Upstash connection guide](https://upstash.com/docs/redis/howto/connect-client)

## Production preflight

On December 26, 2026, the Singapore Neon database reached Alembic head `20261222_agent`. The verified import inserted 120 restaurants and 3,000 dishes with zero rejections. pgvector 0.8.7 returned a norm of 5 for the test vector. The client verified the Neon TLS 1.3 certificate and hostname. The LangGraph connection also verified TLS and read all ten checkpoint schema versions. Mumbai Upstash responded to a certificate-verified TLS 1.3 PING.

The production factory returned HTTP 200 for readiness and search using the PostgreSQL fallback. An anonymous MCP request returned HTTP 401. The Neon hostname temporarily failed to resolve on Windows and Docker. After DNS recovered, the read-only preflight returned 20 eligible dishes and the rebuilt Linux image independently verified managed service readiness, catalogue counts and checkpoint TLS. If DNS fails again, check the direct endpoint in Neon and retry the read-only preflight. The successful import requires no repeat migration.

The read-only preflight uses `.env.production.local` and reads the Groq key from `.env` if needed. It accepts `UPSTASH_REDIS_URL` or `REDIS_URL` and extracts a nested `REDIS_URL=` assignment. It makes no inference requests and disables the simulator while checking. Run it while the catalogue has open venues.

```powershell
uv run --directory backend --no-sync python -m scripts.verify_production
```

## 4. Deploy the single web service

Use the repository version containing the verified TLS changes. Render builds from GitHub, so local edits must be published before the build. The Blueprint supplies these settings automatically. For a manual web service, use the same values.

| Dashboard field | Value |
| --- | --- |
| Repository and branch | `tanshuu8/twiggy-genie` · `main` |
| Service and runtime | Web Service · Docker |
| Name and region | `twiggy-genie` · Singapore |
| Instance type | Free |
| Root directory | Leave blank for the repository root |
| Dockerfile path and build context | `./Dockerfile.render` · `.` |
| Docker command | Leave blank to use the image CMD |
| Health check and automatic deploys | `/api/health` · Off |
| Persistent disk and pre-deploy command | Leave unset |

The only secrets are `NEON_DATABASE_URL`, `REDIS_URL` and `GROQ_API_KEY`. For a manual service, copy these non-secret values from `render.yaml`.

```dotenv
APP_ENVIRONMENT=production
LLM_PROVIDER=groq
LLM_MODEL=openai/gpt-oss-120b
SEARCH_EMBEDDINGS_ENABLED=false
AGENT_MAX_MODEL_CALLS=2
AGENT_MAX_RETRIES=0
AGENT_TIMEOUT_SECONDS=85
AGENT_TOOL_TIMEOUT_SECONDS=25
PROBE_TIMEOUT_SECONDS=10
```

Render supplies `PORT` and `RENDER_EXTERNAL_URL`. The Docker build sets `VITE_API_URL=/`. Leave Elasticsearch and local database variables unset. Elasticsearch full-text ranking and embedding-based semantic search are unavailable in this profile. Search, menus and recommendations use PostgreSQL. Free services can sleep and exhaust their monthly allowances. Voice input and playback depend on browser support.

1. In the [Render dashboard](https://dashboard.render.com/), choose **New → Blueprint** and connect `tanshuu8/twiggy-genie` on `main`. Select the repository-root `render.yaml`.
2. Review the preview. It should contain one Docker web service on **Free** and no databases or disks. The build uses `Dockerfile.render` and the health check is `/api/health`. Automatic deployments are off.
3. Supply the three secret values in Render's setup screen. Use the direct Neon URI for `NEON_DATABASE_URL`, the TLS Upstash URI for `REDIS_URL`, and the existing Free Tier key for `GROQ_API_KEY`. Paste only the URI beginning with `rediss://` for Redis, without variable names or surrounding quotes. Keep secrets out of Git, chat and frontend variables. Render prompts for them during initial Blueprint creation. For an existing service, update them in **Environment**. [Blueprint reference](https://render.com/docs/blueprint-spec)
4. Start the deployment and copy the public HTTPS origin from the service page. The factory reads `RENDER_EXTERNAL_URL` and `PORT` from Render, limits browser origins to that domain and uses loopback for internal MCP requests. The frontend uses relative API URLs. [Render variables](https://render.com/docs/environment-variables)

## 5. Verify the deployment

Run the local verification script once against your own service, replacing the example hostname. It creates synthetic identities, checks secure session cookies and CSRF, streams a discovery turn and reads the actual tool trace. With `--live` it requires a real Groq response. The MCP test submits one explicitly confirmed simulated order, verifies replay rejection, tracks it and cancels it. Choose a time when the Hyderabad catalogue is open. With `--restart-check`, restart the same service when prompted to verify the session and conversation persist. The command keeps credentials in memory.

```powershell
uv run --directory backend --no-sync python -m scripts.verify_hosting https://YOUR-SERVICE.onrender.com --live --restart-check
```

For a cold-start measurement, let the service idle naturally for at least 15 minutes. Time the first health request and compare it with a warm request. A loading page or a timeout is a separate observation. Check `/api/ready` for PostgreSQL and Redis availability and search mode `postgres`. Use the public `/mcp` URL with a per-user bearer token. Render health probes use `/api/health` to avoid waking the database.

## Local rehearsal

The Docker image was tested locally with a 512 MiB limit and 0.1 CPU. Precompilation reduced measured time from container start to application startup from 333 seconds to 165 seconds. The first run peaked at about 216 MiB. The test used isolated PostgreSQL and Redis, a local HTTP origin and synthetic users. Secure cookie flags, chat SSE, eight authenticated MCP tools, simulated checkout, tracking, cancellation and replay rejection passed. A second process recovered a pending approval and completed the order after a fresh confirmation. The order stream reached delivery. Public HTTPS and the three hosting dashboards require separate verification.

The precompiled image also passed one live Groq search with 406 input and 131 output tokens, followed by a simulated checkout and cancellation. Its measured peak was 212 MiB. The local test database held the full catalogue, pgvector and persisted checkpoints. After the TLS changes, all 24 targeted regression tests passed using a separate disposable database. The local timings reflect CPU throttling on the development machine. Render cold-start times must be measured on the deployed service.
