import math
import secrets
import threading
import time

from fastapi import HTTPException, Request, status

from app.services.config import ConfigurationError, get_analysis_access_key


class AnalysisRateLimiter:
    def __init__(
        self,
        max_requests: int = 10,
        window_seconds: int = 60,
        clock=time.monotonic,
    ) -> None:
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self._clock = clock
        self._lock = threading.Lock()
        self._requests: dict[str, list[float]] = {}

    def retry_after(self, client: str) -> int | None:
        now = self._clock()
        cutoff = now - self.window_seconds
        with self._lock:
            recent = [
                request_time
                for request_time in self._requests.get(client, [])
                if request_time > cutoff
            ]
            if len(recent) >= self.max_requests:
                self._requests[client] = recent
                return max(1, math.ceil(recent[0] + self.window_seconds - now))

            recent.append(now)
            self._requests[client] = recent
            if len(self._requests) > 4096:
                self._requests = {
                    key: requests
                    for key, requests in self._requests.items()
                    if requests and requests[-1] > cutoff
                }
        return None


def get_client_identity(request: Request) -> str:
    client = request.scope.get("client")
    if isinstance(client, (list, tuple)) and client:
        host = client[0]
        if isinstance(host, str) and host.strip():
            return host.strip()
    return "unknown"


def require_analysis_access(request: Request) -> None:
    limiter: AnalysisRateLimiter = request.app.state.analysis_rate_limiter
    invalid_limiter: AnalysisRateLimiter = getattr(
        request.app.state,
        "invalid_analysis_attempt_limiter",
        limiter,
    )
    client = get_client_identity(request)

    try:
        expected_key = get_analysis_access_key()
    except ConfigurationError as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Analysis access is not configured on the backend.",
        ) from error

    authorization = request.headers.get("authorization", "")
    scheme, separator, provided_key = authorization.partition(" ")
    if (
        not separator
        or scheme.lower() != "bearer"
        or not provided_key
        or not secrets.compare_digest(provided_key, expected_key)
    ):
        retry_after = invalid_limiter.retry_after(client)
        if retry_after is not None:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Too many invalid analysis access attempts. Try again shortly.",
                headers={"Retry-After": str(retry_after)},
            )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="A valid RepoMind analysis access key is required.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    retry_after = limiter.retry_after(client)
    if retry_after is not None:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Analysis request rate limit exceeded. Try again shortly.",
            headers={"Retry-After": str(retry_after)},
        )
