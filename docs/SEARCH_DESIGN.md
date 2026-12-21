# Search and recommendation proposal

PostgreSQL owns catalogue truth. Search projections optimize candidate discovery. Filter by city, stable IDs when supplied, diet, declared allergens, availability, and defensible price and delivery bounds before presenting results. Repeat constraints against PostgreSQL after retrieval and at checkout, because an index can be delayed. Use city-scoped PostgreSQL menu and name lookup when Elasticsearch is unavailable.

## Elasticsearch mapping

Use a versioned alias with explicit strict mappings. Maintain a restaurant index for browsing and a dish index carrying a small restaurant projection for filtered candidate retrieval. Project changes from the database and rebuild the index from PostgreSQL when scoring or analyzers change.

| Field group | Mapping and use |
| --- | --- |
| `restaurant_id`, `dish_id`, `city_id`, `cuisine_id`, `diet_type`, `declared_allergens`, `currency` | `keyword` for exact filters, grouped values, and stable joins. |
| `restaurant_name`, `dish_name` | Analyzed `text` for lexical relevance, plus normalized `keyword` subfields for exact and case-folded lookups. Add reviewed transliteration and spelling synonyms after measuring relevance. |
| `jain_friendly`, `source_open`, `allergen_declaration_present` | `boolean`. Availability projections guide retrieval and expire, while commerce revalidates at read and write boundaries. |
| `price_paise`, `spice_level`, `prep_minutes`, `rating`, `price_band` | `long` for money, integer for discrete attributes and scaled numeric rating. Apply filters or small ranking weights without promoting unaffordable or ineligible results. |
| `restaurant_location` | `geo_point` for geographical candidate filters and distance sorting. A search distance remains separate from a travel ETA. |

Keep raw descriptive text and evaluation fields out of Elasticsearch. Use only approved text fields and structured catalogue attributes. [Elasticsearch field types](https://www.elastic.co/docs/reference/elasticsearch/mapping-reference/keyword)

## Embeddings and hybrid ranking

Generate future dish vectors from a documented template containing validated display names, cuisine, and approved descriptors. Store embedding model, version, content hash and vector dimensions with each vector projection keyed by stable ID. Choose dimensions with the selected model, and rebuild a separate version before switching active queries. Start with exact pgvector search over the eligible catalogue, since the release has 3,000 dishes total. Evaluate HNSW only when latency and recall justify it. Compare performance and recall with eligibility filters applied. No embeddings were generated in Phase 1. [pgvector indexing and filtering](https://github.com/pgvector/pgvector)

Retrieve lexical and vector candidates under the same eligibility rules, combine ranked lists using reciprocal rank fusion, de-duplicate by stable ID, and rehydrate from PostgreSQL. Apply optional ranking signals such as city relevance, exact-name match, time of day, verified delivery estimate, rating, diversity, and expressed preferences. Availability and exclusions remain hard rules. A missing travel estimate cannot satisfy a hard limit. Benchmark lexical-only and hybrid retrieval using city-scoped recall, top-k relevance, availability violations, and latency. [Elastic hybrid search](https://www.elastic.co/elasticsearch/hybrid-search)

## Recommendations and preference memory

- For a new user, start with stated city, diet, allergens, budget, and explicit taste. Rank eligible content by relevance, supply diversity, and observed catalogue attributes. For new dishes or restaurants, use content features and limited exposure among eligible candidates. The release has ratings without review counts or purchase history, so treat ratings as weak signals.
- When opted-in interaction history is available, keep per-user, time-stamped preferences with provenance and expiry. Distinguish durable preferences from a one-off request. Use accepted and rejected suggestions or verified previous orders as signals, and provide review, correction, and deletion. Keep saved preferences and order data out of shared search indices. Safety restrictions override learned affinity.
- Collaborative filtering is not feasible from this dataset. There are no user–item interactions, events, or transactions. Revisit only after enough privacy-governed activity exists. Compare it with content-based ranking using time-based holdouts and cold-start cohorts, and review sparsity, coverage, and whether it reinforces popularity bias.
