# AI usage

## Phase 1B

Codex inspected the Windows workspace and toolchain, then wrote the FastAPI foundation, React development screen, Compose configuration, tests, GitHub Actions workflow, and project documentation. It used PowerShell, Git, uv, npm, Ruff, pytest, the Docker CLI, and a headless Chrome session. It consulted official Vite, Docker Compose, pgvector, Elastic, and uv documentation for compatibility and setup behavior.

The workspace started empty. Codex initialized a local Git repository on `main`. It selected host port 55432 for the Compose PostgreSQL service because a native PostgreSQL process already used port 5432. The search service uses an optional Docker profile. The root `.env` example leaves credentials empty and the Python and JavaScript dependency sets are locked. The initial ESLint release was deprecated, so Codex verified plugin peer requirements before updating to ESLint 10 and rerunning the checks.

## Verified locally

- Backend Ruff linting and formatting and all 12 pytest tests passed. Tests cover liveness, configuration precedence, safe errors and request IDs, independently reported dependency failures, probe timeout, and degraded operation.
- Frontend ESLint, strict TypeScript, and production build passed. A headless Chrome check at 390 pixels confirmed the landing screen fetched the real liveness endpoint, displayed backend connectivity, and fit the viewport without horizontal overflow.
- Live requests returned HTTP 200 for `/api/health` and `/docs`, and HTTP 503 for `/api/ready` with unconfigured infrastructure. A separate disposable native PostgreSQL 17.11 cluster verified HTTP 200 degraded readiness with PostgreSQL available. The temporary cluster was shut down and removed. The existing database remained untouched.
- The Python lockfile passed its consistency check. Alembic loaded the empty migration history and generated offline SQL.
- Compose validated its default and search-profile configurations. Docker Hub confirmed Linux amd64 tags for the pinned pgvector, Redis, Python, and Node images.

## Phase 1 dataset and infrastructure pass

Codex inspected and copied the official ZIP from Windows Downloads, verified it against the original, read the organizer README, and built a standard-library inspector and tests. The release contains the expected 120 restaurants, 3,000 dishes, and 40 intent cases. Codex reviewed each intent, separated official labels from inferred behavior, documented catalogue and label discrepancies, and proposed database, search, and deterministic security controls without implementing catalogue migrations or authentication. It used PowerShell, Python, Ruff, pytest, npm, Git, Docker Compose, the organizer README, and official OWASP, Elasticsearch, and pgvector references.

- The dataset extraction and report remain in ignored local paths. The organizer README provides competition-use guidance and leaves public redistribution permission unconfirmed.
- Docker Desktop's Linux engine was started. The combined registry pull ended early, so the services were pulled separately. PostgreSQL 16.14 accepted a connection on the existing Compose host port 55432, pgvector 0.8.2 was enabled and answered a vector distance query, Redis PING returned PONG, and Elasticsearch 8.19.26 reported a green one-node cluster. The original PostgreSQL instance at port 5432 remained in place.
- The existing backend image built and started in Compose. Live `GET /api/health` returned 200. `GET /api/ready` returned 200 degraded before Elasticsearch started and 200 ready after all three probes were available. PostgreSQL, Redis, Elasticsearch, and FastAPI were left running on loopback. Frontend checks ran locally with no frontend server started.
- All 21 backend tests, Ruff's lint and formatting checks, frontend ESLint, TypeScript, and the Vite production build passed. Compose validated its default and search-profile configurations. A targeted local scan of 104 Git candidates found only reviewed test credentials. Local environment values, raw dataset files, dependencies, and generated outputs were absent from the candidates.
- No paid model API requests or end-to-end intent evaluations were made. The 40-case document is an analysis of official labels, UI and tool decisions, and possible failure modes. Hosted GitHub Actions subsequently passed for the first Phase 1 commit.

## Phase 2 identity

Codex added PostgreSQL identity tables and an Alembic revision, authentication and request identity services, browser pages, CI's isolated PostgreSQL service, and [authentication](docs/AUTHENTICATION.md) and [API](docs/API.md) documentation. It used Python, uv, SQLAlchemy, Alembic, Ruff, pytest, Docker, npm, and headless Chrome. The design used the official release's allergen vocabulary and aggregate city coordinates, plus Argon2-cffi, OWASP, and PostgreSQL documentation for implementation decisions.

- Migration `20261221_identity` completed upgrade, consistency check, downgrade to base, and re-upgrade in a disposable PostgreSQL instance on port 55433. The existing development database was not migrated or reset.
- All 60 backend tests passed locally, including real PostgreSQL concurrency and isolation tests. Ruff, frontend ESLint, TypeScript, the production build, and both Compose profiles passed. CI's isolated database configuration was checked locally.
- With the Phase 2 backend on port 8001, liveness and readiness returned HTTP 200. The Chrome smoke test caught a signup redirect race, which was corrected. The verified run saved a profile and address, restored a session after refresh at a mobile viewport, displayed a one-time bearer token and revoked it, signed out, and confirmed a second account received 404 on the first user's resources. Identical evaluation requests produced distinct persisted bearer identities.
- No paid APIs were called. Real MCP transport, catalogue models, automatic cleanup, and hosted Phase 2 CI execution remain outside this local implementation pass.

## Phase 3 catalogue

Codex used the audited v1 archive and its README to implement the catalogue schema, transactional seed command, shared deterministic search and eligibility services, and five REST endpoints. It used Python, uv, Alembic, PostgreSQL, pytest, Ruff, Docker, and the live local HTTP API. The importer retains source IDs and structured metadata. Raw descriptions stay in the ignored release.

- Revision `20261221_catalog` passed upgrade and Alembic consistency checks on isolated PostgreSQL before it was applied to the persistent development database. Identity table counts matched immediately before and after the migration and imports.
- On both databases, the first import inserted 120 restaurants and 3,000 dishes. The second reported all rows unchanged. The persistent catalogue has 20 restaurants and 500 dishes in each city.
- All 77 backend tests passed, including 17 focused catalogue cases. Ruff lint and formatting passed. Live requests covered the requested seven examples, including a 22-minute Hyderabad estimate with a local evaluation identity and zero Pune results for Paneer Biryani.
- The backend was rebuilt on port 8000. The existing frontend build and source were left in place. Search indexing, embeddings, MCP transport, and checkout remain later phases.

## Phase 4 cart and checkout

Codex implemented the cart, checkout, order history, cancellation, and persistent status worker using the existing catalogue, identity, and PostgreSQL services. It used PowerShell, SQLAlchemy, Alembic, PostgreSQL, pytest, Ruff, Docker Compose, and live HTTP requests. The authorization design followed the OWASP transaction authorization guidance and PostgreSQL row-locking documentation.

- Revision `20261221_commerce` passed an isolated upgrade, downgrade to the catalogue revision, re-upgrade, and Alembic consistency checks. The forward migration then ran on development port 55432 with preexisting account, profile, address, session, token, allergen, restaurant, and dish counts unchanged.
- All 104 backend tests passed, including 27 new tests. Coverage exercised rollback, concurrent checkout with the same confirmation, snapshot immutability, the exact ₹2,000 boundary, the separate high-value receipt, cancellation boundaries, and restart recovery from the persisted schedule.
- A fresh local evaluation identity added two Mysore Masala Dosas (`D0827`) from Chaat Darbar 34. Its quote total was 36,800 paise with a 30-minute ETA. The API rejected an invalid confirmation, placed one order, rejected replay, and recorded `PLACED` followed by `ACCEPTED` through the running worker. A separate order recorded `PLACED` then `CANCELLED`.
- Ruff and both Compose configurations passed. Only the backend was rebuilt. The demonstration orders are local simulated records, and no payment or external dispatch was attempted.

## Phase 5 commerce guardrails

Codex verified the Phase 4 cart, checkout, confirmation, order history, cancellation, and simulator services before sharing their policy predicates with discovery. It added persistent request constraints, scoped browser budget approvals, an explicit initial confirmation and warning for high-value orders, allowlisted catalogue projections, and structured policy events. It used local PostgreSQL, Alembic, Ruff, and pytest.

- The focused PostgreSQL suite passed all 67 cases, including the eight flagged official catalogue records. The raw archive stayed local. The availability cases rejected closed-hour orders, and the address and confirmation cases preserved server-controlled checkout terms.
- The full backend suite passed all 171 tests. Ruff lint and formatting checks passed.
- Tests exercised inclusive and strict paise limits, failed edits leaving cart state unchanged, stale quotes after reverted price or opening-state changes, owner-lock races, and warning or approval replay prevention.
- Migration `20261221_guardrails` passed an isolated upgrade, downgrade, re-upgrade, and two Alembic consistency checks. A Phase 4 fixture record remained present through the round trip. The development database was outside this migration run.

## Phase 6 MCP server

Codex implemented authenticated Streamable HTTP on the official maintained Python SDK 1.30.0 with FastMCP, typed input and output schemas for 16 tools, shared commerce services, and correlated execution logs. It consulted the official SDK and Inspector documentation. It used uv, Docker Compose, Alembic, pytest, the official Python MCP client, and the official Inspector CLI.

- The Phase 5 migration ran on development PostgreSQL port 55432. Existing user, restaurant, dish, cart and order counts matched before and after. Backend readiness passed after rebuilding the backend.
- Fifteen focused actual HTTP MCP tests passed, covering authentication, schemas, isolation, staged confirmation, budget and food policies, cancellation, and the eight official injected descriptions.
- The official Python client negotiated protocol 2025-11-25, selected dish D0827 from R034 at ₹184 with a 30-minute ETA, placed one simulated order, rejected invalid confirmation and replay, tracked it and cancelled it.
- Inspector CLI 2.20.0 executed tools/list and view_cart successfully with bearer authentication. All 16 tools advertised both schemas. Its temporary credential configuration was removed.
- The complete backend suite passed all 186 tests. Ruff lint, formatting, Alembic consistency, Compose configuration and the uv lockfile checks passed.

## Phase 7 hybrid search and recommendations

Codex implemented lexical retrieval, local CPU embeddings and pgvector retrieval, Reciprocal Rank Fusion, bounded Redis caching, and personalized recommendations using the existing guardrails. It reused the local PostgreSQL, Elasticsearch and Redis services. It consulted the official Elasticsearch client, pgvector, uv and E5 documentation. No paid API calls were used.

- Elasticsearch indexed 120 restaurants and 3,000 dishes. A repeat run verified counts and skipped the unchanged indexes. The additive vector migration passed isolated upgrade, downgrade and re-upgrade and was applied to the development database.
- Live REST and official MCP client checks returned matched dishes and recommendations for an isolated Hyderabad evaluation identity. All 19 tools exposed input and output schemas. The complete backend suite passed 209 tests, including isolated dependency-failure, repeat indexing, private history and collaborative-support checks.
- The independently reviewed 14-case fixture measured PostgreSQL, Elasticsearch, genuine E5 semantic search and hybrid search with zero constraint violations. Hybrid matched semantic Precision@5 of 0.9455 and returned empty results in all three no-result cases. Benchmark methodology and results are recorded in `docs/SEARCH_BENCHMARKS.md`.
- Genuine multilingual E5-small embeddings were generated on CPU for all 3,000 dishes. The model weights matched the upstream SHA-256. Persisted vectors were verified for dimensions, unit norm and source hashes. An incremental repeat regenerated zero rows.
## Phase 8 conversational agent

Codex assisted with graph design, native model adapter integration, MCP delegation, persistent chat state, checkout policy, and automated tests. The test model injects scripted native calls to exercise the graph and policies with the actual MCP server and PostgreSQL. Live Gemini conversation quality and provider usage remain unverified. No paid provider requests were sent during this phase.

The Phase 8 verification passed 28 targeted tests, including reconnect and replay, restart recovery, two-stage checkout, profile filtering, completed-order reordering and the eight official injected restaurant fixtures. Alembic passed upgrade, downgrade and metadata consistency checks in a disposable PostgreSQL schema. The Gemini client and native declaration were checked offline.

The full backend run recorded 233 passes and one evaluation rate-limit failure at a minute boundary. Codex fixed the window rollover and added a regression for delayed requests. The subsequent identity module run passed all 34 tests. Ruff, Compose validation and the dependency lock check passed.

## Phase 9 customer frontend

Codex implemented the React customer application, authentication and onboarding screens, the reconnectable SSE client, the real MCP trace display, and the shopping and checkout interfaces. The built-in image tool produced the editorial food artwork. The WebP conversion and visual checks ran locally. The [frontend guide](docs/FRONTEND.md) records the image prompts and the qualification used on catalogue photos.

The browser walkthrough used Chrome against the real FastAPI and MCP server in an isolated PostgreSQL database with the official catalogue. It verified cookie and CSRF authentication, profile setup, a protected deep link after logout, conversation recovery, replay of the same message UUID, cart synchronization, a confirmed chat purchase, the separate high-value REST approval and order tracking. It checked login and workspace overflow at 360, 390, 430, 768, 1024, 1366, 1440 and 1920 CSS pixels. Screenshots are kept under `.runtime/phase9-screenshots`. The development database received the verified additive Phase 8 migration so the local review frontend can use chat. Gemini stayed disabled during local testing.

The cart follow-up added a version-checked restaurant switch, a delivery-location recovery link and dish-specific images for the reported dishes. Chrome verified keep, switch, stale-cart rejection, address location recovery and plain-language budget search with synthetic carts and addresses in an isolated database.

## Phase 9.1 product audit

Codex reviewed the running customer workflows in Chrome, extended the browser script, and fixed conversational follow-ups, checkout editing, cart switching, stream recovery and dish-image matches. The browser and backend tests used isolated catalogue and account data. The Gemini SDK's native function binding was checked offline with a synthetic test key. Live requests remain pending confirmation of the project's Free Tier billing status. The [Phase 9.1 audit](docs/PHASE_9_1_AUDIT.md) records the verification and competition gaps.

## Phase 10 English voice and live tracking


Codex implemented browser voice capture and playback, shared mode-tagged chat requests, and authenticated SSE from persisted simulator events. It consulted Web Speech API and Gemini documentation. Browser tests use explicitly scripted speech results and synthetic shopping data. Tracking tests exercise the actual API and simulator with isolated PostgreSQL. No live Gemini generation was requested. See [voice and tracking](docs/VOICE_AND_TRACKING.md).

## Groq provider migration

Codex migrated the model adapter to ChatGroq and the official Groq SDK. After the project owner confirmed Free Tier access, the live probes checked model access, text completion and native function calls. Isolated LangGraph verification exercised live discovery, MCP commerce and an explicitly approved simulated order. [Configuration and measured results](docs/LLM_CONFIGURATION.md)

## Phase 11 evaluations

Codex implemented the local evaluation runner, deterministic checks and adversarial tests. It inspected the authorized archive and ran isolated conversations against the real chat and MCP services. The final Groq-enabled run recorded 33 native search calls with GPT-OSS 120B and seven deterministic cases. The suite used no model judge. A separate Free Tier quota probe reported 73 input and 19 output tokens. The [evaluation guide](docs/EVALUATIONS.md) documents the scoring assumptions, results, pricing source and unresolved cases.

## Phase 11.1 focused optimization

Codex reviewed the original wording and catalogue, implemented bounded menu selection and verified approval and cart safeguards. The nine affected deterministic cases produced five previews. The five completed Groq Free Tier cases all passed. One interrupted stream required a fresh evaluation identity. Six turns were reserved. The completed cases reported 2,061 input and 277 output tokens, including 121 reasoning tokens. The equivalent paid estimate of $0.00087680 covers those five cases. Usage for the interrupted turn was unavailable. [Evaluation details](docs/EVALUATIONS.md#phase-111-focused-optimization)

## Phase 12 hosting preparation

Codex prepared the single-origin Render Docker build, Neon migration helper and hosted verification script. The local rehearsal used isolated PostgreSQL and Redis, synthetic accounts and simulated orders. Two Groq Free Tier requests checked quota headers and live native search. The quota probe used 73 input and 19 output tokens. Discovery used 406 input and 131 output tokens. [Deployment and verification](docs/DEPLOYMENT.md)

Codex subsequently verified TLS with the private production configuration, applied migrations to the new Singapore Neon database and seeded the authorized archive. The read-only service checks confirmed PostgreSQL fallback and Upstash connectivity. The Linux image passed after a temporary DNS failure. This follow-up used no further model requests.
