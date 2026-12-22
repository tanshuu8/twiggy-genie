"""Evaluate independently reviewed catalogue relevance rubrics and eligibility."""

import argparse
import asyncio
import json
import math
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from statistics import mean, median
from time import perf_counter

from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.core.config import Settings
from app.core.identity import CITY_LOCATIONS, Diet
from app.database.session import create_engine
from app.models.embeddings import DishEmbedding
from app.recommendations.engine import similar_scores
from app.schemas.catalog import CatalogQuery, SearchMode
from app.search.cache import SearchCache
from app.search.elasticsearch import elastic_client
from app.search.embeddings import LocalEmbeddingProvider
from app.search.hybrid_search import SearchRuntime
from app.services.catalog import CatalogContext, Location, eligible_dish_rows, list_dishes
from app.services.catalog_rules import LOCAL_ZONE


def relevant(case: dict, row: dict) -> bool:
    # Human-defined independent labels use exact source fields and reviewed food families.
    if "exact_names" in case:
        return row["dish_name"] in case["exact_names"]
    if "restaurant_id" in case:
        return row["restaurant_id"] == case["restaurant_id"]
    if "cuisine" in case:
        return row["cuisine"] == case["cuisine"]
    name = row["dish_name"]
    for suffix in (" (Regular)", " (Combo)", " (Large)", " (Special)"):
        name = name.removesuffix(suffix)
    return name in case["base_names"]


async def run(modes: list[SearchMode], semantic: bool, repeats: int) -> dict:
    settings = Settings(search_embeddings_enabled=semantic)
    if settings.database_url is None:
        raise RuntimeError("Configure local PostgreSQL")
    engine = create_engine(settings.database_url, settings.probe_timeout_seconds)
    elastic = elastic_client(settings)
    redis = Redis.from_url(settings.redis_url.get_secret_value()) if settings.redis_url else None
    runtime = SearchRuntime(
        settings,
        elastic,
        SearchCache(redis, settings.search_cache_ttl_seconds, settings.search_timeout_seconds),
        LocalEmbeddingProvider(settings, enforce_timeout=False) if semantic else None,
    )
    fixtures = json.loads(
        Path(__file__).with_name("search_relevance.json").read_text(encoding="utf-8")
    )
    report = {}
    try:
        async with async_sessionmaker(engine)() as db:
            for mode in modes:
                latencies = []
                precision, recall, mrr = [], [], []
                violations = no_result_failures = 0
                cold = None
                cases = []
                for case in fixtures:
                    city = case["city"]
                    lat, lng = CITY_LOCATIONS[city]
                    context = CatalogContext(
                        datetime(2026, 12, 21, 12, tzinfo=LOCAL_ZONE),
                        settings.delivery_speed_kmph,
                        city=city,
                        diet=Diet(case.get("diet", "nonveg")),
                        allergens=tuple(case.get("allergens", [])),
                        budget=Decimal(case["budget"]) if "budget" in case else None,
                        location=Location(city, lat, lng),
                        search=runtime,
                    )
                    params = CatalogQuery(
                        q=case["query"],
                        city=city,
                        open_now=True,
                        page_size=5,
                        sort_by="relevance",
                        search_mode=mode,
                        max_eta_minutes=case.get("max_eta_minutes"),
                    )
                    truth = await eligible_dish_rows(db, params, context)
                    allowed = {row["dish_id"] for row in truth}
                    labels = {row["dish_id"] for row in truth if relevant(case, row)}
                    elapsed = []
                    for attempt in range(repeats + 1):
                        start = perf_counter()
                        result = await list_dishes(db, params, context)
                        ms = (perf_counter() - start) * 1000
                        if cold is None:
                            cold = ms
                        if attempt:
                            elapsed.append(ms)
                    ids = [row.id for row in result.items]
                    actual = result.retrieval_mode
                    matched = len(set(ids) & labels)
                    violations += len(set(ids) - allowed)
                    if not labels:
                        no_result_failures += bool(ids)
                    else:
                        precision.append(matched / 5)
                        recall.append(matched / len(labels))
                        mrr.append(
                            next(
                                (1 / index for index, key in enumerate(ids, 1) if key in labels), 0
                            )
                        )
                    latencies.extend(elapsed)
                    cases.append(
                        {
                            "label": case["label"],
                            "mode": actual,
                            "relevant_count": len(labels),
                            "returned": ids,
                            "precision_at_5": matched / 5 if labels else None,
                            "first_name": result.items[0].name if result.items else None,
                            "warm_median_ms": round(median(elapsed), 2),
                        }
                    )
                sorted_ms = sorted(latencies)
                report[mode] = {
                    "observed_modes": sorted({case["mode"] for case in cases}),
                    "precision_at_5": round(mean(precision), 4),
                    "recall_at_5": round(mean(recall), 4),
                    "mrr": round(mean(mrr), 4),
                    "first_query_ms": round(cold, 2),
                    "warm_median_ms": round(median(latencies), 2),
                    "warm_p95_ms": round(sorted_ms[math.ceil(0.95 * len(sorted_ms)) - 1], 2),
                    "constraint_violations": violations,
                    "no_result_failures": no_result_failures,
                    "case_count": len(cases),
                    "cases": cases,
                }
            city = "Hyderabad"
            lat, lng = CITY_LOCATIONS[city]
            context = CatalogContext(
                datetime(2026, 12, 21, 12, tzinfo=LOCAL_ZONE),
                settings.delivery_speed_kmph,
                city=city,
                diet=Diet.VEG,
                allergens=("peanut",),
                budget=Decimal(500),
                location=Location(city, lat, lng),
                search=runtime,
            )
            rows = await eligible_dish_rows(db, CatalogQuery(open_now=True), context)
            anchor = "D0827"
            labels = {
                row["dish_id"]
                for row in rows
                if row["dish_id"] != anchor
                and relevant({"base_names": ["Mysore Masala Dosa", "Masala Dosa"]}, row)
            }
            timings = []
            for attempt in range(repeats + 1):
                started = perf_counter()
                scores = await similar_scores(db, settings, anchor, rows)
                elapsed = (perf_counter() - started) * 1000
                if attempt:
                    timings.append(elapsed)
            top = sorted(scores, key=lambda key: (-scores[key], key))[:5]
            allowed = {row["dish_id"] for row in rows}
            anchor_vector = await db.get(
                DishEmbedding, (anchor, settings.embedding_model, settings.embedding_revision)
            )
            report["similar_dishes"] = {
                "anchor": anchor,
                "compatible_anchor_present": anchor_vector is not None,
                "returned": top,
                "precision_at_5": len(set(top) & labels) / 5,
                "recall_at_5": len(set(top) & labels) / len(labels) if labels else None,
                "mrr": next((1 / i for i, key in enumerate(top, 1) if key in labels), 0),
                "warm_median_ms": round(median(timings), 2),
                "constraint_violations": len(set(top) - allowed) + (anchor in top),
            }
    finally:
        if elastic:
            await elastic.close()
        if redis:
            await redis.aclose()
        await engine.dispose()
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--semantic", action="store_true", help="Enable the installed local model")
    parser.add_argument(
        "--modes",
        nargs="+",
        choices=["postgres", "lexical", "semantic", "hybrid"],
        default=["postgres", "lexical", "semantic", "hybrid"],
    )
    parser.add_argument("--repeats", type=int, default=2, choices=range(1, 6))
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    try:
        result = asyncio.run(run(args.modes, args.semantic, args.repeats))
        serialized = json.dumps(result, indent=2, ensure_ascii=True)
        if args.output:
            args.output.write_text(serialized, encoding="utf-8")
        print(
            json.dumps(
                {
                    mode: {key: value for key, value in data.items() if key != "cases"}
                    for mode, data in result.items()
                },
                indent=2,
            )
        )
    except Exception as exc:
        print(f"Benchmark failed ({type(exc).__name__}).")
        raise SystemExit(1) from None
