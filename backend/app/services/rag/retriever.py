import asyncio
import uuid
from dataclasses import dataclass

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import RagIndex, Repository, User
from app.services.rag.embeddings import embed_texts
from app.services.rag.vector_store import (
    PostgresJsonVectorStore,
    VectorSearchHit,
    VectorStore,
)


@dataclass(frozen=True)
class RepositoryRetrieval:
    repository: Repository
    index: RagIndex
    hits: list[VectorSearchHit]


class RagRetriever:
    def __init__(self, vector_store: VectorStore | None = None):
        self.vector_store = vector_store or PostgresJsonVectorStore()

    async def retrieve(
        self,
        db: Session,
        user: User,
        repository_id: uuid.UUID,
        commit_sha: str,
        query: str,
        *,
        top_k: int,
        file_path: str | None = None,
        language: str | None = None,
    ) -> RepositoryRetrieval:
        repository = db.scalar(
            select(Repository).where(
                Repository.id == repository_id,
                Repository.user_id == user.id,
            )
        )
        if repository is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Repository was not found for the authenticated user.",
            )

        index = db.scalar(
            select(RagIndex).where(
                RagIndex.user_id == user.id,
                RagIndex.repository_id == repository.id,
                RagIndex.commit_sha == commit_sha,
            ).order_by(RagIndex.updated_at.desc())
        )
        if index is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="This repository commit has not been indexed.",
            )
        if index.status not in {"completed", "partial"}:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Repository indexing is {index.status}. Check the indexing status and retry.",
            )

        query_vectors = await asyncio.to_thread(
            embed_texts,
            [query],
            model_name=index.embedding_model,
        )
        if not query_vectors:
            return RepositoryRetrieval(repository, index, [])
        hits = self.vector_store.search(
            db,
            index,
            user.id,
            query_vectors[0],
            top_k=top_k,
            file_path=file_path,
            language=language,
            query_text=query,
        )
        return RepositoryRetrieval(repository, index, hits)
