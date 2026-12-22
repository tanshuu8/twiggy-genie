from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.embeddings import DishEmbedding
from app.search.embeddings import validate_vector


async def vector_ids(
    db: AsyncSession,
    model: str,
    revision: str,
    vector: list[float],
    source_hashes: dict[str, str],
    limit: int,
    min_similarity: float,
) -> list[str]:
    if not source_hashes:
        return []
    distance = DishEmbedding.embedding.cosine_distance(validate_vector(vector))
    rows = await db.execute(
        select(DishEmbedding.dish_id, DishEmbedding.source_hash, distance.label("distance"))
        .where(
            DishEmbedding.model == model,
            DishEmbedding.revision == revision,
            DishEmbedding.dish_id.in_(list(source_hashes)),
            distance <= 1 - min_similarity,
        )
        .order_by(distance, DishEmbedding.dish_id)
    )
    return [key for key, digest, _ in rows if source_hashes[key] == digest][:limit]
