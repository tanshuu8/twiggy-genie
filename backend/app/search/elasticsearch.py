from elasticsearch import AsyncElasticsearch

from app.core.config import Settings
from app.search.normalization import normalize_query


def elastic_client(settings: Settings) -> AsyncElasticsearch | None:
    if settings.elasticsearch_url is None:
        return None
    return AsyncElasticsearch(
        settings.elasticsearch_url.get_secret_value(),
        request_timeout=settings.search_timeout_seconds,
        max_retries=0,
    )


def dish_alias(settings: Settings) -> str:
    return settings.search_index_prefix + "-dishes"


def restaurant_alias(settings: Settings) -> str:
    return settings.search_index_prefix + "-restaurants"


def lexical_query(query: str, eligible_ids: list[str] | None = None) -> dict:
    normalized = normalize_query(query)
    fields = ["dish_name^4", "restaurant_name^3", "cuisine^2"]
    clauses = [
        {"multi_match": {"query": normalized, "fields": fields, "type": "phrase", "boost": 6}},
        {"multi_match": {"query": normalized, "fields": fields, "operator": "and"}},
        {
            "multi_match": {
                "query": normalized,
                "fields": fields,
                "type": "bool_prefix",
                "operator": "and",
            }
        },
        {"term": {"dish_name.exact": {"value": normalized, "boost": 15}}},
        {"term": {"restaurant_name.exact": {"value": normalized, "boost": 12}}},
    ]
    if len(normalized) >= 4:
        clauses.append(
            {
                "multi_match": {
                    "query": normalized,
                    "fields": fields,
                    "operator": "and",
                    "fuzziness": "AUTO:4,7",
                    "prefix_length": 1,
                    "boost": 0.5,
                }
            }
        )
    return {
        "bool": {
            "should": clauses,
            "minimum_should_match": 1,
            "filter": ([{"terms": {"dish_id": eligible_ids}}] if eligible_ids is not None else []),
        }
    }


async def lexical_ids(
    client: AsyncElasticsearch,
    settings: Settings,
    query: str,
    limit: int,
    eligible_ids: list[str] | None = None,
) -> list[str]:
    response = await client.search(
        index=dish_alias(settings),
        query=lexical_query(query, eligible_ids),
        size=limit,
        sort=[{"_score": "desc"}, {"dish_id": "asc"}],
        source=False,
        track_total_hits=False,
    )
    return [hit["_id"] for hit in response["hits"]["hits"]]
