# Conversational agent

Genie uses one LangGraph `StateGraph`. The model classifies free-form requests and can suggest a short search query through the discovered `search_restaurants` function schema. Deterministic nodes resolve references, constrain arguments, and execute the existing authenticated MCP tools. MCP applies the same catalogue, cart, profile, eligibility and checkout rules as REST.

```mermaid
flowchart LR
    Client[Authenticated chat request] --> U[Understand]
    U --> E[Execute via MCP]
    E -->|Read, edit or clarify| R[Respond and persist SSE events]
    E -->|Checkout| P[Read cart and preview via MCP]
    P -->|Preview ready| A[Interrupt for a new reply]
    P -->|Cart or preview error| R
    A --> V[Validate reply and saved receipt]
    V -->|High-value warning| A
    V -->|Edit or topic change| U
    V -->|Approve, decline or recover| R
```

## State and routing

The checkpoint holds owner and thread identifiers, bounded messages, typed intent and filters, displayed restaurants and dishes in their original order, selected references, cart version, clarification, pending checkout, and execution metrics. The model sees a short history and sanitized evidence. Database sessions, delegation credentials and receipt identifiers stay in trusted server state. Conversation list, detail, turn and deletion operations verify ownership. Deletion removes the LangGraph thread and public transcript. Alembic installs the checkpoint tables alongside the application tables before requests can use them.

Discovery combines request constraints with the authenticated profile through MCP. Follow-ups can reuse current filters, and a fresh discovery request starts a new set. Select by displayed name or ordinal. If a cart reference has more than one interpretation, Genie asks which item. Clarifications keep the original request available to the next turn. Unknown ingredient exclusions require clarification. Completed-order history and recommendations come from Phase 7 tools. Reordering revalidates each item against current commerce rules and requires a new preview. If a multi-item reorder fails after a prior item was added, that item remains in the cart and its update is visible in the stream.

## Tool execution and recovery

The official MCP client initializes a Streamable HTTP session, discovers tools, and enforces its tool allowlist and JSON schemas. Each turn mints a short-lived delegation token for the authenticated identity. The database keeps its digest, and the execution context keeps the raw value only for the MCP connection. The token is accepted only through MCP and is removed when the turn ends. Application authorization and profile checks are still performed by MCP.

Execution has configurable request, tool, retry and elapsed-time limits. Repeat calls with identical arguments are blocked within a turn. Safe transport failures can be retried with backoff. The turn is serialized with a PostgreSQL advisory lock. Each mutation reserves a durable journal entry before dispatch. A write with an uncertain result is surfaced as such and the cart or order state can be checked before another attempt.

## Checkout and untrusted data

Checkout loads the current cart and requests a preview through MCP. The graph pauses using `interrupt()`. The server keeps the private receipt in a separate approval record. A later explicit reply is required to resume. For orders over ₹2,000, the user sees a separate warning and sends a further reply. Declining, changing the request, or an expired or stale receipt closes the previous approval. MCP revalidates the cart, prices, profile restrictions, address and spending limits at checkout.

Catalogue and tool data are treated as untrusted. Existing catalogue projections remove injected instructions. Native planning cannot authorize placement, remove restrictions, change identity, or set prices. Displayed commerce details come from structured tool results, and trace events contain a safe summary instead of tool arguments. Authorization decisions read the newest authenticated human message directly.

Scripted model tests cover the graph with real PostgreSQL and MCP. Live Gemini conversational accuracy, latency and cost require a separate authorized run. See [model configuration](LLM_CONFIGURATION.md) and [streaming contract](CHAT_STREAMING.md).
