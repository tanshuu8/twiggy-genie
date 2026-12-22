# Search benchmark

Run from the backend directory against the actual imported catalogue. The fixture `scripts/search_relevance.json` contains reviewed named dishes, restaurant IDs, cuisines and meal families from the official release. Relevance rubrics are independent of the ranker. The benchmark first constructs the authoritative eligible set at a fixed Hyderabad local time of 12:00. Exact dish cases label exact names, typo and prefix cases label food families, and natural-language breakfast cases label reviewed breakfast menu items. No-result cases cover an absent food, an unsupported allergy and a strict combination with no eligible labelled dish.

```powershell
uv run --no-sync python -m scripts.benchmark_search --modes postgres lexical --repeats 2
uv run --no-sync python -m scripts.benchmark_search --semantic --repeats 2
```

Precision@5 uses five as denominator. Recall@5 uses all independently labelled eligible dishes; MRR measures the first relevant result in the top five. Averages exclude cases with empty relevance sets, which are evaluated through the no-result failure count. The benchmark measures the first query separately from the repeated warm queries, and counts any returned IDs outside the authoritative eligible set. The local fixture is supplementary to the competition's full intent evaluation.

## Measured results

Development PostgreSQL contained 120 restaurants and 3,000 dishes. Elasticsearch indexing took 7.083 seconds. A second invocation took 0.831 seconds and reported the projection unchanged. The four-mode comparison used 14 reviewed cases and two timed warm repetitions per case.

| Retrieval | Precision@5 | Recall@5 | MRR | First query (ms) | Warm median (ms) | Warm P95 (ms) | Constraint violations | No-result failures |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| PostgreSQL | 0.6909 | 0.2788 | 0.7273 | 156.29 | 88.44 | 214.60 | 0 | 0 |
| Elasticsearch + SQL | 0.7636 | 0.2918 | 0.8182 | 736.13 | 121.58 | 186.83 | 0 | 0 |
| Semantic | 0.9455 | 0.3048 | 1.0000 | 36598.97 | 227.41 | 359.04 | 0 | 2 |
| Hybrid | 0.9455 | 0.3048 | 1.0000 | 282.69 | 267.77 | 369.71 | 0 | 0 |

The lexical run returned Mysore Masala Dosa for the exact query and the Chaat Darbar 34 query, Masala Dosa (Large) for dosai, Paneer Biryani for panner and biriyani, and Idli Sambar for idl. The natural-language breakfast queries returned no lexical matches. Hybrid ranked Idli Sambar first for the English breakfast query and Masala Dosa (Special) first for the Hinglish query. Semantic-only retrieval returned eligible but irrelevant alternatives in two no-result cases. Hybrid returned no results in those cases and matched semantic precision and recall at higher warm median latency. The unsupported allergy produced an empty database result before retrieval. All four modes had zero eligibility violations.

The semantic first query includes the model's cold load. The first hybrid query reused the loaded model and cache within the same benchmark process. The first-query column is measured in execution order. Search throughput depends on concurrent local CPU, database and network work.

The pinned E5 model generated 3,000 verified 384-dimensional unit vectors from 130 unique catalogue passages. The full generation took 48.450 seconds. A repeat scan took 0.844 seconds and regenerated zero vectors. Synthetic numeric vectors in unit and integration tests verify storage and similarity geometry only. The benchmark reports observed retrieval modes if any optional dependency degrades.

Vector-based similarity for Mysore Masala Dosa (D0827) returned five reviewed dosa-family results and excluded the anchor. Its Precision@5 was 1.0000, Recall@5 was 0.1852, MRR was 1.0000 and warm median was 61 ms. There were zero eligibility violations.

The live native backend on port 8000 was ready with PostgreSQL, Redis and Elasticsearch. From a fresh Hyderabad vegetarian evaluation identity with peanut exclusion and ₹500 budget, REST search for dosai returned D0239, D1433 and D1437 (Masala Dosa variants), while suggestions for idl included D0238, D0831 and D1438 (Idli Sambar variants). Dinner recommendations included D2493, D2497 and D1892. The official MCP client discovered 19 typed tools, selected R010/D0239 and returned similar eligible dishes D1588, D0848 and D0840. The new evaluation account had zero completed orders. These calls did not create orders.

After model warm-up, the live backend reported hybrid mode with lexical, semantic and cache capabilities available. A fresh Hyderabad vegetarian identity received Idli Sambar dishes D0829, D0831 and D1450 for the English breakfast query. The official MCP client returned D0830, D0847 and D1436 as similar to D0827.
