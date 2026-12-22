"""Incrementally generate genuine local E5 passage embeddings."""

import argparse
import asyncio
import json
import math
from time import perf_counter

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.database.session import create_engine
from app.models.embeddings import DishEmbedding
from app.search.embeddings import EmbeddingProvider, LocalEmbeddingProvider, validate_vector
from app.search.projections import catalogue_documents, content_hash


async def generate(
    db: AsyncSession, provider: EmbeddingProvider, batch_size: int
) -> dict[str, int]:
    docs = await catalogue_documents(db)
    existing = dict(
        (
            await db.execute(
                select(DishEmbedding.dish_id, DishEmbedding.source_hash).where(
                    DishEmbedding.model == provider.model,
                    DishEmbedding.revision == provider.revision,
                )
            )
        ).all()
    )
    changed = [doc for doc in docs if existing.get(doc.dish_id) != content_hash(doc.text)]
    await db.commit()
    texts = sorted({doc.text for doc in changed})
    vectors: dict[str, list[float]] = {}
    for start in range(0, len(texts), batch_size):
        batch = texts[start : start + batch_size]
        encoded = await provider.encode(batch, query=False)
        if len(encoded) != len(batch):
            raise RuntimeError("Embedding provider returned the wrong number of vectors")
        vectors.update(zip(batch, (validate_vector(vector) for vector in encoded), strict=True))
    for start in range(0, len(changed), 100):
        values = [
            {
                "dish_id": doc.dish_id,
                "model": provider.model,
                "revision": provider.revision,
                "source_hash": content_hash(doc.text),
                "embedding": vectors[doc.text],
            }
            for doc in changed[start : start + 100]
        ]
        statement = insert(DishEmbedding).values(values)
        await db.execute(
            statement.on_conflict_do_update(
                index_elements=["dish_id", "model", "revision"],
                set_={
                    "source_hash": statement.excluded.source_hash,
                    "embedding": statement.excluded.embedding,
                    "updated_at": func.now(),
                },
            )
        )
        await db.commit()
    rows = (
        await db.execute(
            select(
                DishEmbedding.dish_id,
                DishEmbedding.source_hash,
                func.vector_dims(DishEmbedding.embedding),
                func.vector_norm(DishEmbedding.embedding),
            ).where(
                DishEmbedding.model == provider.model, DishEmbedding.revision == provider.revision
            )
        )
    ).all()
    expected = {doc.dish_id: content_hash(doc.text) for doc in docs}
    if {
        key: digest
        for key, digest, dimension, norm in rows
        if dimension == 384 and math.isfinite(norm) and abs(norm - 1) < 0.001
    } != expected:
        raise RuntimeError("Embedding count, dimensions or source hashes differ")
    return {
        "dishes": len(docs),
        "generated": len(changed),
        "unchanged": len(docs) - len(changed),
        "unique_passages_encoded": len(texts),
        "dimension": 384,
    }


async def run(allow_download: bool) -> None:
    settings = Settings()
    if settings.database_url is None:
        raise RuntimeError("PostgreSQL must be configured")
    engine = create_engine(settings.database_url, settings.probe_timeout_seconds)
    provider = LocalEmbeddingProvider(
        settings, allow_download=allow_download, enforce_timeout=False
    )
    started = perf_counter()
    try:
        async with async_sessionmaker(engine)() as db:
            report = await generate(db, provider, settings.embedding_batch_size)
        print(
            json.dumps(
                report
                | {
                    "model": provider.model,
                    "revision": provider.revision,
                    "duration_seconds": round(perf_counter() - started, 3),
                }
            )
        )
    finally:
        await engine.dispose()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--allow-download", action="store_true", help="Download the public pinned model once"
    )
    args = parser.parse_args()
    try:
        asyncio.run(run(args.allow_download))
    except Exception as exc:
        print(
            f"Embedding generation failed ({type(exc).__name__}); "
            "check optional dependencies and model cache."
        )
        raise SystemExit(1) from None
