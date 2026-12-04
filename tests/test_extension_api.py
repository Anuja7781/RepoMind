import pytest
from fastapi.testclient import TestClient

from app import main
from app.routers import analysis as analysis_router
from app.schemas import RepositoryAnalysis
from app.services.analysis_access import AnalysisRateLimiter
from app.services.config import ConfigurationError
from app.services.github_service import (
    GitHubAPIError,
    RepositoryLimitError,
    RepositoryNotFoundError,
)


TEST_ACCESS_KEY = "test-only-" + "x" * 32


def configure_analysis_access(monkeypatch):
    monkeypatch.setenv("REPOMIND_ANALYSIS_ACCESS_KEY", TEST_ACCESS_KEY)
    return {"Authorization": f"Bearer {TEST_ACCESS_KEY}"}


def test_extension_analyze_request_and_response(monkeypatch):
    headers = configure_analysis_access(monkeypatch)
    received_urls = []

    class FakeGitHubService:
        async def analyze_repository(self, repository_url):
            received_urls.append(repository_url)
            return RepositoryAnalysis(
                name="hello-world",
                owner="octocat",
                description="Example",
                default_branch="main",
                stars=12,
                forks=3,
                repository_size=64,
                languages={"Python": 100},
            )

    monkeypatch.setattr(analysis_router, "GitHubService", FakeGitHubService)
    client = TestClient(main.create_app())
    response = client.post(
        "/analyze",
        json={"repository_url": "https://github.com/octocat/hello-world"},
        headers=headers,
    )

    assert response.status_code == 200
    assert received_urls == ["https://github.com/octocat/hello-world"]
    assert response.json()["name"] == "hello-world"
    assert response.json()["owner"] == "octocat"
    assert response.json()["source_files"] == []


def test_extension_analyze_rejects_invalid_repository_url(monkeypatch):
    headers = configure_analysis_access(monkeypatch)
    client = TestClient(main.create_app())

    response = client.post(
        "/analyze",
        json={"repository_url": "https://github.com/octocat"},
        headers=headers,
    )

    assert response.status_code == 422


@pytest.mark.parametrize(
    ("service_error", "expected_status", "expected_detail"),
    [
        (RepositoryNotFoundError(), 404, "GitHub repository not found"),
        (
            RepositoryLimitError("GitHub truncated the repository file tree."),
            413,
            "GitHub truncated the repository file tree.",
        ),
        (GitHubAPIError(), 502, "Unable to retrieve repository information from GitHub"),
        (ConfigurationError("GITHUB_TOKEN is not configured"), 500, "GitHub token is not configured"),
    ],
)
def test_extension_analyze_maps_backend_errors(
    monkeypatch,
    service_error,
    expected_status,
    expected_detail,
):
    headers = configure_analysis_access(monkeypatch)

    class FailingGitHubService:
        async def analyze_repository(self, repository_url):
            raise service_error

    monkeypatch.setattr(analysis_router, "GitHubService", FailingGitHubService)
    client = TestClient(main.create_app())

    response = client.post(
        "/analyze",
        json={"repository_url": "https://github.com/octocat/hello-world"},
        headers=headers,
    )

    assert response.status_code == expected_status
    assert response.json()["detail"] == expected_detail


def test_extension_origin_is_allowed_only_when_configured(monkeypatch):
    configure_analysis_access(monkeypatch)
    extension_origin = "chrome-extension://aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
    monkeypatch.setenv("REPOMIND_CORS_ORIGINS", extension_origin)
    client = TestClient(main.create_app())

    response = client.options(
        "/analyze",
        headers={
            "Origin": extension_origin,
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type,authorization",
        },
    )

    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == extension_origin
    assert "authorization" in response.headers["access-control-allow-headers"].lower()
    assert "access-control-allow-credentials" not in response.headers


def test_analyze_requires_valid_access_key(monkeypatch):
    configure_analysis_access(monkeypatch)
    client = TestClient(main.create_app())
    payload = {"repository_url": "https://github.com/octocat/hello-world"}

    missing = client.post("/analyze", json=payload)
    invalid = client.post(
        "/analyze",
        json=payload,
        headers={"Authorization": "Bearer " + "z" * 40},
    )

    assert missing.status_code == 401
    assert invalid.status_code == 401
    assert "access key" in missing.json()["detail"].lower()
    assert TEST_ACCESS_KEY not in missing.text


def test_analysis_endpoints_require_access_key(monkeypatch):
    configure_analysis_access(monkeypatch)
    client = TestClient(main.create_app())

    ai_response = client.post("/ai/reason", json={})
    report_response = client.post("/report/pdf", json={})

    assert ai_response.status_code == 401
    assert report_response.status_code == 401


def test_missing_server_access_key_fails_closed(monkeypatch):
    import app.services.analysis_access as access_module

    def missing_access_key():
        raise ConfigurationError("access key is missing")

    monkeypatch.setattr(access_module, "get_analysis_access_key", missing_access_key)
    client = TestClient(main.create_app())

    response = client.post(
        "/analyze",
        json={"repository_url": "https://github.com/octocat/hello-world"},
        headers={"Authorization": f"Bearer {TEST_ACCESS_KEY}"},
    )

    assert response.status_code == 503
    assert response.json()["detail"] == "Analysis access is not configured on the backend."


def test_protected_post_body_size_is_limited():
    client = TestClient(main.create_app())

    response = client.post(
        "/analyze",
        content=b"x" * (16 * 1024 + 1),
        headers={"Content-Type": "application/json"},
    )

    assert response.status_code == 413
    assert response.json()["detail"] == "Request body exceeds the endpoint size limit."


def test_impact_context_requests_allow_larger_but_bounded_payloads(monkeypatch):
    headers = configure_analysis_access(monkeypatch)
    client = TestClient(main.create_app())
    within_limit = b'{"analysis":{},"padding":"' + b"x" * (3 * 1024 * 1024) + b'"}'
    over_limit = b'{"analysis":{},"padding":"' + b"x" * (8 * 1024 * 1024) + b'"}'

    accepted = client.post(
        "/impact/entities/list",
        content=within_limit,
        headers={**headers, "Content-Type": "application/json"},
    )
    rejected = client.post(
        "/impact/entities/list",
        content=over_limit,
        headers={**headers, "Content-Type": "application/json"},
    )

    assert accepted.status_code == 422
    assert rejected.status_code == 413
    assert rejected.json()["detail"] == "Request body exceeds the endpoint size limit."


def test_report_pdf_allows_large_analysis_payload_and_enforces_its_limit(monkeypatch):
    headers = configure_analysis_access(monkeypatch)
    client = TestClient(main.create_app())
    within_limit = b'{"analysis":{},"padding":"' + b"x" * (2 * 1024 * 1024) + b'"}'
    over_limit = b'{"analysis":{},"padding":"' + b"x" * (8 * 1024 * 1024) + b'"}'

    accepted = client.post(
        "/report/pdf",
        content=within_limit,
        headers={**headers, "Content-Type": "application/json"},
    )
    rejected = client.post(
        "/report/pdf",
        content=over_limit,
        headers={**headers, "Content-Type": "application/json"},
    )

    assert accepted.status_code == 422
    assert rejected.status_code == 413
    assert rejected.json()["detail"] == "Request body exceeds the endpoint size limit."


def test_analysis_rate_limit_returns_retry_after(monkeypatch):
    configure_analysis_access(monkeypatch)

    class FakeGitHubService:
        async def analyze_repository(self, repository_url):
            return RepositoryAnalysis(
                name="hello-world",
                owner="octocat",
                description="Example",
                default_branch="main",
                stars=12,
                forks=3,
                repository_size=64,
                languages={"Python": 100},
            )

    monkeypatch.setattr(analysis_router, "GitHubService", FakeGitHubService)
    app = main.create_app()
    app.state.analysis_rate_limiter = AnalysisRateLimiter(max_requests=1)
    client = TestClient(app)
    payload = {"repository_url": "https://github.com/octocat/hello-world"}
    headers = {"Authorization": f"Bearer {TEST_ACCESS_KEY}"}

    first = client.post("/analyze", json=payload, headers=headers)
    second = client.post("/analyze", json=payload, headers=headers)

    assert first.status_code == 200
    assert second.status_code == 429
    assert second.headers["retry-after"]


def test_invalid_requests_do_not_consume_valid_request_quota(monkeypatch):
    configure_analysis_access(monkeypatch)

    class FakeGitHubService:
        async def analyze_repository(self, repository_url):
            return RepositoryAnalysis(
                name="hello-world",
                owner="octocat",
                description="Example",
                default_branch="main",
                stars=12,
                forks=3,
                repository_size=64,
                languages={"Python": 100},
            )

    monkeypatch.setattr(analysis_router, "GitHubService", FakeGitHubService)
    app = main.create_app()
    app.state.analysis_rate_limiter = AnalysisRateLimiter(max_requests=1)
    app.state.invalid_analysis_attempt_limiter = AnalysisRateLimiter(max_requests=5)
    client = TestClient(app)
    payload = {"repository_url": "https://github.com/octocat/hello-world"}
    headers = {"Authorization": f"Bearer {TEST_ACCESS_KEY}"}

    missing = client.post("/analyze", json=payload)
    invalid = client.post(
        "/analyze",
        json=payload,
        headers={"Authorization": "Bearer invalid-key"},
    )
    valid = client.post("/analyze", json=payload, headers=headers)

    assert missing.status_code == 401
    assert invalid.status_code == 401
    assert valid.status_code == 200


def test_repeated_invalid_requests_get_temporary_rate_limit(monkeypatch):
    configure_analysis_access(monkeypatch)
    app = main.create_app()
    app.state.invalid_analysis_attempt_limiter = AnalysisRateLimiter(
        max_requests=2,
        window_seconds=60,
    )
    client = TestClient(app)
    payload = {"repository_url": "https://github.com/octocat/hello-world"}
    invalid_headers = {"Authorization": "Bearer invalid-key"}

    first = client.post("/analyze", json=payload, headers=invalid_headers)
    second = client.post("/analyze", json=payload, headers=invalid_headers)
    third = client.post("/analyze", json=payload, headers=invalid_headers)

    assert first.status_code == 401
    assert second.status_code == 401
    assert third.status_code == 429
    assert third.headers["retry-after"]


def test_valid_requests_from_same_ip_share_the_request_quota(monkeypatch):
    configure_analysis_access(monkeypatch)

    class FakeGitHubService:
        async def analyze_repository(self, repository_url):
            return RepositoryAnalysis(
                name="hello-world",
                owner="octocat",
                description="Example",
                default_branch="main",
                stars=12,
                forks=3,
                repository_size=64,
                languages={"Python": 100},
            )

    monkeypatch.setattr(analysis_router, "GitHubService", FakeGitHubService)
    app = main.create_app()
    app.state.analysis_rate_limiter = AnalysisRateLimiter(max_requests=2)
    client = TestClient(app)
    payload = {"repository_url": "https://github.com/octocat/hello-world"}
    headers = {"Authorization": f"Bearer {TEST_ACCESS_KEY}"}

    first = client.post("/analyze", json=payload, headers=headers)
    second = client.post("/analyze", json=payload, headers=headers)
    third = client.post("/analyze", json=payload, headers=headers)

    assert first.status_code == 200
    assert second.status_code == 200
    assert third.status_code == 429
    assert third.headers["retry-after"]


def test_forwarded_headers_do_not_change_request_identity(monkeypatch):
    configure_analysis_access(monkeypatch)

    class FakeGitHubService:
        async def analyze_repository(self, repository_url):
            return RepositoryAnalysis(
                name="hello-world",
                owner="octocat",
                description="Example",
                default_branch="main",
                stars=12,
                forks=3,
                repository_size=64,
                languages={"Python": 100},
            )

    monkeypatch.setattr(analysis_router, "GitHubService", FakeGitHubService)
    app = main.create_app()
    app.state.analysis_rate_limiter = AnalysisRateLimiter(max_requests=1)
    client = TestClient(app)
    payload = {"repository_url": "https://github.com/octocat/hello-world"}
    headers = {
        "Authorization": f"Bearer {TEST_ACCESS_KEY}",
        "X-Forwarded-For": "203.0.113.10",
    }

    first = client.post("/analyze", json=payload, headers=headers)
    headers["X-Forwarded-For"] = "198.51.100.20"
    second = client.post("/analyze", json=payload, headers=headers)

    assert first.status_code == 200
    assert second.status_code == 429
