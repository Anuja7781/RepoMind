import math
import re
import uuid
from abc import ABC, abstractmethod
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import RagChunk, RagIndex
from app.services.rag.chunker import CodeChunk
from app.services.rag.config import MAX_SEARCH_CANDIDATES, MIN_SEARCH_SIMILARITY


@dataclass(frozen=True)
class VectorSearchHit:
    chunk: RagChunk
    similarity: float
    ranking_score: float


class VectorStore(ABC):
    """Persistent vector-store contract; scoped searches must always include an owner."""

    @abstractmethod
    def clear_index(self, db: Session, index_id: uuid.UUID) -> None:
        raise NotImplementedError

    @abstractmethod
    def add_batch(
        self,
        db: Session,
        index: RagIndex,
        chunks: list[CodeChunk],
        embeddings: list[list[float]],
    ) -> None:
        raise NotImplementedError

    @abstractmethod
    def search(
        self,
        db: Session,
        index: RagIndex,
        user_id: uuid.UUID,
        query_embedding: list[float],
        *,
        top_k: int,
        file_path: str | None = None,
        language: str | None = None,
        query_text: str = "",
    ) -> list[VectorSearchHit]:
        raise NotImplementedError


class PostgresJsonVectorStore(VectorStore):
    """Persist vectors in PostgreSQL JSON and score a bounded, scoped candidate set."""

    def clear_index(self, db: Session, index_id: uuid.UUID) -> None:
        db.query(RagChunk).filter(RagChunk.index_id == index_id).delete(
            synchronize_session=False
        )

    def add_batch(
        self,
        db: Session,
        index: RagIndex,
        chunks: list[CodeChunk],
        embeddings: list[list[float]],
    ) -> None:
        if len(chunks) != len(embeddings):
            raise ValueError("Chunk and embedding batch sizes do not match.")
        db.add_all(
            RagChunk(
                index_id=index.id,
                user_id=index.user_id,
                repository_id=index.repository_id,
                commit_sha=index.commit_sha,
                chunk_key=chunk.chunk_key,
                file_path=chunk.file_path,
                language=chunk.language,
                symbol_name=chunk.symbol_name,
                line_start=chunk.line_start,
                line_end=chunk.line_end,
                content=chunk.content,
                embedding=embedding,
            )
            for chunk, embedding in zip(chunks, embeddings)
        )

    def search(
        self,
        db: Session,
        index: RagIndex,
        user_id: uuid.UUID,
        query_embedding: list[float],
        *,
        top_k: int,
        file_path: str | None = None,
        language: str | None = None,
        query_text: str = "",
    ) -> list[VectorSearchHit]:
        statement = select(RagChunk).where(
            RagChunk.index_id == index.id,
            RagChunk.user_id == user_id,
            RagChunk.repository_id == index.repository_id,
            RagChunk.commit_sha == index.commit_sha,
        )
        if file_path:
            statement = statement.where(RagChunk.file_path.contains(file_path, autoescape=True))
        if language:
            statement = statement.where(RagChunk.language == language.casefold())

        chunks = db.scalars(statement.limit(MAX_SEARCH_CANDIDATES)).all()
        query_norm = math.sqrt(sum(value * value for value in query_embedding))
        if query_norm == 0:
            raise ValueError("Query embedding cannot be a zero vector.")
        query_terms = set(re.findall(r"[a-zA-Z0-9_]+", query_text.casefold()))
        hits: list[VectorSearchHit] = []
        for chunk in chunks:
            embedding = chunk.embedding
            if not isinstance(embedding, list) or len(embedding) != len(query_embedding):
                continue
            document_norm = math.sqrt(sum(float(value) ** 2 for value in embedding))
            if document_norm == 0:
                continue
            similarity = sum(
                query * float(document)
                for query, document in zip(query_embedding, embedding)
            ) / (query_norm * document_norm)
            searchable = f"{chunk.file_path} {chunk.symbol_name or ''}".casefold()
            lexical_matches = sum(
                1 for term in query_terms if term in searchable
            )
            if similarity < MIN_SEARCH_SIMILARITY and not lexical_matches:
                continue
            lexical_boost = min(0.08, lexical_matches * 0.02)
            hits.append(
                VectorSearchHit(
                    chunk=chunk,
                    similarity=max(-1.0, min(1.0, similarity)),
                    ranking_score=similarity + lexical_boost,
                )
            )
        hits.sort(key=lambda hit: (hit.ranking_score, hit.similarity), reverse=True)
        return hits[:top_k]
