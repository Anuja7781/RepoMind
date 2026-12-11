from fastapi import APIRouter, Depends, HTTPException, Query, Request, status

from app.schemas import (
    ImpactAnalyzeRequest,
    ImpactEntity,
    ImpactEntitySearchResponse,
    ImpactResult,
    ImpactSimulateRequest,
)
from app.services.analysis_access import require_analysis_access
from app.services.impact_analysis_engine import (
    ImpactAnalysisEngine,
    ImpactEntityNotFoundError,
)
from app.services.impact_analysis_store import (
    ImpactAnalysisStore,
    ImpactResultNotFoundError,
)
from app.services.architecture_drift_store import (
    ArchitectureBaselineNotFoundError,
    ArchitectureDriftStore,
)
from app.services.auth import get_authenticated_user, require_csrf


router = APIRouter(
    prefix="/impact",
    dependencies=[
        Depends(require_analysis_access),
        Depends(get_authenticated_user),
        Depends(require_csrf),
    ],
)


def _store(request: Request) -> ImpactAnalysisStore:
    return request.app.state.impact_analysis_store


@router.get("/entities", response_model=ImpactEntitySearchResponse)
async def search_impact_entities(
    result_id: str = Query(min_length=43, max_length=43),
    search: str = Query(default="", max_length=200),
    entity_type: str | None = Query(default=None),
    file_path: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    request: Request = None,
) -> ImpactEntitySearchResponse:
    analysis = request.app.state.analysis_transfer_store.retrieve(result_id)
    if analysis is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="The repository analysis reference is invalid or has expired.",
        )
    entities, total = ImpactAnalysisEngine().search_entities(
        analysis,
        search,
        entity_type,
        file_path,
        limit,
        offset,
    )
    return ImpactEntitySearchResponse(
        entities=entities,
        total=total,
        source_analysis_id=analysis.analysis_id,
        source_commit_id=analysis.coverage.commit_id if analysis.coverage else None,
        repository=f"{analysis.owner}/{analysis.name}@{analysis.default_branch}",
    )


@router.post("/entities/list", response_model=ImpactEntitySearchResponse)
async def list_entities(
    payload: dict,
    request: Request,
) -> ImpactEntitySearchResponse:
    analysis = payload.get("analysis")
    if not isinstance(analysis, dict):
        raise HTTPException(status_code=422, detail="A repository analysis context is required.")
    from app.schemas import RepositoryAnalysis
    try:
        repository = RepositoryAnalysis.model_validate(analysis)
    except ValueError as error:
        raise HTTPException(status_code=422, detail="Repository analysis context is invalid.") from error
    entities, total = ImpactAnalysisEngine().search_entities(
        repository,
        str(payload.get("search", "")),
        payload.get("entity_type"),
        payload.get("file_path"),
        int(payload.get("limit", 100)),
        int(payload.get("offset", 0)),
    )
    return ImpactEntitySearchResponse(
        entities=entities,
        total=total,
        source_analysis_id=repository.analysis_id,
        source_commit_id=repository.coverage.commit_id if repository.coverage else None,
        repository=f"{repository.owner}/{repository.name}@{repository.default_branch}",
    )


@router.post("/analyze", response_model=ImpactResult)
async def analyze_impact(
    payload: ImpactAnalyzeRequest,
    request: Request,
) -> ImpactResult:
    try:
        result = ImpactAnalysisEngine().analyze(payload)
    except ImpactEntityNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Impact entity was not found: {error}",
        ) from error
    return _store(request).save(result)


@router.post("/simulate", response_model=ImpactResult)
async def simulate_impact(
    payload: ImpactSimulateRequest,
    request: Request,
) -> ImpactResult:
    try:
        baseline = None
        if payload.baseline_id:
            try:
                drift_store: ArchitectureDriftStore = request.app.state.architecture_drift_store
                baseline = drift_store.get_baseline(payload.baseline_id)
                repository_id = f"{payload.analysis.owner}/{payload.analysis.name}"
                if baseline.repository != repository_id:
                    raise HTTPException(
                        status_code=status.HTTP_409_CONFLICT,
                        detail="The selected architecture baseline belongs to a different repository.",
                    )
            except ArchitectureBaselineNotFoundError as error:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail="Architecture baseline was not found.",
                ) from error
        result = ImpactAnalysisEngine().simulate(payload, baseline)
    except ImpactEntityNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Impact entity was not found: {error}",
        ) from error
    except ValueError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(error),
        ) from error
    return _store(request).save(result)


@router.get("/entities/{entity_id}", response_model=ImpactEntity)
async def retrieve_impact_entity(
    entity_id: str,
    result_id: str = Query(min_length=43, max_length=43),
    request: Request = None,
) -> ImpactEntity:
    analysis = request.app.state.analysis_transfer_store.retrieve(result_id)
    if analysis is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="The repository analysis reference is invalid or has expired.",
        )
    try:
        return ImpactAnalysisEngine().get_entity(analysis, entity_id)
    except ImpactEntityNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Impact entity was not found: {error}",
        ) from error


@router.get("/{impact_id}", response_model=ImpactResult)
async def retrieve_impact(
    impact_id: str,
    request: Request,
) -> ImpactResult:
    try:
        return _store(request).get(impact_id)
    except ImpactResultNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Impact result was not found.",
        ) from error
