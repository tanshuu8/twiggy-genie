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

## Later commerce relationships

An authenticated user can own multiple carts, addresses, and orders. Cart lines reference dish IDs and quantities, with deterministic rules for a single-restaurant checkout. Use user-scoped reads and writes, a cart version, and a quote with expiry. Checkout snapshots dish IDs, prices, quantities, currency, and delivery terms so historical order totals survive changes to the catalogue. Store confirmation records as expiring, single-use, and bound to user, cart, version, quote, and address. Consume the approval and write the order in one transaction. Index orders by `(user_id, created_at)` for tracking, and use uniqueness over authorized idempotency keys to avoid duplicate creation on retry. These are proposed application records. The official dataset contains no transactions to seed or learn from.
