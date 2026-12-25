# Phase 9.1 product audit

The audit used Chrome against the real React, FastAPI, LangGraph and authenticated MCP services, with a disposable PostgreSQL database. The database held the official 120 restaurants and 3,000 dishes plus two synthetic, all-day Hyderabad restaurants, so cart checks did not depend on catalogue opening hours. The persistent development database served the local review app on port 55432.

## Findings and changes

| Finding | Change and evidence |
| --- | --- |
| A cross-restaurant add from chat ended in an error, and the cart's exit animation could briefly show items from both restaurants. | Both menus and chat offer the same explicit switch review. A proposal leaves the current items in place. The shared cart service checks the cart version and commits the replacement atomically. The cart redraws the list immediately when the restaurant changes. Commerce tests cover failed switches, stale versions, same-restaurant attempts and stale checkout quotes. |
| Several conversational follow-ups lost context or produced the wrong action. | Discovery recognizes combinations of diet, spice, delivery time and strict budget. Cheaper results preserve the prior filters and use the previous item price as a strict ceiling. A milder replacement checks the source's menu spice rating and keeps its quantity. Removing one decrements that line. Cart totals are read from MCP. |
| Editing the quantity during approval could lose the clarification. | The graph discards the old approval, keeps the pending question and creates a new quote after the quantity changes. The integration test verifies that orders remain empty until a fresh approval. |
| A disconnected chat could keep a local draft of a finished turn, and a menu response could finish without visible dish cards. | Chat prefers persisted terminal turns, polls while a disconnected turn is still running and replays with the same UUID and payload. An empty recommendation list now falls back to the menu's dish cards. Clarifications and approval questions appear once in the transcript. |
| Some images applied a generic dish photo to unrelated variants. | Exact subject and diet matching select the asset. Other dishes use the cloche placeholder. Cuisine artwork appears only on restaurant surfaces. A single result has a capped card width. |
| An address revalidation could close the next editor, and the city selector lacked a stable accessible name. | Address saves close their own editor before refreshing related data, and the city selector has an explicit accessible name. The browser suite covers address creation, editing and deletion, profile save, and creating, dismissing and revoking an MCP token. The one-time credential is excluded from screenshots and logs. |

## Competition requirements

| ID | Requirement | Classification and evidence |
| --- | --- | --- |
| M1 | Authentication and profiles | **Implemented and verified locally.** Signup, onboarding, cookie and CSRF enforcement, authenticated redirects, private profiles and address lifecycle. |
| M2 | Commerce API and order lifecycle | **Implemented and verified locally.** Catalogue, cart replacement and rollback, preview and confirmation, high-value approval, tracking and cancellation. |
| M3 | Remote Streamable HTTP MCP server | **Requires deployment verification.** Authenticated Streamable HTTP negotiates and invokes real tools over loopback. The public endpoint remains a Phase 12 deployment check. |
| M4 | LangGraph conversational agent | **Partially implemented.** The graph, checkpoints, deterministic language handling and authenticated MCP were verified locally. The real Gemini SDK compiled a required native function declaration offline, and a scripted model exercised the native-call graph paths. End-to-end behavior with a live Gemini response remains unverified. |
| M5 | Deterministic guardrails | **Implemented and verified locally.** Shared commerce tests cover diet, allergens, scoped budgets, ownership, approvals, stale state and replay. Official adversarial catalogue fixtures exercise the same MCP tool path. |
| M6 | Official evaluation framework | **Missing.** The official intent records, evaluation identities and MCP tools are available. The benchmark runner and results are Phase 11 work. |
| G1 | Streaming and readable tool traces | **Implemented and verified locally.** Chrome displayed real MCP traces, restored the conversation after reload and reused the same message UUID on reconnect. |
| G2 | Preference memory | **Implemented and verified locally.** Discovery reads the stored profile, and usual orders use the caller's completed order history. |
| G3 | Live order tracking | **Partially implemented.** The browser polls persisted status transitions from the simulator. Expanded live tracking remains Phase 10 work. |

## Gemini

The local key is present. The local provider and test environments use `LLM_PROVIDER=disabled`. The configured `gemini-3.8-flash` is a stable model with native function calling and an API Free Tier for standard text input and output. The project that owns the saved key has an unconfirmed billing tier. No live Gemini request was sent. See [local configuration](LLM_CONFIGURATION.md) for the exact settings and [Google's pricing](https://aistudio.google.com/docs/pricing#gemini-3.8-flash).

The backend conversation regression uses real chat, MCP and commerce with Gemini disabled. The cases include “I need food under 300,” a spicy vegetarian search within 30 minutes, “Show me something cheaper,” “Add the second one,” quantity changes, a milder replacement, removing one, checking the total, checkout, editing during checkout, cancellation and Hinglish discovery. Scripted native tool calls are covered separately.

## Local review

- 116 targeted backend tests passed across the agent and its rules, commerce and MCP, and identity and health. Ruff lint and formatting checks passed.
- Frontend ESLint, TypeScript, five tests and the production build passed.
- Chrome verified the customer pages, cart switching in chat and menus, checkout, reconnect, tracking, mobile navigation and settings. Layout checks covered eight widths from 360 to 1920 CSS pixels. The final run recorded no uncaught page errors, unexpected failed requests or HTTP 5xx responses.
- Frontend at <http://127.0.0.1:5173> and backend readiness at <http://127.0.0.1:8000/api/ready>.
- Browser captures are saved to `.runtime/phase91-final`, including `23-mobile-tracking.png`, `24-direct-cart-switch.png`, `25-chat-cart-switch.png` and `26-chat-cart-total.png`. The browser script is `frontend/scripts/phase9-browser.mjs`.
- [Latest hosted CI checked](https://github.com/tanshuu8/twiggy-genie/actions/runs/50995568660) succeeded for the pushed Phase 8 commit `280c019`. Phase 9.1 is in the local working tree.

The locally verified application is ready for Phase 10 development. Live Gemini verification still needs confirmation of the key's Free Tier project.
