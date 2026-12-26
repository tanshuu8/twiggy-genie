# Roadmap

| Phase | Scope | Status |
| --- | --- | --- |
| 1 | Foundation and dataset engineering | Foundation and v1 release audit complete. Compose PostgreSQL, pgvector, Redis, Elasticsearch, and FastAPI readiness verified. Database and search proposals prepared for review. |
| 2 | Authentication and profiles | Browser sessions, profiles, addresses, MCP credentials, and isolated evaluation identities implemented. |
| 3 | Commerce catalogue | Official ingestion, restaurant discovery, menus, profile eligibility, opening hours, and distance-based ETA implemented. |
| 4 | Cart, checkout and order lifecycle | Versioned carts, transactional confirmation and checkout, private history, cancellation, and persistent simulator implemented. |
| 5 | Guardrails | Shared deterministic policy, scoped spending limits, staged high-value approval, catalogue content containment, and adversarial regression tests implemented. |
| 6 | MCP server | Official FastMCP Streamable HTTP server, authenticated typed tools, and actual client integration tests implemented. |
| 7 | Hybrid search and recommendations | Elasticsearch, optional local embeddings, pgvector retrieval, deterministic rank fusion and personalized recommendations implemented. |
| 8 | LangGraph agent | Backend graph, MCP delegation, persisted checkout approvals, and streaming API implemented. Live Gemini verification awaits confirmation of the configured key's Free Tier project. |
| 9 | React application | Customer authentication, onboarding, streamed Genie chat, explore, cart, checkout, order tracking and account settings implemented and verified locally. |
| 9.1 | Product audit | Browser coverage expanded to cover account settings and cart switching. Chat follow-ups, stream recovery and catalogue illustrations refined. See [Phase 9.1 audit](docs/PHASE_9_1_AUDIT.md). |
| 10 | English voice and live order tracking | Browser speech input and playback, shared text and voice checkout, authenticated event streaming and a polling fallback. Text-based Hinglish remains available. |
| 11 | Evaluations and adversarial testing | Local runner and regression checks implemented. All 40 official cases executed, 31 passed strict local scoring. See [results and remaining gaps](docs/EVALUATIONS.md). |
| 12 | Deployment and walkthrough preparation | Single-origin Render build and local rehearsal complete. Public verification depends on [free account configuration](docs/DEPLOYMENT.md). |
