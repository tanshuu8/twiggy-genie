# Recommendations and preference memory

Recommendation endpoints require an authenticated identity and derive eligibility from the shared catalogue service. They return currently orderable dishes in the selected delivery city. The simulator continues to require its normal checkout confirmations.

## Context and ranking

The contextual engine uses configurable Asia/Kolkata meal boundaries at 06:00, 11:00, 16:00, 19:00 and 23:00, with late night also covering early morning. Curated mappings use actual catalogue names. Breakfast includes idli sambar, rava upma, dosa and medu vada. Evening snack candidates include bhel puri, vada pav and dabeli. Availability and dietary or budget eligibility are hard filters. The mappings describe suggested meal periods without claiming nutritional properties.

Ranking can use query relevance, catalogue similarity, explicit preferred cuisine and spice, previous completed dish and cuisine affinity, a small normalized rating and ETA signal, and contextual meal relevance. Cuisine, history and meal weights are configurable. Reasons are emitted for evidence that actually applies, such as a matching explicit cuisine, a dish in the user's completed history, an estimated delivery within 30 minutes, or the current meal period.

## Similar dishes and cart additions

Item-to-item retrieval uses a compatible stored anchor vector and exact cosine similarity, excluding the original item and stale embeddings. When unavailable, structured cuisine, reviewed name, diet and spice similarity provide a fallback. Cart additions use the active cart's restaurant, exclude every selected dish and respect the cart's remaining order budget, per-item cap, temporary diet and allergy restrictions. Suggestions may be complementary based on co-occurrence evidence or contextual content.

## Collaborative filtering

The system aggregates distinct delivered orders from regular accounts. It counts candidate and anchor occurrences and computes confidence and lift. Default minimum support is three orders from at least three distinct customers. Only lift greater than one permits a pairing reason. Evaluation identities and cancelled orders are excluded. Other customers' records and purchase counts remain private. With insufficient evidence, the cart and context engine continues with structured recommendations. Synthetic fixtures test association behaviour in isolated PostgreSQL. The production catalogue contains no supplied interaction history.

## Own-history memory

Up to 100 recent delivered orders contribute recency-weighted dish, restaurant, cuisine and spice preferences. Typical order value is the median-low recorded payable amount. The service identifies the latest completed order and provides revalidated reorder suggestions. A full recent reorder is marked possible only if every original dish is currently eligible and the current total fits the default budget. The owned order history tool retrieves original quantities. Explicit preferences remain authoritative and historical orders never alter diet or allergens. Recommendations require subsequent cart and checkout actions.

## Interfaces

| REST | Result |
| --- | --- |
| `GET /api/recommendations` | Personalized/contextual eligible dishes |
| `GET /api/recommendations/similar/{dish_id}` | Similar eligible dishes |
| `GET /api/recommendations/cart` | Eligible same-restaurant additions |
| `GET /api/recommendations/usual` | Owned completed-order preferences and current reorder options |

The supplementary MCP tools `get_recommendations`, `get_similar_dishes` and `get_usual_order` call the same service. `get_recommendations` supports `kind=cart_addition` and optional catalogue filters. Inputs and outputs are typed, with public catalogue fields and supported reasons.
