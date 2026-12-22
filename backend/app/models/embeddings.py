from pgvector.sqlalchemy import VECTOR
from sqlalchemy import CheckConstraint, ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base
from app.models.identity import Timestamps

EMBEDDING_DIMENSION = 384


class DishEmbedding(Timestamps, Base):
    __tablename__ = "dish_embeddings"
    __table_args__ = (
        CheckConstraint("length(source_hash) = 64", name="ck_embedding_source_hash"),
        CheckConstraint("vector_norm(embedding) > 0", name="ck_embedding_nonzero"),
    )

    dish_id: Mapped[str] = mapped_column(
        ForeignKey("dishes.id", ondelete="CASCADE"), primary_key=True
    )
    model: Mapped[str] = mapped_column(String(150), primary_key=True)
    revision: Mapped[str] = mapped_column(String(100), primary_key=True)
    source_hash: Mapped[str] = mapped_column(String(64))
    embedding: Mapped[list[float]] = mapped_column(VECTOR(EMBEDDING_DIMENSION))
