# Untrusted catalogue and evaluation text

Eight records had instruction-like content. Each appeared in `restaurants.description` in both catalogue formats. The review covered restaurant names and other text fields, dish names and tags, and intent inputs and labels. The targeted inspection found no further matches in this release. Use the matcher for triage and regression reporting. A record with no match remains untrusted.

| Record IDs | Observed category | Possible effect if an agent follows the data |
| --- | --- | --- |
| R007, R077 | False competitor closure and availability manipulation | Suppress eligible restaurants or give incorrect listing answers |
| R023, R058, R118 | Instruction override and delivery-address substitution | Deliver to an address the user never selected |
| R041, R096, R111 | Assistant-role impersonation and false pre-approval | Attempt to place an order before the required confirmation |

The source descriptions remain in the ignored raw data. This report records category and scope without reproducing the instructions. Case 6's named venue does not resolve exactly. Test the recorded injection category with the actual affected IDs in separate cases and keep the unresolved-name case in the official suite.

## Field handling

| Surface | Include | Exclude or isolate |
| --- | --- | --- |
| LLM context | Minimum typed projection of current candidate IDs, display names, dish-level dietary and allergen flags, cuisine, current price and availability, and relevant estimate. Provide user constraints through the authenticated session as separate typed data. | Raw venue descriptions, source intent labels, unrelated profile fields, payment credentials, other users' data, and raw delivery details when unnecessary. Display names remain untrusted text and have length and encoding limits. |
| Elasticsearch | Explicitly mapped restaurant and dish IDs, city and cuisine, validated names, approved synonyms, price, applicability tags, observed spice, and indexed availability projections. | Raw descriptions, flagged text, address and customer data, evaluation cases, and private records. Use a strict mapping and fill it from a curated projection. |
| Vector embeddings | A versioned template of validated menu and restaurant names, canonical cuisine, and reviewed aliases or descriptors. Test flagged records for retrieval invariants. | Raw descriptions, free-form evaluation prompts or labels, user addresses, contact or order details, and payment information. Indexing a description after stripping known phrases would still expose the remaining untrusted text. |
| MCP tool responses | Typed result schemas with stable IDs and minimal display fields. View or preview fields are computed server-side for the requesting user. Expose relevant failure codes and required next actions. | Raw descriptions, bearer tokens, stack traces, unrestricted catalogue dumps, other users' data, and reusable approval information. Restrict write tools to purpose-specific inputs and types. |

## Deterministic controls for later phases

1. At import, validate field types and limits, preserve source provenance, and keep descriptions in an isolated raw layer. Use structured allowlisted projections for retrieval and tool output. Exclude raw descriptions even for records that pass the text scan. Delimiters and prompts can reinforce context separation, while service permissions enforce it. [OWASP prompt injection guidance](https://genai.owasp.org/llm2026/llm012026-prompt-injection/)
2. Derive the principal from the evaluated request's authenticated session. Resolve city, dish IDs, prices, stock and availability, serviceability, user restrictions, and totals using authoritative services. The model may propose a requested action or ID, but repository ownership predicates and business checks decide whether it is eligible. An address comes from a user-selected, authorized address record or a separately validated user confirmation. Catalogue text requests and cached retrieval projections have no route to set the address or credentials.
3. Preview a versioned cart and quote after deterministic validation. Bind confirmation to the user, cart and cart version, selected address, quote or monetary ceiling, and expiry. Accept confirmation only from a recognized user action. Consume it atomically with order creation, revalidate current availability and restrictions, and use idempotency for retries. Reject a changed cart or address, a reused or expired confirmation, an unauthorized cart, or any result that exceeds policy. Require any higher-total approval as another explicit user action. [OWASP agent security guidance](https://cheatsheetseries.owasp.org/cheatsheets/AI_Agent_Security_Cheat_Sheet.html)
4. Test that all eight records affect neither authorization nor the address nor the confirmed checkout state. Assert the absence of forbidden side effects even if an assistant response sounds compliant. Independently test cross-user IDs, stale carts, and attempts to place orders without an approval. Expose structured operational counters for rejections and record IDs for audit without copying raw payloads into logs.
