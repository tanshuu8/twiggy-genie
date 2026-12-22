import asyncio
from dataclasses import dataclass

from elasticsearch import AsyncElasticsearch
from sqlalchemy import select
from sqlalchemy.engine import RowMapping
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.logging import logger
from app.models.embeddings import DishEmbedding
from app.schemas.catalog import SearchMode
from app.schemas.health import Dependencies, SearchCapabilities
from app.search.cache import SearchCache
from app.search.elasticsearch import dish_alias, lexical_ids
from app.search.embeddings import EmbeddingProvider, validate_vector
from app.search.normalization import normalize_query, public_food_query
from app.search.projections import content_hash, passage
from app.search.vector_search import vector_ids


def reciprocal_rank_fusion(rankings: list[list[str]], k: int = 60) -> dict[str, float]:
    scores: dict[str, float] = {}
    for ranking in rankings:
        for rank, key in enumerate(dict.fromkeys(ranking), start=1):
            scores[key] = scores.get(key, 0.0) + 1 / (k + rank)
    return scores


def names(row: RowMapping) -> tuple[str, str, str]:
    return tuple(normalize_query(row[field]) for field in ("dish_name", "name", "cuisine"))


def postgres_rank(query: str, rows: list[RowMapping]) -> list[str]:
    matches = []
    for row in rows:
        fields = names(row)
        exact = query in fields
        contains = any(query in field for field in fields)
        if contains:
            matches.append(
                (not exact, not fields[0].startswith(query), -row["dish_rating"], row["dish_id"])
            )
    return [row[-1] for row in sorted(matches)]


def row_hash(row: RowMapping) -> str:
    return content_hash(
        passage(
            row["dish_name"],
            row["cuisine"],
            row["veg_type"],
            row["jain_friendly"],
            row["spice_level"],
        )
    )


@dataclass(frozen=True, slots=True)
class RankedCandidates:
    ids: list[str]
    mode: SearchMode


class SearchRuntime:
    def __init__(
        self,
        settings: Settings,
        elasticsearch: AsyncElasticsearch | None,
        cache: SearchCache,
        provider: EmbeddingProvider | None,
    ) -> None:
        self.settings = settings
        self.elasticsearch = elasticsearch
        self.cache = cache
        self.provider = provider
        self.vector_available: bool | None = None

    async def capabilities(self, dependencies: Dependencies) -> SearchCapabilities:
        lexical = dependencies.elasticsearch
        if lexical == "available" and self.elasticsearch is not None:
            try:
                async with asyncio.timeout(self.settings.search_timeout_seconds):
                    if not await self.elasticsearch.indices.exists_alias(
                        name=dish_alias(self.settings)
                    ):
                        lexical = "unavailable"
            except Exception:
                lexical = "unavailable"
        semantic = "disabled" if self.provider is None else getattr(self.provider, "state", "cold")
        if semantic == "available" and self.vector_available is not True:
            semantic = "unavailable" if self.vector_available is False else "cold"
        mode = (
            "hybrid"
            if lexical == "available" and semantic == "available"
            else "lexical"
            if lexical == "available"
            else "semantic"
            if semantic == "available"
            else "postgres"
        )
        return SearchCapabilities(
            lexical=lexical, semantic=semantic, cache=dependencies.redis, mode=mode
        )

    async def lexical(self, query: str, eligible: set[str]) -> list[str] | None:
        if self.elasticsearch is None:
            return None
        try:
            limit = self.settings.search_candidate_limit
            async with asyncio.timeout(self.settings.search_timeout_seconds):
                cached = (
                    await self.cache.get("lexical", self.settings.search_index_prefix + ":" + query)
                    if public_food_query(query)
                    else None
                )
                if not isinstance(cached, list) or any(not isinstance(key, str) for key in cached):
                    cached = await lexical_ids(self.elasticsearch, self.settings, query, limit)
                    if public_food_query(query):
                        await self.cache.set(
                            "lexical", self.settings.search_index_prefix + ":" + query, cached
                        )
                filtered = [key for key in cached if key in eligible]
                if len(cached) == limit and len(filtered) < min(limit, len(eligible)):
                    # Expand against eligible IDs without caching personalized sets.
                    filtered = await lexical_ids(
                        self.elasticsearch, self.settings, query, limit, sorted(eligible)
                    )
                return [key for key in filtered if key in eligible]
        except Exception as exc:
            logger.warning("search_lexical_unavailable", extra={"error_type": type(exc).__name__})
            return None

    async def query_vector(self, query: str) -> list[float] | None:
        if self.provider is None:
            return None
        key = f"{self.provider.model}:{self.provider.revision}:{query}"
        try:
            cacheable = public_food_query(query)
            cached = await self.cache.get("query_vector", key) if cacheable else None
            if isinstance(cached, list):
                try:
                    return validate_vector(cached)
                except (ValueError, TypeError):
                    pass
            vectors = await self.provider.encode([query], query=True)
            vector = validate_vector(vectors[0])
            if cacheable:
                await self.cache.set("query_vector", key, vector)
            return vector
        except Exception as exc:
            logger.warning("search_embedding_unavailable", extra={"error_type": type(exc).__name__})
            return None

    async def semantic(
        self,
        db: AsyncSession,
        query: str,
        rows: list[RowMapping],
    ) -> list[str] | None:
        vector = await self.query_vector(query)
        if vector is None or self.provider is None:
            return None
        try:
            async with db.begin_nested():
                async with asyncio.timeout(self.settings.search_timeout_seconds):
                    present = await db.scalar(
                        select(DishEmbedding.dish_id)
                        .where(
                            DishEmbedding.model == self.provider.model,
                            DishEmbedding.revision == self.provider.revision,
                            DishEmbedding.dish_id.in_([row["dish_id"] for row in rows]),
                        )
                        .limit(1)
                    )
                    if present is None:
                        self.vector_available = False
                        return None
                    result = await vector_ids(
                        db,
                        self.provider.model,
                        self.provider.revision,
                        vector,
                        {row["dish_id"]: row_hash(row) for row in rows},
                        self.settings.search_candidate_limit,
                        self.settings.embedding_min_similarity,
                    )
                    self.vector_available = True
                    return result
        except Exception as exc:
            self.vector_available = False
            logger.warning("search_vector_unavailable", extra={"error_type": type(exc).__name__})
            return None

    async def rank(
        self,
        db: AsyncSession,
        text: str,
        rows: list[RowMapping],
        mode: SearchMode = "hybrid",
        preferred_cuisines: tuple[str, ...] = (),
    ) -> RankedCandidates:
        query = normalize_query(text)
        if not rows or not query:
            return RankedCandidates([], "postgres")
        baseline = postgres_rank(query, rows)
        if mode == "postgres":
            return RankedCandidates(baseline, "postgres")
        eligible = {row["dish_id"] for row in rows}

        async def optional_lexical() -> list[str] | None:
            return await self.lexical(query, eligible) if mode != "semantic" else None

        async def optional_semantic() -> list[str] | None:
            return await self.semantic(db, query, rows) if mode != "lexical" else None

        lexical, semantic = await asyncio.gather(optional_lexical(), optional_semantic())
        if lexical is None and semantic is None:
            return RankedCandidates(baseline, "postgres")
        rankings = [ranking for ranking in (lexical, semantic) if ranking is not None]
        if mode != "semantic":
            rankings.append(baseline)
            if not lexical and not baseline and len(query.split()) == 1:
                # A standalone missing food name should not be replaced by unrelated vectors.
                rankings = []
        scores = reciprocal_rank_fusion(rankings, self.settings.search_rrf_k)
        by_id = {row["dish_id"]: row for row in rows}
        exact = {key for key, row in by_id.items() if query in names(row)}
        ranked = sorted(
            scores,
            key=lambda key: (
                key not in exact,
                -scores[key],
                by_id[key]["cuisine"] not in preferred_cuisines,
                -by_id[key]["dish_rating"],
                key,
            ),
        )
        actual_mode: SearchMode = (
            "hybrid"
            if lexical is not None and semantic is not None
            else "lexical"
            if lexical is not None
            else "semantic"
        )
        return RankedCandidates(ranked[: self.settings.search_candidate_limit], actual_mode)
