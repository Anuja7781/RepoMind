from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field


class RagIndexRequest(BaseModel):
    analysis_id: str = Field(min_length=1, max_length=200)
    force: bool = False


class RagIndexResponse(BaseModel):
    index_id: UUID
    repository_id: UUID
    repository: str
    analysis_id: str
    commit_sha: str
    embedding_model: str
    status: Literal["queued", "running", "completed", "partial", "failed"]
    files_total: int
    files_processed: int
    chunks_total: int
    chunks_indexed: int
    failures: list[str] = Field(default_factory=list)
    error_message: str | None = None


class RagRepositoryQuery(BaseModel):
    repository_id: UUID
    commit_sha: str = Field(min_length=7, max_length=100)
    top_k: int = Field(default=5, ge=1, le=20)
    file_path: str | None = Field(default=None, max_length=1_024)
    language: str | None = Field(default=None, max_length=50)


class RagSearchRequest(RagRepositoryQuery):
    query: str = Field(min_length=1, max_length=4_000)


class RagChatRequest(RagRepositoryQuery):
    question: str = Field(min_length=1, max_length=4_000)


class RagEvidence(BaseModel):
    evidence_id: str
    file_path: str
    language: str
    symbol_name: str | None = None
    line_start: int
    line_end: int
    similarity: float
    content: str


class RagSearchResponse(BaseModel):
    repository_id: UUID
    repository: str
    commit_sha: str
    query: str
    status: Literal["completed", "insufficient_evidence"]
    results: list[RagEvidence] = Field(default_factory=list)


class RagCitation(BaseModel):
    file_path: str
    language: str
    symbol_name: str | None = None
    line_start: int
    line_end: int
    evidence_id: str


class RagChatResponse(BaseModel):
    answer: str
    status: Literal["completed", "insufficient_evidence"]
    repository_id: UUID
    repository: str
    commit_sha: str
    model: str
    citations: list[RagCitation] = Field(default_factory=list)
    evidence: list[RagEvidence] = Field(default_factory=list)
