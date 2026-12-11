from fastapi import APIRouter, Depends, HTTPException, Request, status

from app.schemas import (
    ArchitectureBaseline,
    ArchitectureBaselineCreateRequest,
    ArchitectureBaselineCreateResponse,
    ArchitectureDriftAnalyzeRequest,
    ArchitectureDriftCompareRequest,
    ArchitectureDriftResult,
    ArchitectureDriftSuggestion,
    RepositoryAnalysis,
)
from app.services.ai.reasoning_agent import ReasoningAgent
from app.services.ai.schemas import AIUnavailableError
from app.services.architecture_drift_analyzer import ArchitectureDriftAnalyzer
from app.services.analysis_transfer_store import AnalysisTransferStore
from app.services.architecture_drift_store import (
    ArchitectureBaselineNotConfirmedError,
    ArchitectureBaselineNotFoundError,
    ArchitectureBaselineRepositoryMismatchError,
    ArchitectureBaselineInvalidError,
    ArchitectureDriftStore,
)
from app.services.analysis_access import require_analysis_access
from app.services.auth import get_authenticated_user, require_csrf


router = APIRouter(
    prefix="/architecture-drift",
    dependencies=[
        Depends(require_analysis_access),
        Depends(get_authenticated_user),
        Depends(require_csrf),
    ],
)


def _store(request: Request) -> ArchitectureDriftStore:
    return request.app.state.architecture_drift_store


def _resolve_analysis(
    request_body: (
        ArchitectureDriftAnalyzeRequest
        | ArchitectureBaselineCreateRequest
        | ArchitectureDriftCompareRequest
    ),
    request: Request,
) -> RepositoryAnalysis:
    if request_body.analysis_id is None:
        if request_body.analysis is not None:
            return request_body.analysis
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="A repository analysis reference is required.",
        )

    analysis_id = request_body.analysis_id.strip()
    if not analysis_id or not request_body.repository or not request_body.branch:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Analysis ID, repository, and branch metadata are required.",
        )

    analysis_store: AnalysisTransferStore = request.app.state.analysis_transfer_store
    auth_user = getattr(request.state, "auth_user", None)
    owner_id = str(auth_user.id) if auth_user is not None else None
    analysis = analysis_store.retrieve_snapshot(analysis_id, owner_id)
    if analysis is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="The repository analysis snapshot is unavailable or expired. Run repository analysis again before using Architecture Drift.",
        )

    expected_repository = f"{analysis.owner}/{analysis.name}@{analysis.default_branch}"
    expected_branch = analysis.coverage.branch or analysis.default_branch
    expected_commit = analysis.coverage.commit_id
    if (
        request_body.repository.casefold() != expected_repository.casefold()
        or request_body.branch != expected_branch
        or request_body.commit_id != expected_commit
    ):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="The analysis reference does not match the stored repository, branch, and commit. Run repository analysis again.",
        )
    return analysis


@router.post("/analyze", response_model=ArchitectureDriftResult)
async def analyze_architecture_drift(
    request_body: ArchitectureDriftAnalyzeRequest,
    request: Request,
) -> ArchitectureDriftResult:
    analysis = _resolve_analysis(request_body, request)
    baseline = None
    if request_body.baseline_id:
        try:
            baseline = _store(request).get_baseline(request_body.baseline_id)
        except ArchitectureBaselineNotFoundError as error:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Architecture baseline was not found.",
            ) from error
        repository_id = f"{analysis.owner}/{analysis.name}"
        if baseline.repository != repository_id:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Baseline repository '{baseline.repository}' does not match '{repository_id}'.",
            )

    result = ArchitectureDriftAnalyzer(request_body.configuration).analyze(
        analysis,
        expected=request_body.expected_architecture,
        baseline=baseline,
    )
    return _store(request).save_result(result)


@router.post("/suggest", response_model=ArchitectureDriftSuggestion)
async def suggest_architecture(
    request_body: ArchitectureDriftAnalyzeRequest,
    request: Request,
) -> ArchitectureDriftSuggestion:
    analysis = _resolve_analysis(request_body, request)
    suggestion = ArchitectureDriftAnalyzer().suggest(analysis)
    evidence = [
        f"{component.name}: {component.source_file_count} source file(s), confidence={component.confidence}"
        for component in suggestion.components
    ]
    evidence.extend(
        f"{relationship.source_component} -> {relationship.target_component}: {relationship.label}"
        for relationship in suggestion.relationships
    )

    ai_status = "deterministic"
    ai_assisted = False
    try:
        ai_result = await ReasoningAgent().analyze(analysis)
        if ai_result.status == "completed":
            ai_status = "completed"
            ai_assisted = True
            if ai_result.architecture_summary:
                evidence.insert(
                    0,
                    f"AI architecture interpretation: {ai_result.architecture_summary}",
                )
    except AIUnavailableError as error:
        ai_status = "unavailable"

    return ArchitectureDriftSuggestion(
        suggested_architecture=suggestion,
        confirmed=False,
        ai_assisted=ai_assisted,
        ai_status=ai_status,
        evidence=evidence[:40],
        limitations=[
            "This is a source-recovery suggestion, not proof of design intent.",
            "No AI suggestion can become a baseline until the user confirms it.",
        ],
    )


@router.post(
    "/baselines",
    response_model=ArchitectureBaselineCreateResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_architecture_baseline(
    request_body: ArchitectureBaselineCreateRequest,
    request: Request,
) -> ArchitectureBaselineCreateResponse:
    if not request_body.confirmed:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Explicit user confirmation is required to create an architecture baseline.",
        )
    try:
        analysis = _resolve_analysis(request_body, request)
        baseline = _store(request).create_baseline(request_body, analysis)
    except ArchitectureBaselineNotConfirmedError as error:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Explicit user confirmation is required to create an architecture baseline.",
        ) from error
    except ArchitectureBaselineInvalidError as error:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(error),
        ) from error
    return ArchitectureBaselineCreateResponse(baseline=baseline)


@router.get("/baselines/{baseline_id}", response_model=ArchitectureBaseline)
async def retrieve_architecture_baseline(
    baseline_id: str,
    request: Request,
) -> ArchitectureBaseline:
    try:
        return _store(request).get_baseline(baseline_id)
    except ArchitectureBaselineNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Architecture baseline was not found.",
        ) from error


@router.post("/compare", response_model=ArchitectureDriftResult)
async def compare_architecture_drift(
    request_body: ArchitectureDriftCompareRequest,
    request: Request,
) -> ArchitectureDriftResult:
    analysis = _resolve_analysis(request_body, request)
    try:
        baseline = _store(request).get_baseline(request_body.baseline_id)
    except ArchitectureBaselineNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Architecture baseline was not found.",
        ) from error
    repository_id = f"{analysis.owner}/{analysis.name}"
    if baseline.repository != repository_id:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Baseline repository '{baseline.repository}' does not match '{repository_id}'.",
        )

    result = ArchitectureDriftAnalyzer(request_body.configuration).analyze(
        analysis,
        baseline=baseline,
    )
    return _store(request).save_result(result)


@router.get("/{analysis_id}", response_model=ArchitectureDriftResult)
async def retrieve_architecture_drift(
    analysis_id: str,
    request: Request,
) -> ArchitectureDriftResult:
    try:
        return _store(request).get_result(analysis_id)
    except KeyError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Architecture drift analysis was not found.",
        ) from error
