import re
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status

from app.schemas import (
    DatabaseGraphAnalyzeRequest,
    DatabaseGraphApiResponse,
    DatabaseGraphResult,
)
from app.services.analysis_access import require_analysis_access
from app.services.analysis_transfer_store import AnalysisTransferStore
from app.services.database_graph import DatabaseGraphAnalyzer
from app.services.database_graph_store import (
    DatabaseGraphStore,
    DatabaseGraphStoreFullError,
)
from app.services.auth import get_authenticated_user, require_csrf


router = APIRouter(
    prefix="/database-graph",
    dependencies=[
        Depends(require_analysis_access),
        Depends(get_authenticated_user),
        Depends(require_csrf),
    ],
)

_SECRET_KEY = re.compile(
    r"(?i)^(?:password|pwd|secret|token|api[_-]?key|access[_-]?key|"
    r"private[_-]?key|client[_-]?secret|database_url|database_uri|connection_string)$"
)
_SECRET_ASSIGNMENT = re.compile(
    r"(?i)\b(?:password|pwd|secret|token|api[_-]?key|access[_-]?key|"
    r"private[_-]?key|client[_-]?secret|database_url|database_uri|"
    r"connection_string)\b\s*[:=]\s*(?:\"[^\"]*\"|'[^']*'|[^\s,;]+)"
)
_SECRET_SQL_DEFAULT = re.compile(
    r"(?i)\b(?:password|pwd|secret|token|api[_-]?key|access[_-]?key|"
    r"private[_-]?key|client[_-]?secret)\b\s+"
    r"(?:[a-z][a-z0-9_]*(?:\s*\([^)]*\))?\s+)?"
    r"DEFAULT\s+(?:\"[^\"]*\"|'[^']*'|[^\s,;]+)"
)
_CONNECTION_STRING = re.compile(
    r"(?i)\b(?:mongodb(?:\+srv)?|postgres(?:ql)?|mysql|mariadb|mssql|"
    r"oracle|redis(?:s)?|cockroachdb):\/\/[^\s\"'<>]+"
)
_URI_CREDENTIALS = re.compile(r"(?i)([a-z][a-z0-9+.-]*:\/\/[^:/\s]+):[^@\s/]+@")
_SENSITIVE_PEM = re.compile(
    r"-----BEGIN (?P<label>(?:RSA |EC |OPENSSH )?PRIVATE KEY|"
    r"ENCRYPTED PRIVATE KEY|CERTIFICATE)-----.*?"
    r"-----END (?P=label)-----",
    re.I | re.S,
)
_SENSITIVE_PEM_BEGIN = re.compile(
    r"-----BEGIN (?:(?:RSA |EC |OPENSSH )?PRIVATE KEY|"
    r"ENCRYPTED PRIVATE KEY|CERTIFICATE)-----",
    re.I,
)


def _sanitize_string(value: str) -> str:
    value = _SENSITIVE_PEM.sub("<redacted-pem-content>", value)
    if _SENSITIVE_PEM_BEGIN.search(value):
        return "<redacted-pem-content>"
    value = _SECRET_ASSIGNMENT.sub("<redacted>", value)
    value = _SECRET_SQL_DEFAULT.sub("<redacted>", value)
    value = _URI_CREDENTIALS.sub(r"\1:<redacted>@", value)
    return _CONNECTION_STRING.sub("<redacted-connection-string>", value)


def _sanitize_value(value: Any, key: str | None = None) -> Any:
    if key and _SECRET_KEY.fullmatch(key.strip()):
        return "<redacted>"
    if isinstance(value, str):
        return _sanitize_string(value)
    if isinstance(value, dict):
        return {
            str(child_key): _sanitize_value(child_value, str(child_key))
            for child_key, child_value in value.items()
        }
    if isinstance(value, list):
        return [_sanitize_value(item) for item in value]
    return value


def _sanitize_result(result: DatabaseGraphResult) -> DatabaseGraphResult:
    sanitized = _sanitize_value(result.model_dump(mode="json"))
    return DatabaseGraphResult.model_validate(sanitized)


def _resolve_analysis(
    payload: DatabaseGraphAnalyzeRequest,
    request: Request,
):
    store: AnalysisTransferStore = request.app.state.analysis_transfer_store
    auth_user = getattr(request.state, "auth_user", None)
    owner_id = str(auth_user.id) if auth_user is not None else None
    analysis = store.retrieve_snapshot(payload.analysis_id, owner_id)
    if analysis is None:
        if store.snapshot_expired(payload.analysis_id):
            raise HTTPException(
                status_code=status.HTTP_410_GONE,
                detail="The repository analysis snapshot has expired. Run repository analysis again.",
            )
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="The repository analysis snapshot was not found.",
        )

    expected_repository = f"{analysis.owner}/{analysis.name}"
    expected_branch = analysis.coverage.branch or analysis.default_branch
    expected_commit = analysis.coverage.commit_id
    if payload.repository.casefold() != expected_repository.casefold():
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="The analysis ID does not match the requested repository.",
        )
    if payload.branch != expected_branch:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="The analysis ID does not match the requested branch.",
        )
    if expected_commit and payload.commit_sha != expected_commit:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="The analysis ID does not match the requested commit.",
        )
    if payload.commit_sha and payload.commit_sha != expected_commit:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="The analysis ID does not match the requested commit.",
        )
    return analysis


@router.post("/analyze", response_model=DatabaseGraphApiResponse)
def analyze_database_graph(
    payload: DatabaseGraphAnalyzeRequest,
    request: Request,
    response: Response,
) -> DatabaseGraphApiResponse:
    response.headers["Cache-Control"] = "no-store"
    response.headers["Pragma"] = "no-cache"
    analysis = _resolve_analysis(payload, request)
    try:
        result = _sanitize_result(
            DatabaseGraphAnalyzer().analyze_repository(analysis)
        )
    except (ValueError, TypeError, SyntaxError, re.error) as error:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Database Graph analysis failed.",
        ) from error

    graph_store: DatabaseGraphStore = request.app.state.database_graph_store
    try:
        graph_id, _ = graph_store.store(result)
    except DatabaseGraphStoreFullError as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database Graph result storage is unavailable. Try again shortly.",
        ) from error
    return DatabaseGraphApiResponse(database_graph_id=graph_id, result=result)


@router.get("/{database_graph_id}", response_model=DatabaseGraphApiResponse)
def retrieve_database_graph(
    database_graph_id: str,
    request: Request,
    response: Response,
) -> DatabaseGraphApiResponse:
    response.headers["Cache-Control"] = "no-store"
    response.headers["Pragma"] = "no-cache"
    if not database_graph_id or len(database_graph_id) > 100:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="The Database Graph result ID is invalid.",
        )
    graph_store: DatabaseGraphStore = request.app.state.database_graph_store
    result = graph_store.retrieve(database_graph_id)
    if result is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Database Graph result was not found or has expired.",
        )
    return DatabaseGraphApiResponse(
        database_graph_id=database_graph_id,
        result=_sanitize_result(result),
    )
