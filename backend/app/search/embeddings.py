import asyncio
import math
from collections.abc import Sequence
from typing import Any, Protocol

from app.core.config import Settings
from app.models.embeddings import EMBEDDING_DIMENSION


class EmbeddingProvider(Protocol):
    model: str
    revision: str

    async def encode(self, values: Sequence[str], *, query: bool) -> list[list[float]]: ...


def validate_vector(vector: Sequence[float]) -> list[float]:
    if len(vector) != EMBEDDING_DIMENSION or any(not math.isfinite(value) for value in vector):
        raise ValueError("Invalid embedding dimension or non-finite values")
    norm = math.sqrt(sum(value * value for value in vector))
    if not math.isfinite(norm) or norm <= 0:
        raise ValueError("Invalid embedding norm")
    return [float(value / norm) for value in vector]


class LocalEmbeddingProvider:
    def __init__(
        self, settings: Settings, *, allow_download: bool = False, enforce_timeout: bool = True
    ) -> None:
        self.model = settings.embedding_model
        self.revision = settings.embedding_revision
        self.settings = settings
        self.allow_download = allow_download
        self.enforce_timeout = enforce_timeout
        self._model: Any = None
        self._lock = asyncio.Lock()
        self._pending = 0
        self.state = "cold"

    def _encode(self, values: Sequence[str], query: bool) -> list[list[float]]:
        if self._model is None:
            import torch
            from sentence_transformers import SentenceTransformer

            torch.set_num_threads(self.settings.embedding_cpu_threads)
            self._model = SentenceTransformer(
                self.model,
                revision=self.revision,
                device="cpu",
                trust_remote_code=False,
                cache_folder=str(self.settings.embedding_cache_dir),
                local_files_only=not self.allow_download,
            )
            dimension = getattr(self._model, "get_embedding_dimension", None)
            if dimension is None:
                dimension = self._model.get_sentence_embedding_dimension
            if dimension() != EMBEDDING_DIMENSION:
                self._model = None
                raise ValueError("Embedding model must produce 384-dimensional vectors")
        prefix = "query: " if query else "passage: "
        vectors = self._model.encode(
            [prefix + value for value in values],
            batch_size=self.settings.embedding_batch_size,
            normalize_embeddings=True,
            show_progress_bar=False,
            convert_to_numpy=True,
        )
        return [validate_vector(vector.tolist()) for vector in vectors]

    async def encode(self, values: Sequence[str], *, query: bool) -> list[list[float]]:
        if not values:
            return []
        if self._pending >= 2:
            raise RuntimeError("Local embedding worker is busy")
        self._pending += 1

        async def work() -> list[list[float]]:
            try:
                async with self._lock:
                    result = await asyncio.to_thread(self._encode, values, query)
                self.state = "available"
                return result
            except Exception:
                self.state = "unavailable"
                raise
            finally:
                self._pending -= 1

        task = asyncio.create_task(work())
        # Keep the lock and concurrency slot until the CPU job finishes, even after a timeout.
        task.add_done_callback(
            lambda finished: finished.exception() if not finished.cancelled() else None
        )
        if not self.enforce_timeout:
            return await asyncio.shield(task)
        async with asyncio.timeout(self.settings.embedding_timeout_seconds):
            return await asyncio.shield(task)
