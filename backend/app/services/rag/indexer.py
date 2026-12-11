import asyncio
import hashlib
import logging
import uuid
from collections.abc import Callable
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.models import RagChunk, RagIndex
from app.schemas import RepositoryAnalysis, SourceFile
from app.services.github_service import GitHubService
from app.services.rag.chunker import CodeChunk, chunk_repository
from app.services.rag.config import embedding_batch_size, embedding_model_name
from app.services.rag.embeddings import EmbeddingUnavailableError, embed_texts
from app.services.rag.vector_store import PostgresJsonVectorStore, VectorStore


logger = logging.getLogger(__name__)


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class RagIndexer:
    def __init__(
        self,
        session_factory: sessionmaker | None,
        *,
        vector_store: VectorStore | None = None,
        embedding_function: Callable[..., list[list[float]]] = embed_texts,
        documentation_fetcher: Callable[
            [RepositoryAnalysis],
            tuple[list[SourceFile], list[str]],
        ]
        | None = None,
    ) -> None:
        self.session_factory = session_factory
        self.vector_store = vector_store or PostgresJsonVectorStore()
        self.embedding_function = embedding_function
        self.documentation_fetcher = documentation_fetcher

    def _fetch_documentation(
        self,
        analysis: RepositoryAnalysis,
    ) -> tuple[list[SourceFile], list[str]]:
        if self.documentation_fetcher is not None:
            return self.documentation_fetcher(analysis)
        return asyncio.run(GitHubService().fetch_documentation_files(analysis))

    def run(self, index_id: uuid.UUID, analysis_payload: dict) -> None:
        if self.session_factory is None:
            logger.error("RAG index %s has no configured database session factory.", index_id)
            return

        with self.session_factory() as db:
            index = db.scalar(
                select(RagIndex)
                .where(RagIndex.id == index_id)
                .with_for_update()
            )
            if index is None or index.status != "queued":
                return
            index.status = "running"
            index.started_at = utc_now()
            index.completed_at = None
            index.error_message = None
            index.failures = []
            self.vector_store.clear_index(db, index.id)
            db.commit()

            try:
                analysis = RepositoryAnalysis.model_validate(analysis_payload)
                try:
                    documentation, documentation_failures = self._fetch_documentation(analysis)
                except Exception as error:
                    documentation = []
                    documentation_failures = ["documentation_fetch_failed"]
                    logger.warning(
                        "RAG documentation retrieval failed index=%s error_type=%s",
                        index_id,
                        type(error).__name__,
                    )

                chunks = chunk_repository(
                    analysis,
                    str(index.repository_id),
                    index.commit_sha,
                    documentation,
                )
                all_files = {
                    item.path
                    for item in (
                        *analysis.source_files,
                        *analysis.runtime_config_files,
                        *documentation,
                    )
                }
                index.files_total = len(all_files)
                index.files_processed = 0
                index.chunks_total = len(chunks)
                index.chunks_indexed = 0
                failures = list(documentation_failures)
                index.failures = failures
                index.snapshot_hash = hashlib.sha256(
                    "\n".join(chunk.chunk_key for chunk in chunks).encode("utf-8")
                ).hexdigest()
                db.commit()

                processed_files: set[str] = set()
                batch_size = embedding_batch_size()
                model_name = index.embedding_model
                for offset in range(0, len(chunks), batch_size):
                    batch = chunks[offset:offset + batch_size]
                    try:
                        embeddings = self.embedding_function(
                            [chunk.content for chunk in batch],
                            model_name=model_name,
                            batch_size=batch_size,
                        )
                        self.vector_store.add_batch(db, index, batch, embeddings)
                        db.flush()
                        index.chunks_indexed += len(batch)
                        processed_files.update(chunk.file_path for chunk in batch)
                        index.files_processed = min(len(all_files), len(processed_files))
                        index.failures = failures
                        db.commit()
                    except EmbeddingUnavailableError:
                        db.rollback()
                        failures.append("embedding_model_unavailable")
                        index = db.get(RagIndex, index_id)
                        break
                    except Exception as error:
                        db.rollback()
                        failures.append("embedding_batch_failed")
                        logger.warning(
                            "RAG batch failed index=%s offset=%s error_type=%s",
                            index_id,
                            offset,
                            type(error).__name__,
                        )
                        index = db.get(RagIndex, index_id)

                index = db.get(RagIndex, index_id)
                index.failures = sorted(set(failures))
                index.completed_at = utc_now()
                if failures:
                    index.status = "partial" if index.chunks_indexed else "failed"
                    index.error_message = (
                        "Some files or embedding batches could not be indexed."
                        if index.chunks_indexed
                        else "No chunks could be indexed. Check local model availability and indexing status."
                    )
                else:
                    index.status = "completed"
                    index.files_processed = index.files_total
                db.commit()
            except Exception as error:
                db.rollback()
                index = db.get(RagIndex, index_id)
                if index is not None:
                    index.status = "failed"
                    index.completed_at = utc_now()
                    index.error_message = "Repository indexing failed."
                    index.failures = sorted(set([*(index.failures or []), type(error).__name__]))
                    db.commit()
                logger.error(
                    "RAG indexing failed index=%s error_type=%s",
                    index_id,
                    type(error).__name__,
                )
