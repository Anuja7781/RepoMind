import asyncio
import os
import re
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlsplit

from dotenv import load_dotenv
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.routers.analysis import router as analysis_router
from app.routers.analysis_transfer import router as analysis_transfer_router
from app.routers.architecture_drift import router as architecture_drift_router
from app.routers.database_graph import router as database_graph_router
from app.routers.rag import router as rag_router
from app.routers.impact import router as impact_router
from app.routers.auth import router as auth_router
from app.services.auth import get_authenticated_user, require_csrf
from app.models import User
from app.db import _engine
from app.models import Base
from app.services.analysis_access import AnalysisRateLimiter
from app.services.architecture_drift_store import ArchitectureDriftStore
from app.services.impact_analysis_store import ImpactAnalysisStore
from app.services.analysis_transfer_store import AnalysisTransferStore
from app.services.database_graph_store import DatabaseGraphStore
from app.services.scheduler import ScheduledAnalysisWorker
from app.routers.dashboard import router as dashboard_router
from app.services.request_size_limit import RequestSizeLimitMiddleware

load_dotenv(Path(__file__).resolve().parents[1] / ".env")

DEFAULT_CORS_ORIGINS = [
    "http://localhost:5173",
    "http://localhost:5174",
    "http://127.0.0.1:5173",
    "http://localhost:8443",
    "http://127.0.0.1:8443",
]
EXTENSION_ID_PATTERN = re.compile(r"^[a-p]{32}$")


def get_cors_origins() -> list[str]:
    origins = list(DEFAULT_CORS_ORIGINS)
    configured_origins = os.getenv("REPOMIND_CORS_ORIGINS", "")

    for configured_origin in configured_origins.split(","):
        origin = configured_origin.strip().rstrip("/")
        if not origin:
            continue

        parsed_origin = urlsplit(origin)
        if (
            parsed_origin.scheme not in {"http", "https", "chrome-extension"}
            or not parsed_origin.netloc
            or parsed_origin.username
            or parsed_origin.password
            or parsed_origin.path
            or parsed_origin.query
            or parsed_origin.fragment
            or "*" in origin
        ):
            raise ValueError(f"Invalid CORS origin in REPOMIND_CORS_ORIGINS: {configured_origin!r}")

        if parsed_origin.scheme == "chrome-extension":
            if not EXTENSION_ID_PATTERN.fullmatch(parsed_origin.netloc):
                raise ValueError("Chrome extension CORS origins must contain an exact 32-character extension ID.")
        elif parsed_origin.scheme == "http" and parsed_origin.hostname not in {
            "localhost",
            "127.0.0.1",
            "::1",
        }:
            raise ValueError("Non-loopback HTTP CORS origins are not allowed; use HTTPS.")

        if origin not in origins:
            origins.append(origin)

    return origins


def create_app(
    analysis_transfer_store: AnalysisTransferStore | None = None,
    database_graph_store: DatabaseGraphStore | None = None,
) -> FastAPI:
    transfer_store = analysis_transfer_store or AnalysisTransferStore()
    graph_store = database_graph_store or DatabaseGraphStore()

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        scheduler = ScheduledAnalysisWorker()
        await scheduler.start()
        if _engine is not None:
            try:
                Base.metadata.create_all(_engine)
            except Exception as error:
                raise RuntimeError(
                    "PostgreSQL is unreachable. Verify repomind_db, repomind_app, "
                    "localhost:5432, and REPOMIND_DB_PASSWORD."
                ) from error
        async def cleanup_expired_results() -> None:
            while True:
                await asyncio.sleep(60)
                transfer_store.cleanup_expired()
                graph_store.cleanup_expired()

        cleanup_task = asyncio.create_task(cleanup_expired_results())
        try:
            yield
        finally:
            await scheduler.stop()
            cleanup_task.cancel()
            try:
                await cleanup_task
            except asyncio.CancelledError:
                pass

    application = FastAPI(title="RepoMind AI", lifespan=lifespan)
    application.state.analysis_transfer_store = transfer_store
    application.state.database_graph_store = graph_store
    application.state.architecture_drift_store = ArchitectureDriftStore()
    application.state.impact_analysis_store = ImpactAnalysisStore()
    application.add_middleware(
        CORSMiddleware,
        allow_origins=get_cors_origins(),
        allow_credentials=False,
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=["Content-Type", "Authorization", "X-RepoMind-CSRF"],
    )
    application.state.analysis_rate_limiter = AnalysisRateLimiter()
    application.state.invalid_analysis_attempt_limiter = AnalysisRateLimiter(
        max_requests=5,
        window_seconds=60,
    )
    application.add_middleware(RequestSizeLimitMiddleware)
    application.include_router(analysis_router)
    application.include_router(analysis_transfer_router)
    application.include_router(architecture_drift_router)
    application.include_router(impact_router)
    application.include_router(database_graph_router)
    application.include_router(rag_router)
    application.include_router(auth_router)
    application.include_router(dashboard_router)

    if os.getenv("PYTEST_CURRENT_TEST"):
        def test_authenticated_user():
            return User(
                id=uuid.UUID("00000000-0000-4000-8000-000000000001"),
                name="Test User",
                email="test@example.com",
                password_hash="unused",
                account_status="active",
            )

        application.dependency_overrides[get_authenticated_user] = test_authenticated_user
        application.dependency_overrides[require_csrf] = lambda: None

    @application.get("/")
    def root():
        return {"message": "RepoMind AI backend is running"}

    return application


app = create_app()