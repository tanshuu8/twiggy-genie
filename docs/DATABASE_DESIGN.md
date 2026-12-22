# PostgreSQL catalogue and commerce design

The release contains 120 restaurant rows and 3,000 dish rows linked many-to-one. Migration `20261221_catalog` implements the Phase 3 catalogue after the identity schema. The forty intent cases remain local evaluation inputs. Later commerce relationships below are proposals.

## Catalogue entities

```mermaid
erDiagram
    CUISINES ||--o{ RESTAURANTS : classifies
    RESTAURANTS ||--o{ DISHES : offers
    DISHES ||--o{ DISH_ALLERGENS : declares
    ALLERGENS ||--o{ DISH_ALLERGENS : classifies
```

| Table | Key fields and constraints | Initial indexes |
| --- | --- | --- |
| `cuisines` | One canonical cuisine per restaurant in v1. | Cuisine name primary key. |
| `restaurants` | Source text ID, cuisine FK, checked city, coordinates, rating, price band, source flag, daily opening and closing times, and import provenance. The release has one interval per restaurant, so there is no separate schedule table. Descriptions stay in the ignored release. | `(city, cuisine)` and cuisine for browse. Names remain non-unique. |
| `dishes` | Source text ID, non-null restaurant FK, name, `veg`, `egg`, or `nonveg` classification, Jain flag, spice level 0–5, price in INR paise, positive prep minutes, rating, import provenance, and an allergen declaration presence flag. Jain requires vegetarian. | `(restaurant_id, veg_type, price_paise)` plus a price index. Names remain non-unique. |
| `allergens` | Existing identity table. Its seven canonical source tags are shared with user allergy declarations. | Existing unique normalized name. |
| `dish_allergens` | Composite primary key `(dish_id, allergen_id)` with foreign keys. A known empty list is distinguishable from missing metadata. | Reverse `(allergen_id, dish_id)` for exclusion. |

Database constraints enforce stable invariants. The importer checks release-specific keys, distribution, and JSON/CSV parity and applies updates within one transaction. The source ID remains stable when names or prices change. Unrelated rows are preserved and a collision with a foreign-source ID aborts the import. Future search projections can denormalize this schema.

## Money, schedules and delivery

- Convert the integer rupee input to integer paise by multiplying by 100. Keep the currency with the monetary value. Use integer arithmetic for quantity multiplication and deterministic rounding for future fee and tax rules. A preview should disclose subtotal, discounts, fees, taxes, and total separately. A profile or request budget caps the applicable final total. The source includes individual dish prices only.
- Treat a false release open flag as a veto. Read valid daily windows in `Asia/Kolkata`, including overnight continuation, with inclusive opening and exclusive closing. Missing or malformed schedules yield unknown availability. Live stock, exceptions, and checkout revalidation are later work.
- Phase 3 uses Haversine distance from the restaurant to an owned same-city address. It estimates travel minutes at configurable speed and adds the matching dish's preparation time. Future checkout can incorporate service zones, live route estimates, and multi-dish preparation.

## Phase 4 commerce relationships

| Table | Relationships and invariants |
| --- | --- |
| `carts` | Unique owner FK and optional restaurant FK. The same active cart is reused after checkout, with a higher version. |
| `cart_items` | Cart and dish FKs, unique cart/dish pair and quantity 1–99. |
| `order_confirmations` | Owner, cart, version and address FK plus confirmation, quote and optional separate approval digests. Expiration, invalidation and consumption are recorded. Address deletion clears its FK and invalidates checkout. |
| `orders` | Owner, cart, restaurant and unique confirmation FKs. An additional unique cart/version pair prevents duplicates from different previews. Order prices, address and simulation offsets are immutable snapshots. An owner/time index serves history and a partial due index serves the simulator. |
| `order_items` | Order and dish FKs, unique order/dish pair, name, quantity, preparation time and unit price snapshots. Database triggers protect the snapshots and events. |
| `order_events` | Order FK, generated cursor ID, effective and recorded timestamps, unique order/status pair. |

The release contains no orders to import. Phase 4 creates order histories from explicit checkout requests. Orders retain their owning account for history, so evaluation-account cleanup must keep accounts with retained orders.

## Phase 5 policy persistence

Migration `20261221_guardrails` adds per-cart constraints and a browser-approved budget revision, and records the initial high-value approval and warning digest. Existing active previews are invalidated because the bound quote format changed. Order history stores the original strict or inclusive budget comparison with the immutable snapshot. Dish availability defaults to available for existing data. PostgreSQL triggers version changes to dish prices, diet and allergen data, and restaurant or dish availability, so a reverted change cannot revive a preview.

## Phase 7 embeddings

Migration `20261221_search` adds a `dish_embeddings` table with a 384-dimensional pgvector column, model and revision composite key, source passage hash and timestamps. The dish FK cascades on deletion. The source catalogue and user or order tables remain authoritative. Exact cosine distances are calculated over current compatible vectors. The table has no approximate vector index at the official catalogue size. [Search design](SEARCH_DESIGN.md)
