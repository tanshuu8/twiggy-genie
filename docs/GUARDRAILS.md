# Commerce guardrails

`app/guardrails` defines shared SQL eligibility predicates, typed request constraints, budget and delivery decisions, and the confirmation state machine. Discovery applies predicates before ranking and pagination. The same predicates inspect every proposed cart line and every checkout quote against current records. The REST handlers supply an authenticated identity and call the services that future MCP tools will share.

## Dietary compatibility

| Effective diet | Vegetarian | Explicitly Jain vegetarian | Egg | Nonvegetarian |
| --- | --- | --- | --- | --- |
| `jain` | No | Yes | No | No |
| `veg` | Yes | Yes | No | No |
| `eggetarian` | Yes | Yes | Yes | No |
| `nonveg` | Yes | Yes | Yes | Yes |

The backend intersects the profile and request diets. Classification comes from structured dataset tags. Missing or invalid classifications, Jain flags on meat or egg dishes, and contradictions with a known egg declaration fail eligibility.

## Allergens

The catalogue's seven tags are `dairy`, `egg`, `gluten`, `peanut`, `shellfish`, `soy`, and `tree_nut`. Case, spaces, and verified aliases are normalized using the same identity function. Examples include milk → dairy, eggs → egg, soya → soy, and groundnuts or moongphali → peanut. Tree nuts, peanuts, shellfish, and other fish remain distinct. Saved and temporary exclusions are combined, including unknown names.

An explicitly empty source declaration is distinguishable from a missing declaration. If the user declares allergies, a known conflict is rejected and missing metadata, an unsupported exclusion, or an unrecognized dish tag blocks eligibility when compatibility cannot be established. The catalogue has no cross-contact data or real-time ingredient verification.

## Spending

The backend uses integer paise. An `under` limit on 30,000 paise permits at most 29,999 paise. An `up_to` limit permits 30,000 paise. A unit-price limit applies to each dish, while the order limit applies to the complete payable amount. The current simulator has zero delivery and additional charges. Quantity increases and replacements recalculate totals atomically.

Temporary cart constraints can only narrow and persist through later edits and checkout. `PATCH /api/cart/constraints` can register restrictions even when an existing line needs to be removed. An explicit browser budget revision requires the session and CSRF credential, current cart version, and acknowledged current payable amount. It replaces the order cap for this cart and leaves the profile unchanged. The revision is cleared on checkout, explicit cart clear, or a profile budget change. Bearer callers can supply lower limits. Budget errors carry the scope, stated limit, highest payable amount, current amount, excess, and next action.

## Confirmation

1. Preview validates the complete cart and issues an expiring confirmation bound to the owner, cart version, owned address, restrictions, dish revisions, and exact payable total.
2. At or below ₹2,000, the client obtains explicit human approval of the displayed quote and sends the confirmation with the order request.
3. Above ₹2,000, the client obtains initial approval and calls `POST /api/orders/confirm`. The server records that stage and returns a new warning with an opaque `warning_id`.
4. The client presents the warning and obtains separate human approval. `POST /api/orders/confirm-high-value` requires the same confirmation, exact total, and matching warning ID. It issues an opaque, one-time `approval_id`.
5. `POST /api/orders` revalidates the quote and consumes its confirmation and any approval in the same transaction as placement. Expired, superseded, and consumed state cannot be used again. The high-value sequence shares the original preview expiry.

The server verifies state transitions and credentials. A future Genie or external MCP client must collect actual human intent before calling each approval step. An authenticated bearer can perform permitted operations for its owner, and possession of a bearer token gives the server no evidence of a human gesture. Forward only owner-scoped tool arguments to shared services and keep the competition's eight tool names and evaluation-token response intact.

## Catalogue content boundary

The importer persists allowlisted fields and leaves raw release descriptions in the ignored archive. Search uses names and structured filters. Operational projections omit free-text names and descriptions, use constrained identifiers and enums, and expose canonical prices, availability, and declarations. Keep these projections separate from future model instructions. Human-facing names are display text with invisible control characters removed. Browser consumers must continue to use text rendering and escape any other output format. No embedding pipeline is active. Future indexing should continue to omit raw descriptions.

Opening flags and structured hours, owner-scoped addresses, current prices, and the confirmation state machine are the only sources for their respective decisions. Catalogue text has no write path to these values. [OWASP guidance on prompt injection](https://genai.owasp.org/llmrisk/llm01-prompt-injection/)

## Transactions and auditing

Cart writes, profile and address writes, and checkout take the same owner lock. Commerce then uses cart and applicable confirmation locks, with restaurant and dish share locks held through writes. PostgreSQL tracks changes to dish prices, dietary declarations, allergens, and restaurant or dish availability, including changes that are later reverted. Changes to saved restrictions and the chosen default address invalidate dependent approvals. A quote binds the current opening window, and checkout rechecks restaurant hours before placement. The simulator and cancellation use the same order-row lock.

Policy decisions emit UTC timestamps, request correlation IDs, operations, categories, outcomes, and stable error codes. They omit bearer tokens, confirmation IDs, full addresses, allergy declarations, and monetary amounts. Client errors may include scoped, actionable details such as the authenticated user's applicable spending limit. [PostgreSQL explicit locking](https://www.postgresql.org/docs/16/explicit-locking.html)

## Verification and limitations

The local focused suite passed all 67 cases on isolated PostgreSQL. It included all eight affected official records, with two closed-hour cases, three address cases, and three confirmation cases. The full backend suite passed all 171 tests. Hosted CI can run the synthetic tests without the archive. Rejected scenarios verify protected state, including unchanged carts, unconsumed confirmations, and the absence of unauthorized orders.

The dataset has no live inventory feed, medical safety guarantee, payment processing, or merchant delivery integration. Restaurant availability uses imported flags and operating hours, with a backend per-dish availability flag. Phase 6 exercises these policies through actual MCP protocol calls. LangGraph and model-context behavior will require integration tests when those components exist.
