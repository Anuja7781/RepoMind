import re
import uuid
from collections.abc import Callable

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from app.models import User
from app.services.ai.groq_provider import GroqProvider
from app.services.ai.schemas import AIProviderError
from app.services.rag.config import max_context_chars
from app.services.rag.retriever import RagRetriever
from app.services.rag.schemas import (
    RagCitation,
    RagEvidence,
    RagSearchResponse,
    RagChatResponse,
    RagRepositoryQuery,
    RagSearchRequest,
)
from app.services.rag.vector_store import VectorStore


EVIDENCE_REFERENCE = re.compile(r"\[(E\d+)\]")


class RagService:
    def __init__(
        self,
        *,
        retriever: RagRetriever | None = None,
        provider_factory: Callable[[], GroqProvider] | None = None,
        vector_store: VectorStore | None = None,
    ) -> None:
        self.retriever = retriever or RagRetriever(vector_store)
        self.provider_factory = provider_factory or self._default_provider

    @staticmethod
    def _default_provider() -> GroqProvider:
        import os

        return GroqProvider(
            os.getenv("GROQ_API_KEY"),
            os.getenv("GROQ_MODEL", "openai/gpt-oss-20b"),
        )

    async def search(
        self,
        db: Session,
        user: User,
        request: RagSearchRequest,
    ) -> RagSearchResponse:
        retrieval = await self.retriever.retrieve(
            db,
            user,
            request.repository_id,
            request.commit_sha,
            request.query,
            top_k=request.top_k,
            file_path=request.file_path,
            language=request.language,
        )
        results = [
            RagEvidence(
                evidence_id=f"E{position}",
                file_path=hit.chunk.file_path,
                language=hit.chunk.language,
                symbol_name=hit.chunk.symbol_name,
                line_start=hit.chunk.line_start,
                line_end=hit.chunk.line_end,
                similarity=round(hit.similarity, 6),
                content=hit.chunk.content,
            )
            for position, hit in enumerate(retrieval.hits, start=1)
        ]
        return RagSearchResponse(
            repository_id=retrieval.repository.id,
            repository=retrieval.repository.full_name,
            commit_sha=retrieval.index.commit_sha,
            query=request.query,
            status="completed" if results else "insufficient_evidence",
            results=results,
        )

    async def chat(
        self,
        db: Session,
        user: User,
        request: RagRepositoryQuery,
        question: str,
    ) -> RagChatResponse:
        retrieval = await self.retriever.retrieve(
            db,
            user,
            request.repository_id,
            request.commit_sha,
            question,
            top_k=request.top_k,
            file_path=request.file_path,
            language=request.language,
        )
        evidence, citation_by_id = self._bounded_evidence(retrieval.hits)
        if not evidence:
            return RagChatResponse(
                answer="Insufficient repository evidence was found to answer this question.",
                status="insufficient_evidence",
                repository_id=retrieval.repository.id,
                repository=retrieval.repository.full_name,
                commit_sha=retrieval.index.commit_sha,
                model="none",
            )

        provider = self.provider_factory()
        try:
            generated = await provider.answer_with_evidence(
                question,
                [
                    {
                        "evidence_id": item.evidence_id,
                        "file_path": item.file_path,
                        "language": item.language,
                        "symbol_name": item.symbol_name,
                        "line_start": item.line_start,
                        "line_end": item.line_end,
                        "content": item.content,
                    }
                    for item in evidence
                ],
            )
        except AIProviderError as error:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail={
                    "code": error.code,
                    "message": error.message,
                    "provider": error.provider,
                    "model": error.model,
                },
            ) from error

        answer = str(generated["answer"])
        cited_ids = list(dict.fromkeys(
            item for item in generated.get("citations", [])
            if isinstance(item, str) and item in citation_by_id
        ))
        cited_ids.extend(
            item
            for item in dict.fromkeys(EVIDENCE_REFERENCE.findall(answer))
            if item in citation_by_id and item not in cited_ids
        )

        def render_citation(match: re.Match[str]) -> str:
            citation = citation_by_id.get(match.group(1))
            if citation is None:
                return ""
            return f"[{citation.file_path}:L{citation.line_start}-L{citation.line_end}]"

        answer = EVIDENCE_REFERENCE.sub(render_citation, answer).strip()
        citations = [citation_by_id[item] for item in cited_ids]
        if not answer:
            answer = "Insufficient repository evidence was found to answer this question."
        return RagChatResponse(
            answer=answer,
            status="completed",
            repository_id=retrieval.repository.id,
            repository=retrieval.repository.full_name,
            commit_sha=retrieval.index.commit_sha,
            model=str(generated.get("model", provider.metadata.model)),
            citations=citations,
            evidence=evidence,
        )

    @staticmethod
    def _bounded_evidence(
        hits,
    ) -> tuple[list[RagEvidence], dict[str, RagCitation]]:
        remaining = max_context_chars()
        evidence: list[RagEvidence] = []
        citations: dict[str, RagCitation] = {}
        for position, hit in enumerate(hits, start=1):
            if remaining <= 0:
                break
            text = hit.chunk.content[:remaining]
            if not text.strip():
                continue
            line_end = hit.chunk.line_start + text.count("\n")
            if text.endswith("\n"):
                line_end -= 1
            line_end = max(hit.chunk.line_start, min(hit.chunk.line_end, line_end))
            evidence_id = f"E{len(evidence) + 1}"
            item = RagEvidence(
                evidence_id=evidence_id,
                file_path=hit.chunk.file_path,
                language=hit.chunk.language,
                symbol_name=hit.chunk.symbol_name,
                line_start=hit.chunk.line_start,
                line_end=line_end,
                similarity=round(hit.similarity, 6),
                content=text,
            )
            evidence.append(item)
            citations[evidence_id] = RagCitation(
                evidence_id=evidence_id,
                file_path=item.file_path,
                language=item.language,
                symbol_name=item.symbol_name,
                line_start=item.line_start,
                line_end=item.line_end,
            )
            remaining -= len(text)
        return evidence, citations
