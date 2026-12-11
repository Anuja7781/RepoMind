import os


DEFAULT_EMBEDDING_MODEL = "sentence-transformers/all-MiniLM-L6-v2"
DEFAULT_EMBEDDING_BATCH_SIZE = 32
DEFAULT_CHUNK_SIZE_CHARS = 8_000
DEFAULT_CHUNK_OVERLAP_CHARS = 500
DEFAULT_MAX_CONTEXT_CHARS = 12_000
MAX_SEARCH_CANDIDATES = 20_000
MAX_SEARCH_RESULTS = 20
MIN_SEARCH_SIMILARITY = 0.12


def _positive_int(name: str, default: int, minimum: int = 1) -> int:
    value = os.getenv(name)
    if value is None or not value.strip():
        return default
    try:
        parsed = int(value)
    except ValueError as error:
        raise ValueError(f"{name} must be an integer.") from error
    if parsed < minimum:
        raise ValueError(f"{name} must be at least {minimum}.")
    return parsed


def embedding_model_name() -> str:
    return os.getenv("RAG_EMBEDDING_MODEL", DEFAULT_EMBEDDING_MODEL).strip() or DEFAULT_EMBEDDING_MODEL


def embedding_batch_size() -> int:
    return _positive_int("RAG_EMBEDDING_BATCH_SIZE", DEFAULT_EMBEDDING_BATCH_SIZE)


def chunk_size_chars() -> int:
    return _positive_int("RAG_CHUNK_SIZE_CHARS", DEFAULT_CHUNK_SIZE_CHARS, 256)


def chunk_overlap_chars() -> int:
    size = chunk_size_chars()
    overlap = _positive_int("RAG_CHUNK_OVERLAP_CHARS", DEFAULT_CHUNK_OVERLAP_CHARS, 0)
    if overlap >= size:
        raise ValueError("RAG_CHUNK_OVERLAP_CHARS must be smaller than RAG_CHUNK_SIZE_CHARS.")
    return overlap


def max_context_chars() -> int:
    return _positive_int("RAG_MAX_CONTEXT_CHARS", DEFAULT_MAX_CONTEXT_CHARS, 1_000)
