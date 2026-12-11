import math
import threading
from collections.abc import Sequence

from app.services.rag.config import (
    embedding_batch_size,
    embedding_model_name,
)


class EmbeddingUnavailableError(RuntimeError):
    """Raised when the local embedding model cannot be loaded or used."""


_model_cache: dict[str, object] = {}
_model_lock = threading.Lock()


def _load_model(model_name: str):
    with _model_lock:
        if model_name in _model_cache:
            return _model_cache[model_name]
        try:
            from sentence_transformers import SentenceTransformer
        except ImportError as error:
            raise EmbeddingUnavailableError(
                "Sentence Transformers is not installed. Install backend requirements."
            ) from error
        try:
            model = SentenceTransformer(model_name)
        except Exception as error:
            raise EmbeddingUnavailableError(
                f"The local embedding model '{model_name}' could not be initialized."
            ) from error
        _model_cache[model_name] = model
        return model


def embed_texts(
    texts: Sequence[str],
    *,
    model_name: str | None = None,
    batch_size: int | None = None,
) -> list[list[float]]:
    if not texts:
        return []
    resolved_model = model_name or embedding_model_name()
    resolved_batch_size = batch_size or embedding_batch_size()
    if resolved_batch_size < 1:
        raise ValueError("Embedding batch size must be positive.")
    if any(not isinstance(text, str) or not text.strip() for text in texts):
        raise ValueError("Embedding input must contain non-empty text strings.")

    model = _load_model(resolved_model)
    try:
        encoded = model.encode(
            list(texts),
            batch_size=resolved_batch_size,
            show_progress_bar=False,
            convert_to_numpy=True,
            normalize_embeddings=True,
        )
    except Exception as error:
        raise EmbeddingUnavailableError(
            f"The local embedding model '{resolved_model}' could not encode text."
        ) from error

    vectors = encoded.tolist() if hasattr(encoded, "tolist") else encoded
    if len(texts) == 1 and vectors and isinstance(vectors[0], (float, int)):
        vectors = [vectors]
    if len(vectors) != len(texts):
        raise EmbeddingUnavailableError("The embedding model returned an unexpected batch size.")

    normalized: list[list[float]] = []
    expected_dimensions: int | None = None
    for vector in vectors:
        values = [float(value) for value in vector]
        if not values or any(not math.isfinite(value) for value in values):
            raise EmbeddingUnavailableError("The embedding model returned invalid vector values.")
        norm = math.sqrt(sum(value * value for value in values))
        if norm == 0:
            raise EmbeddingUnavailableError("The embedding model returned a zero vector.")
        if expected_dimensions is None:
            expected_dimensions = len(values)
        elif len(values) != expected_dimensions:
            raise EmbeddingUnavailableError("The embedding model returned inconsistent vector dimensions.")
        normalized.append([value / norm for value in values])
    return normalized
