# Model configuration

Genie uses LangGraph 1.3.5, LangChain Google Gen AI 4.6.1 and the official Google Gemini API when enabled. The configurable default is `gemini-3.8-flash`, listed as stable with function calling and structured output. [Gemini 3.8 Flash model documentation](https://aistudio.google.com/docs/models/gemini-3.8-flash)

| Setting | Default |
| --- | --- |
| `LLM_PROVIDER` | `disabled`. Select `gemini` to enable the provider. |
| `GEMINI_API_KEY` | Empty. Set an authorized key in the ignored root `.env`. |
| `LLM_MODEL` | `gemini-3.8-flash` |
| `LLM_TEMPERATURE` | `0.2` |
| `AGENT_MAX_MODEL_CALLS`, `AGENT_MAX_TOOL_CALLS` | `5`, `10` per turn |
| `AGENT_MAX_RETRIES` | `1` retry for safe calls |
| `AGENT_TIMEOUT_SECONDS`, `AGENT_TOOL_TIMEOUT_SECONDS` | `45`, `8` seconds |
| `MCP_SERVER_URL` | `http://127.0.0.1:8000/mcp`. Use loopback HTTP or HTTPS. |

The disabled provider supports deterministic commands and constrained discovery. Start PostgreSQL, install the backend lockfile and apply the migration to the intended local database before starting the server. On Windows the native Uvicorn command uses the selector loop required by psycopg. If using Phase 7 local embeddings, add `--extra semantic` to `uv sync`.

```powershell
docker compose up -d postgres redis elasticsearch
uv sync --project backend --locked --python 3.12
uv run --directory backend --no-sync alembic upgrade head
uv run --directory backend --no-sync uvicorn app.main:create_app --factory --loop app.core.event_loop:selector_loop --host 127.0.0.1 --port 8000 --no-access-log --no-proxy-headers
```

Load the catalogue using the existing README ingestion instructions. To verify with a live model after authorization, configure Gemini, restart the local server, and run the opt-in script in the backend directory. It creates an isolated evaluation identity and exercises discovery, ordinal selection and an interrupted checkout. The optional `--place-simulated-order` flag sends a separate approval.

```powershell
uv run --directory backend --no-sync python scripts/verify_agent.py --allow-live-model --city Pune
```

Provider-reported usage is attached to `message_end` with model requests, retries, tool calls and elapsed time. The estimate applies published input, output and cached-input rates to the reported token counts, divided by one million. Configure `LLM_INPUT_USD_PER_MILLION`, `LLM_OUTPUT_USD_PER_MILLION`, and `LLM_CACHED_INPUT_USD_PER_MILLION` for the selected model and billing tier. Unknown usage and estimates are represented as `null`. Reasoning tokens are reported when the provider reports them. Raw provider responses and prompts are excluded from tracing. [Gemini API pricing](https://ai.google.dev/gemini-api/docs/pricing)
