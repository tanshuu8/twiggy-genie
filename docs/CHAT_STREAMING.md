# Chat API and streaming

| Method and route | Result |
| --- | --- |
| `POST /api/chat/conversations` | `201` with a server-generated ID. Accepts an optional `title`. |
| `GET /api/chat/conversations` | Recent conversations owned by the caller. |
| `GET /api/chat/conversations/{id}` | Conversation metadata and recent turns with their recorded events. |
| `DELETE /api/chat/conversations/{id}` | `204` after removing the thread. An active turn can return `409`. |
| `POST /api/chat/stream` | A `text/event-stream` response for the authenticated turn. |

Use the existing browser cookie and `X-CSRF-Token` for writes, with `credentials: "include"` when using `fetch`. An evaluation bearer is also supported. Conversation IDs are opaque. A conversation owned by a different user returns `404`.

```json
{
  "conversation_id": "37df8129-cca0-428a-84c1-ced846ea94bc",
  "client_message_id": "5c36f006-22ac-47d6-92d9-1dd597e5191e",
  "message": "Find spicy vegetarian food under 300",
  "input_mode": "text"
}
```

Use a UUID per new turn and reuse it with the identical payload to reconnect. Supply `address_id` only when selecting an address already owned by the user. Input mode also accepts `voice` for a supplied transcript. Audio processing is outside this API.

```text
id: 2
event: tool_start
data: {"event":"tool_start","data":{"name":"search_restaurants","summary":"Searching restaurants"}}

```

| Event | Main payload |
| --- | --- |
| `message_start` | Conversation and client message IDs |
| `tool_start` | Actual MCP tool name and a short summary |
| `tool_result` | Status, duration in milliseconds, result count when available, and structured error code when applicable |
| `text_delta` | A text fragment to append |
| `recommendations` | Ordered restaurant or dish cards, recommendations, or usual-order information |
| `cart_updated` | A cart snapshot from MCP |
| `cart_switch_required` | Dish and quantity, current cart ID and version, restaurant name and item count, and request restrictions for the switch review |
| `order_preview` | The quote to display with the exact cart and total |
| `confirmation_required` | Approval stage and question. Reply through a new `/stream` turn. |
| `clarification_required` | A focused question to answer in the same conversation |
| `order_placed`, `order_status` | Grounded order data |
| `error` | A structured code and optional recovery guidance |
| `message_end` | Turn status and optional model and tool usage |

A disconnected browser can replay the turn from event ID 1 using the same request. Deduplicate by event ID on the client. An active competing turn or a reused ID with different input returns HTTP `409` before streaming. If a worker stops during a mutation, the original turn becomes interrupted and remains replayable. Check the cart or order status before making another write. A paused checkout can resume after a worker restart. Blank lines terminate frames and `: keep-alive` comments can be ignored.

The browser restores the stored turn once it reaches a terminal status, including after a stopped stream. A restaurant switch proposal leaves the cart untouched. The signed-in browser sends a separate CSRF-protected request to `POST /api/cart/switch-restaurant` only when the customer selects **Switch and add**. The commerce service checks the original cart version and evaluates the replacement before committing it. A chat reply of “Yes” cannot execute a restaurant switch.

When Gemini is enabled, greeting text streams progressively. Commerce text and cards are rendered from validated MCP results, including prices and approval stages.
