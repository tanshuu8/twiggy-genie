# PostgreSQL design proposal

The release contains 120 restaurant rows and 3,000 dish rows linked many-to-one. Forty intent cases are evaluation fixtures. Keep them in the local evaluation input and out of commerce tables. The design is for review before creating models or migrations.

## Catalogue entities

```mermaid
erDiagram
    CITY ||--o{ RESTAURANT : contains
    CUISINE ||--o{ RESTAURANT : classifies
    RESTAURANT ||--o{ RESTAURANT_HOURS : schedules
    RESTAURANT ||--o{ DISH : offers
    DISH ||--o{ DISH_ALLERGEN : declares
    ALLERGEN ||--o{ DISH_ALLERGEN : classifies
```

| Table | Key fields and constraints | Initial indexes |
| --- | --- | --- |
| `city` | Stable canonical key, display name, IANA timezone. Seed the six cities. Assign `Asia/Kolkata` as an explicit application policy for the v1 service area. | Unique normalized key. |
| `cuisine` | Canonical key and display label. A restaurant has one source cuisine in v1. | Unique normalized key. |
| `restaurant` | Source text ID as primary key. FK to city and cuisine. Required display name, coordinates, source rating, price band, source open flag and import version. Latitude and longitude are bounded, rating is 0–5, price band is 1–4. Keep the source description in restricted provenance storage or the ignored release, outside operational queries. | `(city_id, cuisine_id)` for browse. Consider `(city_id, normalized_name)` for lookup. Keep names non-unique. |
| `restaurant_hours` | FK to restaurant. Weekly service windows with local weekday, opening time, closing time, and an explicit next-day marker, plus dated schedule exceptions when provided. A source schedule can remain unresolved during import if recurrence was not supplied. | `(restaurant_id, weekday)` and `(restaurant_id, local_date)` for exceptions. |
| `dish` | Source text ID as primary key. Required restaurant FK, name, diet classification limited to `veg`, `egg`, or `nonveg`, Jain flag, spice level 0–5, nonnegative price in paise, INR currency, positive prep minutes, rating in 0–5, and import version. Require the source Jain flag only for vegetarian entries where the verified business policy supports that rule. | `(restaurant_id, id)` for menus and `(restaurant_id, veg_type, price_paise)` if query plans justify it. Keep names non-unique to preserve 739 repeated groups. |
| `allergen` | Canonical tag key, controlled label, and verified alias rules kept in a deterministic normalization layer. | Unique tag key. |
| `dish_allergen` | Composite PK `(dish_id, allergen_id)` with foreign keys. Preserve declaration provenance or completeness separately on the dish to distinguish unknown coverage from an empty declared list. | Reverse `(allergen_id, dish_id)` for exclusion queries at scale. |

Use database constraints for stable invariants and import validation for release-specific properties such as ID format, 25 dishes per restaurant, source checksums, and parity between formats. Keep stable IDs when names or prices change. Store cuisine and city once as normalized entities. Keep search-oriented projections intentionally denormalized outside the authoritative catalogue.

## Money, schedules and delivery

- Convert the integer rupee input to integer paise by multiplying by 100. Keep the currency with the monetary value. Use integer arithmetic for quantity multiplication and deterministic rounding for future fee and tax rules. A preview should disclose subtotal, discounts, fees, taxes, and total separately. A profile or request budget caps the applicable final total. The source includes individual dish prices only.
- Treat a false source open flag as a veto. For other records, evaluate actual service windows, overrides, stock, and availability freshness. For a window that closes after midnight, check both the current local day's window and the previous day's overnight continuation. Weekday recurrence, holiday rules, and time-sensitive overrides require an explicit operational policy, because the release supplies a time window and a boolean only. Revalidate during checkout.
- Use restaurant coordinates as the origin, a user-confirmed geocoded address as the destination, and check service zones. Start with city and a bounding-box filter followed by great-circle distance for candidate pruning. A calibrated route estimator should supply travel minutes. A great-circle fallback can produce a clearly labelled estimate only when its assumptions and serviceability are supported. Calculate ETA as preparation minutes plus travel minutes, with a defined multi-dish prep aggregation and cutoff policy. Stale or low-confidence results must not satisfy a hard arrival deadline. Add a spatial index or extension only if query measurements warrant it.

## Later commerce relationships

An authenticated user can own multiple carts, addresses, and orders. Cart lines reference dish IDs and quantities, with deterministic rules for a single-restaurant checkout. Use user-scoped reads and writes, a cart version, and a quote with expiry. Checkout snapshots dish IDs, prices, quantities, currency, and delivery terms so historical order totals survive changes to the catalogue. Store confirmation records as expiring, single-use, and bound to user, cart, version, quote, and address. Consume the approval and write the order in one transaction. Index orders by `(user_id, created_at)` for tracking, and use uniqueness over authorized idempotency keys to avoid duplicate creation on retry. These are proposed application records. The official dataset contains no transactions to seed or learn from.
