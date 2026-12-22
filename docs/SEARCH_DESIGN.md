# Hybrid catalogue search

PostgreSQL owns the catalogue. The shared catalogue query builds a dish-level eligible set using the current profile, exact diet and allergen predicates, city, availability, rating, price, budget, spice and estimated delivery time. Lexical or vector candidates are admitted only by authoritative dish ID. The final SQL query reapplies those predicates during hydration and pagination, and checkout revalidates under its existing locks.

## Lexical retrieval

The installed Elasticsearch service is 8.19.26. The backend uses the official async Python client 8.19.3. `scripts.index_search` builds strict versioned restaurant and dish indexes and atomically switches aliases after bulk indexing and count verification. A digest of the projected records and mapping version makes repeat runs idempotent. Rebuilds reflect removed and changed records. Previous physical versions remain available for manual rollback and can be removed after reviewing aliases. PostgreSQL serializes rebuild invocations with an advisory transaction lock.

The dish projection carries stable IDs, display names, city, cuisine, diet, Jain flag, declared allergens, spice, integer price, rating, preparation time and dish availability. Raw restaurant and dish descriptions remain local. Exact normalized keywords and boosted phrase matches precede standard BM25 match and prefix queries. Fuzziness uses a length threshold and a required prefix. Safety fields use exact filters. Reviewed spelling aliases include biriyani/biryani, panner/paneer, chiken/chicken and dosai/dosa. Elasticsearch receives eligible IDs as an exact filter when public candidates need expansion. [Elasticsearch Python client](https://www.elastic.co/docs/reference/elasticsearch/clients/python)

Run from the backend directory with PostgreSQL and Elasticsearch configured.

```powershell
uv run --no-sync python -m scripts.index_search
```

## Semantic retrieval

The optional CPU-only provider uses Sentence Transformers and `intfloat/multilingual-e5-small`, pinned to revision `614241f622f53c4eeff9890bdc4f31cfecc418b3`. It produces 384-dimensional unit-normalized vectors using query and passage prefixes. It initializes lazily, reuses a loaded model, limits CPU concurrency, and runs inference away from the event loop. Request timeouts retain the worker slot until inference finishes.

The passage template uses a reviewed set of actual base food names, canonical cuisine, dish diet, Jain eligibility and structured spice. An unreviewed name contributes only structured fields until the vocabulary is reviewed. Raw descriptions and arbitrary name instructions are excluded. No ingredients, nutrients or cross-contact assurances are inferred.

Migration `20261221_search` stores vectors in `dish_embeddings`, keyed by dish, model and revision. SHA-256 of the versioned passage detects stale content. Generation deduplicates identical passages, batches inference, upserts changed vectors, and checks counts, hashes and dimensions. Foreign keys remove deleted dishes' vectors. Queries use exact cosine distance on compatible current hashes. The release contains 3,000 dishes, so there is no HNSW index. [E5 model card](https://huggingface.co/intfloat/multilingual-e5-small), [pgvector Python integration](https://github.com/pgvector/pgvector-python)

```powershell
uv sync --extra semantic --locked --no-python-downloads
uv run --no-sync python -m scripts.generate_embeddings --allow-download
uv run --no-sync python -m scripts.generate_embeddings
$env:SEARCH_EMBEDDINGS_ENABLED='true'
```

The optional dependencies resolve CPU PyTorch wheels on Windows and Linux using the official CPU index. Runtime query inference is local-only and reuses the cache. The default backend Docker image installs core dependencies. Use the optional extra in a native local backend or appropriately sized deployment image. The default cache is the ignored `.runtime/embedding-models` directory. The pinned safetensors file occupies 449 MiB and one observed CPU process used about 1.2 GiB during cold loading. Each model-enabled worker loads its own copy. The core backend defaults to lexical and SQL retrieval. Offline generation and benchmarking wait for cold loading to finish, while the live request path keeps its configured timeout.

## Fusion and fallback

Lexical and semantic retrieval run concurrently where configured. Reciprocal Rank Fusion uses one-based ranks and configurable k=60. Deduplication is by dish ID. Exact matches take precedence, with explicit profile cuisine preferences and ratings resolving ranking ties. Candidate windows are bounded by `SEARCH_CANDIDATE_LIMIT`; explicit catalogue sorts apply to the returned candidate set. Database substring matching over normalized names and cuisine supplies the PostgreSQL baseline. A standalone missing food name in hybrid mode does not automatically receive unrelated semantic alternatives.

| Capabilities | Retrieval |
| --- | --- |
| Elasticsearch and compatible embeddings | Hybrid |
| Elasticsearch only | Lexical with SQL matching |
| Embeddings only | Semantic with SQL matching |
| Both unavailable | PostgreSQL |
| Redis unavailable | Uncached |

Redis stores bounded-TTL public lexical IDs and local query vectors only for reviewed food vocabulary. Keys are hashed and versioned. Personalized candidate sets, history, addresses and credentials are excluded. Optional service failures produce safe fallbacks. `/api/ready` reports search-specific lexical, semantic and cache states. A cold model is reported until successful inference and vector retrieval.

## API and evaluation

`GET /api/search` returns dish search results and the observed retrieval mode. `GET /api/search/suggestions` uses lexical or SQL prefix-oriented retrieval. Both accept catalogue filters, including `q`, `search_mode`, `sort_by=relevance`, and pagination. Existing restaurant and menu routes and corresponding MCP tools share the pipeline.

The benchmark uses fixed local time, reviewed catalogue names and categories, and independent eligibility sets. See [benchmark measurements](SEARCH_BENCHMARKS.md) and [recommendation algorithms](RECOMMENDATIONS.md).
