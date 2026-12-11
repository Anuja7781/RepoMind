from datetime import datetime, timezone
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, Header, HTTPException, Query, Request, status
from fastapi.security import HTTPBearer
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db import SessionLocal, get_db
from app.models import AnalysisResult, AnalysisRun, RagIndex, Repository, RunStatus, User
from app.schemas import RepositoryAnalysis
from app.services.ai.schemas import AIProviderError
from app.services.analysis_access import require_analysis_access
from app.services.auth import get_authenticated_user, require_csrf
from app.services.rag.config import embedding_model_name
from app.services.rag.embeddings import EmbeddingUnavailableError
from app.services.rag.indexer import RagIndexer
from app.services.rag.rag_service import RagService
from app.services.rag.schemas import (
    RagChatRequest,
    RagChatResponse,
    RagIndexRequest,
    RagIndexResponse,
    RagSearchRequest,
    RagSearchResponse,
)


def require_documented_csrf(
    request: Request,
    x_repomind_csrf: str | None = Header(default=None, alias="X-RepoMind-CSRF"),
) -> None:
    _ = x_repomind_csrf
    require_csrf(request)


router = APIRouter(
    prefix="/rag",
    tags=["repository RAG"],
    dependencies=[
        Depends(require_analysis_access),
        Depends(HTTPBearer()),
        Depends(get_authenticated_user),
        Depends(require_documented_csrf),
    ],
)


def _index_response(index: RagIndex, repository: Repository) -> RagIndexResponse:
    return RagIndexResponse(
        index_id=index.id,
        repository_id=repository.id,
        repository=repository.full_name,
        analysis_id=index.analysis_id,
        commit_sha=index.commit_sha,
        embedding_model=index.embedding_model,
        status=index.status,
        files_total=index.files_total,
        files_processed=index.files_processed,
        chunks_total=index.chunks_total,
        chunks_indexed=index.chunks_indexed,
        failures=index.failures or [],
        error_message=index.error_message,
    )


def _load_owned_analysis(
    db: Session,
    user: User,
    analysis_id: str,
) -> tuple[Repository, RepositoryAnalysis]:
    run = db.scalar(
        select(AnalysisRun)
        .where(
            AnalysisRun.user_id == user.id,
            AnalysisRun.analysis_id == analysis_id,
            AnalysisRun.status == RunStatus.completed,
        )
        .order_by(AnalysisRun.completed_at.desc())
    )
    if run is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Completed repository analysis was not found for the authenticated user.",
        )
    repository = db.scalar(
        select(Repository).where(
            Repository.id == run.repository_id,
            Repository.user_id == user.id,
        )
    )
    result = db.scalar(
        select(AnalysisResult).where(
            AnalysisResult.run_id == run.id,
            AnalysisResult.user_id == user.id,
            AnalysisResult.result_type == "repository_analysis",
        )
    )
    if repository is None or result is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Persisted repository analysis is unavailable.",
        )
    try:
        analysis = RepositoryAnalysis.model_validate(result.payload)
    except ValueError as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Persisted repository analysis does not match the current schema.",
        ) from error
    if not analysis.coverage.commit_id or analysis.coverage.commit_id != run.commit_sha:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A commit-pinned analysis is required before indexing.",
        )
    return repository, analysis


@router.post(
    "/index",
    response_model=RagIndexResponse,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Index a persisted repository analysis",
    description=(
        "Queues indexing of the authenticated user's completed analysis. "
        "Chunks and local embeddings are persisted for that exact Git commit."
    ),
)
def index_repository(
    payload: RagIndexRequest,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    user: User = Depends(get_authenticated_user),
) -> RagIndexResponse:
    repository, analysis = _load_owned_analysis(db, user, payload.analysis_id)
    commit_sha = analysis.coverage.commit_id
    model_name = embedding_model_name()
    index = db.scalar(
        select(RagIndex).where(
            RagIndex.user_id == user.id,
            RagIndex.repository_id == repository.id,
            RagIndex.commit_sha == commit_sha,
            RagIndex.embedding_model == model_name,
        )
    )
    if index is not None and index.status == "running" and payload.force:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This repository version is already being indexed.",
        )
    if index is not None and not payload.force:
        if index.status == "queued":
            if SessionLocal is not None:
                background_tasks.add_task(
                    RagIndexer(SessionLocal).run,
                    index.id,
                    analysis.model_dump(mode="json"),
                )
        return _index_response(index, repository)

    now = datetime.now(timezone.utc)
    if index is None:
        index = RagIndex(
            user_id=user.id,
            repository_id=repository.id,
            analysis_id=payload.analysis_id,
            commit_sha=commit_sha,
            embedding_model=model_name,
            status="queued",
            created_at=now,
            updated_at=now,
        )
        db.add(index)
        try:
            db.flush()
        except IntegrityError:
            db.rollback()
            existing = db.scalar(
                select(RagIndex).where(
                    RagIndex.user_id == user.id,
                    RagIndex.repository_id == repository.id,
                    RagIndex.commit_sha == commit_sha,
                    RagIndex.embedding_model == model_name,
                )
            )
            if existing is None:
                raise
            return _index_response(existing, repository)
    else:
        index.analysis_id = payload.analysis_id
        index.status = "queued"
        index.files_total = 0
        index.files_processed = 0
        index.chunks_total = 0
        index.chunks_indexed = 0
        index.failures = []
        index.error_message = None
        index.updated_at = now
    db.commit()
    db.refresh(index)
    if SessionLocal is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="PostgreSQL is not configured for RAG indexing.",
        )

    background_tasks.add_task(
        RagIndexer(SessionLocal).run,
        index.id,
        analysis.model_dump(mode="json"),
    )
    return _index_response(index, repository)


@router.get(
    "/status/{repository_id}",
    response_model=RagIndexResponse,
    summary="Get repository indexing status",
)
def get_index_status(
    repository_id: UUID,
    commit_sha: str | None = Query(default=None, min_length=7, max_length=100),
    db: Session = Depends(get_db),
    user: User = Depends(get_authenticated_user),
) -> RagIndexResponse:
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
    statement = select(RagIndex).where(
        RagIndex.user_id == user.id,
        RagIndex.repository_id == repository.id,
    )
    if commit_sha:
        statement = statement.where(RagIndex.commit_sha == commit_sha)
    index = db.scalar(statement.order_by(RagIndex.updated_at.desc()))
    if index is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No RAG index exists for this repository.",
        )
    return _index_response(index, repository)
@router.post(
    "/search",
    response_model=RagSearchResponse,
    summary="Retrieve repository code by semantic similarity",
)
async def search_repository(
    payload: RagSearchRequest,
    db: Session = Depends(get_db),
    user: User = Depends(get_authenticated_user),
) -> RagSearchResponse:
    try:
        return await RagService().search(db, user, payload)
    except EmbeddingUnavailableError as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(error),
        ) from error
    except ValueError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(error),
        ) from error


@router.post(
    "/chat",
    response_model=RagChatResponse,
    summary="Answer a question using repository source evidence",
)
async def chat_with_repository(
    payload: RagChatRequest,
    db: Session = Depends(get_db),
    user: User = Depends(get_authenticated_user),
) -> RagChatResponse:
    try:
        return await RagService().chat(db, user, payload, payload.question)
    except EmbeddingUnavailableError as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(error),
        ) from error
    except ValueError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(error),
        ) from error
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
