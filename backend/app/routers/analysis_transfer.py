from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from pydantic import ValidationError
from pydantic import BaseModel

from app.schemas import RepositoryAnalysis
from app.services.analysis_access import require_analysis_access
from app.services.analysis_transfer_store import (
    AnalysisTransferStore,
    AnalysisTransferStoreFullError,
)
from app.db import SessionLocal
from app.models import AnalysisResult, AnalysisRun
from app.models import User
from app.services.auth import get_authenticated_user
from app.services.auth import require_csrf
from app.models import User
from app.services.security_analyzer import normalize_security_presentation


router = APIRouter(
    dependencies=[
        Depends(require_analysis_access),
        Depends(get_authenticated_user),
        Depends(require_csrf),
    ]
)


class AnalysisTransferRequest(BaseModel):
    analysis: RepositoryAnalysis


class AnalysisTransferResponse(BaseModel):
    result_id: str
    expires_in_seconds: int


class AnalysisTransferLookupRequest(BaseModel):
    result_id: str


def _store_from_request(request: Request) -> AnalysisTransferStore:
    return request.app.state.analysis_transfer_store


def _preserve_database_artifacts(
    transferred: RepositoryAnalysis,
    stored_snapshot: RepositoryAnalysis | None,
) -> RepositoryAnalysis:
    if stored_snapshot is None or not stored_snapshot.database_artifact_files:
        return transferred.model_copy(update={"database_artifact_files": []})
    same_analysis_context = (
        stored_snapshot.analysis_id == transferred.analysis_id
        and stored_snapshot.owner.casefold() == transferred.owner.casefold()
        and stored_snapshot.name.casefold() == transferred.name.casefold()
        and stored_snapshot.default_branch == transferred.default_branch
        and stored_snapshot.coverage.branch == transferred.coverage.branch
        and stored_snapshot.coverage.commit_id == transferred.coverage.commit_id
    )
    if not same_analysis_context:
        return transferred.model_copy(update={"database_artifact_files": []})
    return transferred.model_copy(
        update={
            "database_artifact_files": stored_snapshot.database_artifact_files,
        }
    )


@router.post(
    "/analysis-results",
    response_model=AnalysisTransferResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_analysis_transfer(
    transfer: AnalysisTransferRequest,
    request: Request,
    response: Response,
    user: User = Depends(get_authenticated_user),
) -> AnalysisTransferResponse:
    response.headers["Cache-Control"] = "no-store"
    response.headers["Pragma"] = "no-cache"
    try:
        safe_analysis = transfer.analysis.model_copy(
            update={"database_artifact_files": []}
        )
        result_id, expires_in_seconds = _store_from_request(request).store(
            safe_analysis,
            str(user.id),
        )
    except AnalysisTransferStoreFullError as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Temporary analysis transfer storage is full. Try again shortly.",
        ) from error

    return AnalysisTransferResponse(
        result_id=result_id,
        expires_in_seconds=expires_in_seconds,
    )


@router.post("/analysis-results/retrieve", response_model=RepositoryAnalysis)
async def retrieve_analysis_transfer(
    lookup: AnalysisTransferLookupRequest,
    request: Request,
    response: Response,
    user: User = Depends(get_authenticated_user),
) -> RepositoryAnalysis:
    response.headers["Cache-Control"] = "no-store"
    response.headers["Pragma"] = "no-cache"
    analysis = _store_from_request(request).retrieve(
        lookup.result_id,
        str(user.id),
    )
    if analysis is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Analysis result reference is invalid or has expired.",
        )
    if analysis.analysis_id:
        store = _store_from_request(request)
        analysis = _preserve_database_artifacts(
            analysis,
            store.retrieve_snapshot(analysis.analysis_id, str(user.id)),
        )
        try:
            store.store_snapshot(analysis, str(user.id))
        except AnalysisTransferStoreFullError as error:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="The repository analysis could not be retained for restoration. Run repository analysis again.",
            ) from error
    return analysis


@router.get(
    "/analysis-snapshots/{analysis_id}",
    response_model=RepositoryAnalysis,
)
async def retrieve_analysis_snapshot(
    analysis_id: str,
    request: Request,
    response: Response,
    user: User = Depends(get_authenticated_user),
) -> RepositoryAnalysis:
    response.headers["Cache-Control"] = "no-store"
    response.headers["Pragma"] = "no-cache"
    analysis = _store_from_request(request).retrieve_snapshot(
        analysis_id,
        str(user.id),
    )
    if analysis is None and SessionLocal is not None:
        try:
            with SessionLocal() as db:
                run = db.scalar(
                    select(AnalysisRun).where(
                        AnalysisRun.user_id == user.id,
                        AnalysisRun.analysis_id == analysis_id,
                    )
                )
                if run is not None:
                    result = db.scalar(
                        select(AnalysisResult).where(
                            AnalysisResult.run_id == run.id,
                            AnalysisResult.result_type == "repository_analysis",
                            AnalysisResult.user_id == user.id,
                        )
                    )
                    if result is not None:
                        analysis = RepositoryAnalysis.model_validate(result.payload)
        except (ValueError, SQLAlchemyError, ValidationError):
            analysis = None
    if analysis is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="The repository analysis snapshot is unavailable or expired. Run repository analysis again.",
        )
    payload = analysis.model_dump(mode="json")
    payload["security_analysis"] = normalize_security_presentation(
        payload.get("security_analysis"),
        payload.get("coverage"),
    )
    analysis = RepositoryAnalysis.model_validate(payload)
    return analysis
