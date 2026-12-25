# Model configuration

Groq is the default provider. The primary model is `openai/gpt-oss-120b`. `openai/gpt-oss-20b` is an opt-in benchmark model. Supply an authorized Groq key in the ignored root `.env`.

```dotenv
LLM_PROVIDER=groq
LLM_MODEL=openai/gpt-oss-120b
LLM_TEMPERATURE=0.2
```

Set `GROQ_API_KEY` separately in that file. Set `LLM_PROVIDER=disabled` for deterministic local operation. A missing key also leaves deterministic commerce available. Groq receives scoped intent and discovery requests. LangGraph validates tool arguments against the authenticated MCP registry and executes commerce itself. Checkout authorization remains server-controlled. GPT-OSS uses low reasoning effort and excludes reasoning text from provider responses. [Groq reasoning documentation](https://console.groq.com/docs/reasoning)

The SDK disables automatic retries. The graph bounds model and tool requests, retries transient read failures within those bounds, and uses deterministic fallback when the model is unavailable. HTTP 429 puts the adapter on a cooldown using `Retry-After`. Cart and checkout operations retain one-attempt dispatch. The transcript does not expose provider reasoning.

Inspect `message_end.data.usage` for the model, attempts, replies with usage, native function names, MCP calls, token counts and elapsed time. A deterministic fallback is distinguishable from a native function reply. Cost stays null unless explicit rates are configured. The optional rate settings are `LLM_INPUT_USD_PER_MILLION`, `LLM_OUTPUT_USD_PER_MILLION`, and `LLM_CACHED_INPUT_USD_PER_MILLION`.

## Bounded Free Tier verification

Confirm the project and its remaining quota in the [Groq limits dashboard](https://console.groq.com/settings/limits). The preflight checks model visibility and performs one short completion and one native function call. It shows provider usage and quota headers, with zero HTTP retries. Request and token headers expose RPD and TPM. The dashboard supplies project-specific RPM and TPD. [Groq rate-limit definitions](https://console.groq.com/docs/rate-limits)

```powershell
uv run --directory backend --no-sync python -m scripts.verify_agent --allow-live-model --preflight
```

Run the representative test against a dedicated seeded local backend with `AGENT_MAX_MODEL_CALLS=1` and `AGENT_MAX_RETRIES=0`. Use two compatible Hyderabad test restaurants at the synthetic delivery coordinates and include at least one milder eligible dish. Use the simulated placement flag only against a disposable database.

```powershell
uv run --directory backend --no-sync python -m scripts.verify_agent --allow-live-model --representative --url http://127.0.0.1:8002
```

The authenticated model list included both GPT-OSS models. GPT-OSS 120B completed the text probe in 422 ms with 77 input and 19 output tokens, then returned the native `catalogue_probe` call in 179 ms with 122 input and 36 output tokens. The key's responses reported limits of 100 RPD and 8,000 TPM. Groq's published Free plan values for this model are 10 RPM and 200,000 TPD. Those two project-specific limits were not returned by the API. The alternate model was listed and left available for later benchmarking.

The representative LangGraph run made three successful GPT-OSS 120B requests. Each returned the native `search_restaurants` function. Groq reported 1,333 input tokens and 142 output tokens across the three calls. The discovery turns took 2,015–2,734 ms end to end. The run exercised 17 authenticated MCP calls and placed exactly one isolated simulated order after the revised quote was explicitly approved. Quantity changes, replacement and approval ran through deterministic graph nodes.

Chrome also sent a reviewed, synthetic voice transcript through the existing chat composer. The stored voice turn recorded one actual `search_restaurants` function response with 410 input and 47 output tokens in 1,956 ms end to end. The page rendered the real catalogue cards and MCP trace.
## Historical Gemini smoke test

On December 25, 2026, one synthetic vegetarian discovery turn attempted two live Gemini 3.8 Flash requests under the user-confirmed Free Tier, with zero retries. Both returned HTTP 504. Gemini returned no native function calls or token usage. The deterministic fallback called the authenticated MCP search successfully and found zero results. The stream reported two model requests, one MCP call, 43,646 ms total duration, and null token counts and estimated cost. The synthetic conversation was deleted.
