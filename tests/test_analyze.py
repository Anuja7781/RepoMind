import base64

import httpx
import pytest

from app.schemas import (
    ASTAnalysis,
    BugRiskFinding,
    ClassAnalysis,
    DependencyAnalysis,
    FunctionAnalysis,
    RepositoryAnalysis,
    SourceFile,
)
from app.services.architecture_analyzer import ArchitectureAnalyzer
from app.services.ast_parser import ASTParser
from app.services.config import ConfigurationError
from app.services.dependency_analyzer import DependencyAnalyzer
from app.services.dependency_graph import build_dependency_graph
from app.services.entity_graph import build_entity_graph
from app.services.github_service import (
    MAX_SOURCE_FILE_BYTES,
    GitHubAPIError,
    GitHubService,
    RepositoryLimitError,
)
from app.services.structural_relationships import build_import_relationships
from app.routers.analysis import (
    build_pdf_report,
    _entry_point_evidence,
    _validate_report_ai_identity,
    _validate_report_analysis_identity,
    _validate_report_result_identity,
)


class MockResponse:
    def __init__(self, status_code: int, payload):
        self.status_code = status_code
        self._payload = payload

    def raise_for_status(self):
        if self.status_code >= 400:
            raise httpx.HTTPStatusError(
                "GitHub request failed",
                request=httpx.Request("GET", "https://example.com"),
                response=httpx.Response(self.status_code, request=httpx.Request("GET", "https://example.com")),
            )

    def json(self):
        return self._payload


class MockClient:
    def __init__(self, headers=None):
        self.calls = []
        self.headers = headers

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False

    async def get(self, url):
        self.calls.append(url)

        if url.endswith("/repos/octocat/hello-world"):
            return MockResponse(
                200,
                {
                    "name": "hello-world",
                    "owner": {"login": "octocat"},
                    "description": "Test repo",
                    "default_branch": "main",
                    "stargazers_count": 42,
                    "forks_count": 7,
                    "size": 128,
                },
            )

        if url.endswith("/repos/octocat/hello-world/languages"):
            return MockResponse(200, {"Python": 100})

        if url.endswith("/repos/octocat/hello-world/branches/main"):
            return MockResponse(
                200,
                {"name": "main", "commit": {"sha": "821c9a01b76e846dd03956a1430cfe1b593159ae"}},
            )

        if url.endswith("/repos/octocat/hello-world/git/trees/main?recursive=1"):
            return MockResponse(
                200,
                {
                    "tree": [
                        {"path": "README.md", "type": "blob", "size": 123},
                        {"path": "src", "type": "tree"},
                        {"path": "src/app.py", "type": "blob", "size": 456},
                        {"path": "src/helpers.py", "type": "blob", "size": 120},
                        {"path": "venv/lib.py", "type": "blob", "size": 120},
                        {"path": "src/logic.js", "type": "blob", "size": 260},
                        {"path": "image.png", "type": "blob", "size": 1000},
                        {"path": "notebook.ipynb", "type": "blob", "size": 500},
                    ]
                },
            )

        if url.endswith("/repos/octocat/hello-world/contents/src%2Fapp.py"):
            content = base64.b64encode(
                b"from src.helpers import greet\nprint(greet('hello'))\n"
            ).decode("utf-8")
            return MockResponse(
                200,
                {"type": "file", "encoding": "base64", "content": content},
            )

        if url.endswith("/repos/octocat/hello-world/contents/src%2Fhelpers.py"):
            content = base64.b64encode(
                b"def greet(value):\n    return value\n"
            ).decode("utf-8")
            return MockResponse(
                200,
                {"type": "file", "encoding": "base64", "content": content},
            )

        if url.endswith("/repos/octocat/hello-world/contents/src%2Flogic.js"):
            content = base64.b64encode(b"console.log('hi');\n").decode("utf-8")
            return MockResponse(
                200,
                {"type": "file", "encoding": "base64", "content": content},
            )

        raise AssertionError(f"Unexpected URL: {url}")


class StaticContentClient:
    def __init__(self, payload):
        self.payload = payload

    async def get(self, _url):
        return MockResponse(200, self.payload)


class MismatchedRepositoryClient(MockClient):
    async def get(self, url):
        if url.endswith("/repos/octocat/hello-world"):
            return MockResponse(
                200,
                {
                    "name": "VitalSense-ContactLess-Health-Monitoring-System",
                    "owner": {"login": "Pragathi-singh"},
                    "description": "Unrequested repository fixture",
                    "default_branch": "main",
                    "stargazers_count": 0,
                    "forks_count": 0,
                    "size": 1,
                },
            )
        return await super().get(url)


class MetadataOnlyClient:
    def __init__(self, owner, name, branch, commit):
        self.owner = owner
        self.name = name
        self.branch = branch
        self.commit = commit

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False

    async def get(self, url):
        base = f"https://api.github.com/repos/{self.owner}/{self.name}"
        if url == base:
            return MockResponse(200, {
                "name": self.name,
                "owner": {"login": self.owner},
                "description": None,
                "default_branch": self.branch,
                "stargazers_count": 0,
                "forks_count": 0,
                "size": 0,
            })
        if url == f"{base}/branches/{self.branch}":
            return MockResponse(200, {"commit": {"sha": self.commit}})
        if url == f"{base}/languages":
            return MockResponse(200, {})
        if url == f"{base}/git/trees/{self.branch}?recursive=1":
            return MockResponse(200, {"tree": []})
        raise AssertionError(f"Unexpected URL: {url}")


@pytest.mark.asyncio
async def test_analyze_repository_includes_structure_and_source_files():
    mock_client = MockClient()

    import app.services.github_service as github_service_module

    github_service_module.get_github_token = lambda: "test-token"
    github_service_module.httpx.AsyncClient = (
        lambda *args, **kwargs: MockClient(headers=kwargs["headers"])
    )

    result = await GitHubService().analyze_repository("https://github.com/octocat/hello-world")
    repeated_analysis = await GitHubService().analyze_repository(
        "https://github.com/octocat/hello-world"
    )

    assert result.name == "hello-world"
    assert result.analysis_id
    assert repeated_analysis.analysis_id
    assert result.analysis_id != repeated_analysis.analysis_id
    assert result.default_branch == "main"
    assert result.normalized_repository_url == "https://github.com/octocat/hello-world"
    assert result.coverage.commit_id == "821c9a01b76e846dd03956a1430cfe1b593159ae"
    assert result.coverage.files_security_scanned == result.security_analysis.files_scanned
    assert result.coverage.files_bug_risk_analyzed == result.bug_risk_analysis.files_analyzed
    assert result.model_dump()["structure"] == [
        {"path": "README.md", "type": "blob", "size": 123},
        {"path": "src", "type": "tree", "size": None},
        {"path": "src/app.py", "type": "blob", "size": 456},
        {"path": "src/helpers.py", "type": "blob", "size": 120},
        {"path": "venv/lib.py", "type": "blob", "size": 120},
        {"path": "src/logic.js", "type": "blob", "size": 260},
        {"path": "image.png", "type": "blob", "size": 1000},
        {"path": "notebook.ipynb", "type": "blob", "size": 500},
    ]
    assert result.model_dump()["source_files"] == [
        {
            "path": "src/app.py",
            "language": "python",
            "content": "from src.helpers import greet\nprint(greet('hello'))\n",
        },
        {
            "path": "src/helpers.py",
            "language": "python",
            "content": "def greet(value):\n    return value\n",
        },
        {"path": "src/logic.js", "language": "javascript", "content": "console.log('hi');\n"},
    ]
    assert result.model_dump()["ast_analysis"] == [
        {
            "path": "src/app.py",
            "language": "python",
            "imports": ["src.helpers.greet"],
            "classes": [],
            "functions": [],
            "function_details": [],
            "class_details": [],
        },
        {
            "path": "src/helpers.py",
            "language": "python",
            "imports": [],
            "classes": [],
            "functions": ["greet"],
            "function_details": [
                {
                    "name": "greet",
                    "path": "src/helpers.py",
                    "line_number": 1,
                    "parameters": ["value"],
                }
            ],
            "class_details": [],
        },
    ]
    assert all(
        "venv/" not in item["path"]
        for item in result.model_dump()["source_files"]
    )
    assert all(
        "venv/" not in item["path"]
        for item in result.model_dump()["ast_analysis"]
    )
    assert result.model_dump()["dependency_analysis"] == [
        {
            "source_file": "src/app.py",
            "target_module": "src.helpers",
        }
    ]
    assert result.model_dump()["dependency_graph"] == {
        "nodes": [
            {
                "id": "src/app.py",
                "label": "src/app.py",
                "node_type": "file",
            },
            {
                "id": "src/helpers.py",
                "label": "src/helpers.py",
                "node_type": "file",
            },
        ],
        "edges": [
            {
                "source": "src/app.py",
                "target": "src/helpers.py",
                "relationship": "depends_on",
            }
        ],
    }
    assert result.model_dump()["entity_graph"] == {
        "nodes": [
            {
                "id": "file:src/app.py",
                "label": "app.py",
                "node_type": "file",
            },
            {
                "id": "module:src.app",
                "label": "src.app",
                "node_type": "module",
            },
            {
                "id": "file:src/helpers.py",
                "label": "helpers.py",
                "node_type": "file",
            },
            {
                "id": "module:src.helpers",
                "label": "src.helpers",
                "node_type": "module",
            },
            {
                "id": "function:src/helpers.py:greet:1",
                "label": "greet",
                "node_type": "function",
            },
        ],
        "edges": [
            {
                "source": "file:src/app.py",
                "target": "module:src.app",
                "relationship": "contains",
            },
            {
                "source": "file:src/helpers.py",
                "target": "module:src.helpers",
                "relationship": "contains",
            },
            {
                "source": "module:src.helpers",
                "target": "function:src/helpers.py:greet:1",
                "relationship": "defines",
            },
            {
                "source": "module:src.app",
                "target": "module:src.helpers",
                "relationship": "imports",
            },
        ],
    }
    architecture = result.architecture_analysis
    assert [(component.name, component.files) for component in architecture.components] == [
        ("Application", ["src/app.py"]),
        ("Package", ["src/helpers.py", "src/logic.js"]),
    ]
    assert architecture.architecture_pattern == "Python package"
    assert architecture.entry_point == "src/app.py"
    assert architecture.primary_language == "python"
    assert len(architecture.relationships) == 2
    assert {(item.relationship_type, item.source_component, item.target_component) for item in architecture.relationships} == {
        ("imports", "Application", "Package"),
        ("calls", "Application", "Package"),
    }
    assert all(item.supporting_files == ["src/app.py"] for item in architecture.relationships)
    assert mock_client.headers is None


@pytest.mark.asyncio
async def test_truncated_github_tree_uses_contents_fallback(monkeypatch):
    import app.services.github_service as github_service_module

    class TruncatedTreeClient(MockClient):
        async def get(self, url):
            if url.endswith("/git/trees/main?recursive=1"):
                return MockResponse(200, {"tree": [], "truncated": True})
            if url.endswith("/contents"):
                return MockResponse(200, [{"path": "src", "type": "dir"}])
            if url.endswith("/contents/src"):
                return MockResponse(
                    200,
                    [
                        {"path": "src/app.py", "type": "file", "size": 456},
                        {"path": "src/helpers.py", "type": "file", "size": 120},
                    ],
                )
            return await super().get(url)

    monkeypatch.setattr(github_service_module, "get_github_token", lambda: "test-token")
    monkeypatch.setattr(
        github_service_module.httpx,
        "AsyncClient",
        lambda *args, **kwargs: TruncatedTreeClient(),
    )

    result = await GitHubService().analyze_repository(
        "https://github.com/octocat/hello-world"
    )
    assert result.coverage.status == "partially_complete"
    assert result.coverage.files_discovered >= 2
    assert any("truncated" in limitation.lower() for limitation in result.coverage.limitations)


@pytest.mark.asyncio
async def test_unexpected_github_repository_payload_is_a_controlled_error(monkeypatch):
    import app.services.github_service as github_service_module

    class InvalidRepositoryClient(MockClient):
        async def get(self, url):
            if url.endswith("/repos/octocat/hello-world"):
                return MockResponse(200, [])
            return await super().get(url)

    monkeypatch.setattr(github_service_module, "get_github_token", lambda: "test-token")
    monkeypatch.setattr(
        github_service_module.httpx,
        "AsyncClient",
        lambda *args, **kwargs: InvalidRepositoryClient(),
    )

    with pytest.raises(GitHubAPIError, match="invalid repository response"):
        await GitHubService().analyze_repository(
            "https://github.com/octocat/hello-world"
        )


@pytest.mark.asyncio
async def test_downloaded_source_size_is_checked_when_github_size_is_underreported():
    service = GitHubService()
    payload = {
        "type": "file",
        "encoding": "base64",
        "content": base64.b64encode(b"x" * (MAX_SOURCE_FILE_BYTES + 1)).decode(),
    }

    files = await service._fetch_source_files(
        StaticContentClient(payload),
        "https://api.github.com/repos/octocat/hello-world",
        [{"path": "src/large.py", "type": "blob", "size": 1}],
    )

    assert files == []
    assert service.source_skip_reasons == {"file_too_large": 1}


@pytest.mark.asyncio
async def test_runtime_config_files_are_retrieved_separately_from_source_coverage():
    service = GitHubService()
    payload = {
        "type": "file",
        "encoding": "base64",
        "content": base64.b64encode(
            b"python -m uvicorn api:app --port 8000\n"
        ).decode(),
    }

    files = await service._fetch_runtime_config_files(
        StaticContentClient(payload),
        "https://api.github.com/repos/octocat/hello-world",
        [{"path": "start.bat", "type": "blob", "size": 40}],
    )

    assert files == [
        SourceFile(
            path="start.bat",
            language="configuration",
            content="python -m uvicorn api:app --port 8000\n",
        )
    ]
    assert service.eligible_source_files == 0
    assert service.source_skip_reasons == {}


@pytest.mark.asyncio
async def test_multiple_source_files_are_not_silently_total_limited():
    service = GitHubService()
    payload = {
        "type": "file",
        "encoding": "base64",
        "content": base64.b64encode(b"x" * 180_000).decode(),
    }

    files = await service._fetch_source_files(
        StaticContentClient(payload),
        "https://api.github.com/repos/octocat/hello-world",
        [
            {"path": "src/first.py", "type": "blob", "size": 1},
            {"path": "src/second.py", "type": "blob", "size": 1},
        ],
    )

    assert len(files) == 2
    assert all(len(item.content.encode("utf-8")) == 180_000 for item in files)
    assert service.source_skip_reasons == {}
    assert service._analysis_warnings() == []


@pytest.mark.asyncio
async def test_many_source_files_are_fetched_without_an_arbitrary_count_limit():
    service = GitHubService()
    files = await service._fetch_source_files(
        StaticContentClient({
            "type": "file",
            "encoding": "base64",
            "content": base64.b64encode(b"x").decode(),
        }),
        "https://api.github.com/repos/octocat/hello-world",
        [
            {"path": f"src/file_{index}.py", "type": "blob", "size": 1}
            for index in range(51)
        ],
    )

    assert len(files) == 51
    assert service.source_skip_reasons == {}
    assert service._analysis_warnings() == []


@pytest.mark.asyncio
async def test_malformed_content_payload_is_skipped_safely():
    service = GitHubService()
    files = await service._fetch_source_files(
        StaticContentClient({"type": "file", "encoding": "base64", "content": []}),
        "https://api.github.com/repos/octocat/hello-world",
        [{"path": "src/broken.py", "type": "blob", "size": 1}],
    )

    assert files == []
    assert service.source_skip_reasons == {"unsupported_encoding": 1}


def test_unexpected_tree_entries_are_rejected_safely():
    with pytest.raises(GitHubAPIError, match="invalid repository tree entry"):
        GitHubService._validate_tree_payload({"tree": [None], "truncated": False})


def test_ast_parser_extracts_python_symbols_and_handles_invalid_syntax():
    parser = ASTParser()

    analysis = parser.analyze_source_file(
        SourceFile(
            path="app.py",
            language="python",
            content=(
                "import fastapi\n"
                "from app.routers import analysis\n"
                "class Service:\n"
                "    async def run(self):\n"
                "        pass\n"
                "def root():\n"
                "    pass\n"
            ),
        )
    )

    assert analysis is not None
    assert analysis.imports == ["fastapi", "app.routers.analysis"]
    assert analysis.classes == ["Service"]
    assert set(analysis.functions) == {"run", "root"}
    assert [function.model_dump() for function in analysis.function_details] == [
        {
            "name": "root",
            "path": "app.py",
            "line_number": 6,
            "parameters": [],
        }
    ]
    assert [class_analysis.model_dump() for class_analysis in analysis.class_details] == [
        {
            "name": "Service",
            "path": "app.py",
            "line_number": 3,
            "methods": [
                {
                    "name": "run",
                    "path": "app.py",
                    "line_number": 4,
                    "parameters": ["self"],
                }
            ],
        }
    ]

    invalid_analysis = parser.analyze_source_file(
        SourceFile(path="broken.py", language="python", content="def broken(:\n")
    )

    assert invalid_analysis is not None
    assert invalid_analysis.model_dump() == {
        "path": "broken.py",
        "language": "python",
        "imports": [],
        "classes": [],
        "functions": [],
        "function_details": [],
        "class_details": [],
    }


@pytest.mark.asyncio
async def test_different_repository_urls_produce_distinct_analysis_contexts(monkeypatch):
    import app.services.github_service as github_service_module

    clients = iter([
        MetadataOnlyClient("owner-one", "repo-one", "main", "a" * 40),
        MetadataOnlyClient("owner-two", "repo-two", "stable", "b" * 40),
    ])
    monkeypatch.setattr(github_service_module, "get_github_token", lambda: "test-token")
    monkeypatch.setattr(
        github_service_module.httpx,
        "AsyncClient",
        lambda *args, **kwargs: next(clients),
    )

    first = await GitHubService().analyze_repository(
        "https://github.com/owner-one/repo-one"
    )
    second = await GitHubService().analyze_repository(
        "https://github.com/owner-two/repo-two"
    )

    assert first.analysis_id != second.analysis_id
    assert first.normalized_repository_url == "https://github.com/owner-one/repo-one"
    assert second.normalized_repository_url == "https://github.com/owner-two/repo-two"
    assert (first.coverage.repository, first.coverage.branch, first.coverage.commit_id) == (
        "owner-one/repo-one",
        "main",
        "a" * 40,
    )
    assert (second.coverage.repository, second.coverage.branch, second.coverage.commit_id) == (
        "owner-two/repo-two",
        "stable",
        "b" * 40,
    )


@pytest.mark.asyncio
async def test_analysis_rejects_github_metadata_for_a_different_repository(monkeypatch):
    import app.services.github_service as github_service_module

    monkeypatch.setattr(github_service_module, "get_github_token", lambda: "test-token")
    monkeypatch.setattr(
        github_service_module.httpx,
        "AsyncClient",
        lambda *args, **kwargs: MismatchedRepositoryClient(headers=kwargs["headers"]),
    )

    with pytest.raises(GitHubAPIError, match="did not match the requested repository"):
        await GitHubService().analyze_repository("https://github.com/octocat/hello-world")


def test_pdf_report_requires_a_consistent_repository_analysis_identity():
    from app.schemas import RepositoryAnalysis

    analysis = RepositoryAnalysis(
        analysis_id="run-a",
        normalized_repository_url="https://github.com/octocat/hello-world",
        name="hello-world",
        owner="octocat",
        description=None,
        default_branch="main",
        stars=0,
        forks=0,
        repository_size=1,
        languages={},
    )
    analysis.coverage.repository = "octocat/hello-world"
    analysis.coverage.branch = "main"

    _validate_report_analysis_identity(analysis)

    analysis.normalized_repository_url = "https://github.com/other/repository"
    with pytest.raises(ValueError, match="identity is missing or inconsistent"):
        _validate_report_analysis_identity(analysis)


def _report_analysis():
    analysis = RepositoryAnalysis(
        analysis_id="analysis-report-1",
        normalized_repository_url="https://github.com/owner/target",
        name="target",
        owner="owner",
        description="A repository used to verify snapshot-bound reporting.",
        default_branch="main",
        stars=2,
        forks=1,
        repository_size=42,
        languages={"Python": 1200},
    )
    analysis.coverage.repository = "owner/target"
    analysis.coverage.branch = "feature"
    analysis.coverage.commit_id = "commit-report-1"
    analysis.coverage.analyzed_at = "2026-03-10T12:00:00+00:00"
    return analysis


def _report_impact():
    return {
        "impact_id": "impact-run-1",
        "created_at": "2026-03-10T12:05:00+00:00",
        "source_analysis_id": "analysis-report-1",
        "source_commit_id": "commit-report-1",
        "repository": "owner/target@feature",
        "selected_entity": {
            "name": "main.py",
            "entity_type": "file",
            "file_path": "main.py",
        },
        "change_type": "delete",
        "direct_impact": [
            {
                "entity_name": "benchmark",
                "entity_type": "function",
                "source_file": "benchmark.py",
                "explanation": "Imports the command-line entry point.",
            },
        ],
        "transitive_impact": [],
        "potentially_affected_tests": ["tests/test_benchmark.py"],
        "affected_components": ["CLI"],
        "recommendations": ["Update the benchmark invocation."],
        "risk": {
            "score": 37,
            "level": "medium",
            "confidence": "high",
            "breakdown": {"direct_entities": 1, "entry_point_significance": 12},
            "limitations": ["External consumers were not analyzed."],
        },
        "coverage": {"limitations": []},
        "simulation_graph": {
            "original_entity_count": 8,
            "simulated_entity_count": 7,
            "original_relationship_count": 9,
            "simulated_relationship_count": 7,
            "removed_relationships": [
                {
                    "relationship_type": "imports",
                    "source_entity": "benchmark",
                    "target_entity": "main.py",
                    "source_file": "benchmark.py",
                    "evidence": ["benchmark.py imports main.py"],
                },
            ],
            "changed_relationships": [],
            "newly_unresolved_references": [],
        },
    }


def test_report_results_must_match_repository_branch_commit_and_run_identity():
    analysis = _report_analysis()
    _validate_report_analysis_identity(analysis)
    impact = _report_impact()
    _validate_report_result_identity("change_impact", impact, analysis)

    for field, value in [
        ("source_analysis_id", "analysis-old"),
        ("source_commit_id", "commit-old"),
        ("repository", "owner/other@feature"),
        ("repository", "owner/target@main"),
        ("impact_id", ""),
        ("created_at", ""),
    ]:
        stale = {**impact, field: value}
        with pytest.raises(ValueError):
            _validate_report_result_identity("change_impact", stale, analysis)

    drift = {
        "analysis_id": "drift-run-1",
        "source_analysis_id": "analysis-report-1",
        "source_commit_id": "commit-report-1",
        "repository": "owner/target@feature",
        "baseline_id": None,
    }
    _validate_report_result_identity("architecture_drift", drift, analysis)
    with pytest.raises(ValueError, match="run ID"):
        _validate_report_result_identity(
            "architecture_drift",
            {**drift, "analysis_id": ""},
            analysis,
        )


def test_completed_ai_result_must_match_the_active_analysis_snapshot():
    analysis = _report_analysis()
    ai_result = {
        "status": "completed",
        "source_analysis_id": "analysis-report-1",
        "source_commit_id": "commit-report-1",
        "repository": "owner/target",
        "branch": "feature",
    }
    _validate_report_ai_identity(ai_result, analysis)

    with pytest.raises(ValueError, match="active analysis snapshot"):
        _validate_report_ai_identity(
            {**ai_result, "source_analysis_id": "analysis-old"},
            analysis,
        )


def test_report_endpoint_rejects_stale_results_and_generates_snapshot_pdf(monkeypatch):
    from fastapi.testclient import TestClient
    from app.main import create_app

    access_key = "test-report-access-key-" + "x" * 24
    monkeypatch.setenv("REPOMIND_ANALYSIS_ACCESS_KEY", access_key)
    analysis = _report_analysis()
    headers = {"Authorization": f"Bearer {access_key}"}
    client = TestClient(create_app())

    valid = client.post(
        "/report/pdf",
        json={"analysis": analysis.model_dump(mode="json")},
        headers=headers,
    )
    stale = client.post(
        "/report/pdf",
        json={
            "analysis": analysis.model_dump(mode="json"),
            "change_impact": {
                **_report_impact(),
                "source_commit_id": "an-earlier-commit",
            },
        },
        headers=headers,
    )

    assert valid.status_code == 200
    assert valid.headers["content-type"] == "application/pdf"
    assert valid.content.startswith(b"%PDF")
    assert stale.status_code == 422
    assert "active analysis ID and commit" in stale.json()["detail"]


def test_pdf_report_is_snapshot_bound_readable_and_does_not_render_json():
    pytest.importorskip("pypdf")
    from io import BytesIO
    from pypdf import PdfReader

    analysis = _report_analysis()
    analysis.source_files = [
        SourceFile(
            path="main.py",
            language="python",
            content=(
                "import argparse\n"
                "def run_benchmark():\n"
                "    return None\n"
                "if __name__ == '__main__':\n"
                "    run_benchmark()\n"
                "# benchmark command-line entry point\n"
            ),
        ),
    ]
    analysis.bug_risk_analysis.files_analyzed = 6
    analysis.bug_risk_analysis.findings = [
        BugRiskFinding(
            path=f"src/ranked-{rank}.py",
            score=100 - (rank * 10),
            level="high" if rank <= 2 else "medium",
            factors=["High dependency coupling", "Low documentation coverage"],
            explanation=f"Static evidence for ranked file {rank}.",
            confidence="medium",
        )
        for rank in range(1, 7)
    ]
    ai_result = {
        "status": "completed",
        "executive_summary": "A command\u2011line benchmark project.",
        "repository_summary": "A duplicate repository summary that is intentionally omitted.",
        "purpose": "Optimize context selection.",
        "bug_risk_summary": '{"items":[{"path":"stale-file.py"}]}',
        "documentation_summary": '{"readme_available":true,"coverage":0}',
    }
    pdf_bytes = build_pdf_report(
        analysis,
        ai_result,
        architecture_drift=None,
        change_impact=_report_impact(),
    )
    text = "\n".join(
        page.extract_text() or ""
        for page in PdfReader(BytesIO(pdf_bytes)).pages
    )

    for heading in [
        "1. Executive Summary",
        "2. Repository Overview",
        "3. Architecture",
        "4. Architecture Drift",
        "5. Change Impact",
        "6. Security",
        "7. Bug Risk",
        "8. Repository Metrics",
        "9. Documentation",
        "10. Recommendations",
        "11. Methodology and Limitations",
        "Appendix A. Remaining Bug-Risk Files",
    ]:
        assert heading in text
    assert "analysis-report-1" in text
    assert "commit-report-1" in text
    assert "owner/target" in text
    assert "impact-run-1" in text
    assert "benchmark script" in text
    assert "GitHub-reported repository size" in text
    assert "not the sum of source-file bytes" in text
    assert "1 direct and 0 transitive" in text
    assert "External consumers were not assessed." in text
    assert "stale-file.py" not in text
    assert '{"items"' not in text
    assert "command-line benchmark project" in text
    assert "\u25a0" not in text
    assert text.index("src/ranked-1.py") < text.index("src/ranked-5.py")
    assert text.index("Appendix A. Remaining Bug-Risk Files") < text.index("src/ranked-6.py")


def test_entry_point_evidence_does_not_promote_guards_to_cli_entry_points():
    analysis = _report_analysis()
    analysis.source_files = [
        SourceFile(
            path="test_system.py",
            language="python",
            content="import unittest\nif __name__ == '__main__': unittest.main()\n",
        ),
        SourceFile(
            path="backend/app/main.py",
            language="python",
            content="from fastapi import FastAPI\napp = FastAPI()\n",
        ),
    ]

    evidence = _entry_point_evidence(analysis)

    assert any("backend/app/main.py defines a FastAPI web application object" in item for item in evidence)
    assert any("1 additional source file has a __main__ guard" in item for item in evidence)
    assert all("command-line entry point" not in item for item in evidence)


def test_pdf_keeps_unavailable_sections_and_security_skips_with_their_summaries():
    pytest.importorskip("pypdf")
    from io import BytesIO
    from pypdf import PdfReader

    analysis = _report_analysis()
    analysis.security_analysis.files_scanned = 10
    analysis.security_analysis.files_skipped = 2
    analysis.security_analysis.skipped_reasons = {"html": 1, "css": 1}
    pdf = build_pdf_report(analysis)
    pages = [
        page.extract_text() or ""
        for page in PdfReader(BytesIO(pdf)).pages
    ]

    assert any("4. Architecture Drift" in page and "5. Change Impact" in page for page in pages)
    assert any(
        "6. Security" in page
        and "Skipped files: 2. Reasons: html: 1, css: 1." in " ".join(page.split())
        for page in pages
    )


def test_dependency_analyzer_resolves_internal_modules_only():
    dependencies = DependencyAnalyzer().analyze(
        [
            ASTAnalysis(
                path="app/main.py",
                language="python",
                imports=["fastapi", "app.routers.analysis", "numpy"],
            ),
            ASTAnalysis(
                path="app/routers/analysis.py",
                language="python",
                imports=["app.services.github_service", "missing.module"],
            ),
            ASTAnalysis(
                path="app/services/github_service.py",
                language="python",
            ),
        ]
    )

    assert [dependency.model_dump() for dependency in dependencies] == [
        {
            "source_file": "app/main.py",
            "target_module": "app.routers.analysis",
        },
        {
            "source_file": "app/routers/analysis.py",
            "target_module": "app.services.github_service",
        },
    ]


def test_dependency_graph_creates_source_and_target_nodes():
    graph = build_dependency_graph(
        [
            DependencyAnalysis(
                source_file="app/main.py",
                target_module="app.services.users",
            )
        ],
        [
            ASTAnalysis(path="app/main.py", language="python"),
            ASTAnalysis(path="app/services/users.py", language="python"),
        ],
    )

    assert [node.model_dump() for node in graph.nodes] == [
        {
            "id": "app/main.py",
            "label": "app/main.py",
            "node_type": "file",
        },
        {
            "id": "app/services/users.py",
            "label": "app/services/users.py",
            "node_type": "file",
        },
    ]


def test_dependency_graph_creates_depends_on_edges():
    graph = build_dependency_graph(
        [
            DependencyAnalysis(
                source_file="app/main.py",
                target_module="app.services.users",
            )
        ],
        [
            ASTAnalysis(path="app/main.py", language="python"),
            ASTAnalysis(path="app/services/users.py", language="python"),
        ],
    )

    assert [edge.model_dump() for edge in graph.edges] == [
        {
            "source": "app/main.py",
                "target": "app/services/users.py",
            "relationship": "depends_on",
        }
    ]


def test_dependency_graph_prevents_duplicate_nodes_and_edges():
    dependency = DependencyAnalysis(
        source_file="app/main.py",
        target_module="app.services.users",
    )

    graph = build_dependency_graph(
        [dependency, dependency],
        [
            ASTAnalysis(path="app/main.py", language="python"),
            ASTAnalysis(path="app/services/users.py", language="python"),
        ],
    )

    assert len(graph.nodes) == 2
    assert len(graph.edges) == 1


def test_entity_graph_extracts_files_modules_functions_classes_and_methods():
    graph = build_entity_graph(
        [
            ASTAnalysis(
                path="app/services/users.py",
                language="python",
                function_details=[
                    FunctionAnalysis(
                        name="build_user",
                        path="app/services/users.py",
                        line_number=8,
                    )
                ],
                class_details=[
                    ClassAnalysis(
                        name="UserService",
                        path="app/services/users.py",
                        line_number=12,
                        methods=[
                            FunctionAnalysis(
                                name="get_user",
                                path="app/services/users.py",
                                line_number=13,
                            )
                        ],
                    )
                ],
            )
        ]
    )

    assert [node.model_dump() for node in graph.nodes] == [
        {
            "id": "file:app/services/users.py",
            "label": "users.py",
            "node_type": "file",
        },
        {
            "id": "module:app.services.users",
            "label": "app.services.users",
            "node_type": "module",
        },
        {
            "id": "function:app/services/users.py:build_user:8",
            "label": "build_user",
            "node_type": "function",
        },
        {
            "id": "class:app/services/users.py:UserService:12",
            "label": "UserService",
            "node_type": "class",
        },
        {
            "id": "method:app/services/users.py:UserService.get_user:13",
            "label": "get_user",
            "node_type": "method",
        },
    ]
    assert [edge.model_dump() for edge in graph.edges] == [
        {
            "source": "file:app/services/users.py",
            "target": "module:app.services.users",
            "relationship": "contains",
        },
        {
            "source": "module:app.services.users",
            "target": "function:app/services/users.py:build_user:8",
            "relationship": "defines",
        },
        {
            "source": "module:app.services.users",
            "target": "class:app/services/users.py:UserService:12",
            "relationship": "defines",
        },
        {
            "source": "class:app/services/users.py:UserService:12",
            "target": "method:app/services/users.py:UserService.get_user:13",
            "relationship": "has_method",
        },
    ]


def test_entity_graph_handles_init_modules_and_duplicate_entities():
    analysis = ASTAnalysis(
        path="backend/app/services/__init__.py",
        language="python",
        function_details=[
            FunctionAnalysis(
                name="configure",
                path="backend/app/services/__init__.py",
                line_number=2,
            )
        ],
    )

    graph = build_entity_graph([analysis, analysis])

    assert [node.id for node in graph.nodes] == [
        "file:backend/app/services/__init__.py",
        "module:backend.app.services",
        "function:backend/app/services/__init__.py:configure:2",
    ]
    assert len(graph.edges) == 2


def test_structural_relationships_resolve_prefixed_paths_and_deduplicate_edges():
    ast_analysis = [
        ASTAnalysis(
            path="backend/app/main.py",
            language="python",
            imports=["app.services.github_service"],
        ),
        ASTAnalysis(
            path="backend/app/services/github_service.py",
            language="python",
        ),
    ]
    dependencies = [
        DependencyAnalysis(
            source_file="backend/app/main.py",
            target_module="app.services.github_service",
        ),
        DependencyAnalysis(
            source_file="backend/app/main.py",
            target_module="app.services.github_service",
        ),
    ]

    assert [edge.model_dump() for edge in build_import_relationships(ast_analysis, dependencies)] == [
        {
            "source": "module:backend.app.main",
            "target": "module:backend.app.services.github_service",
            "relationship": "imports",
        }
    ]


def test_structural_relationships_skip_external_unresolved_and_ambiguous_imports():
    ast_analysis = [
        ASTAnalysis(
            path="app/main.py",
            language="python",
            imports=["os", "httpx", "missing.module", "app.services.users"],
        ),
        ASTAnalysis(path="app/services/users.py", language="python"),
        ASTAnalysis(path="backend/app/services/users.py", language="python"),
    ]
    dependencies = [
        DependencyAnalysis(source_file="app/main.py", target_module="os"),
        DependencyAnalysis(source_file="app/main.py", target_module="httpx"),
        DependencyAnalysis(
            source_file="app/main.py", target_module="missing.module"
        ),
        DependencyAnalysis(
            source_file="app/main.py", target_module="app.services.users"
        ),
    ]

    assert build_import_relationships(ast_analysis, dependencies) == []


def test_structural_relationships_resolve_relative_and_init_modules():
    ast_analysis = [
        ASTAnalysis(
            path="backend/app/routers/analysis.py",
            language="python",
            imports=["..services", ".helpers"],
        ),
        ASTAnalysis(path="backend/app/services/__init__.py", language="python"),
        ASTAnalysis(path="backend/app/routers/helpers.py", language="python"),
    ]
    dependencies = [
        DependencyAnalysis(
            source_file="backend/app/routers/analysis.py",
            target_module="app.services",
        ),
        DependencyAnalysis(
            source_file="backend/app/routers/analysis.py",
            target_module="app.routers.helpers",
        ),
    ]

    assert [edge.model_dump() for edge in build_import_relationships(ast_analysis, dependencies)] == [
        {
            "source": "module:backend.app.routers.analysis",
            "target": "module:backend.app.services",
            "relationship": "imports",
        },
        {
            "source": "module:backend.app.routers.analysis",
            "target": "module:backend.app.routers.helpers",
            "relationship": "imports",
        },
    ]


def test_entity_graph_preserves_has_method_relationship_with_imports():
    graph = build_entity_graph(
        [
            ASTAnalysis(
                path="app/main.py",
                language="python",
                class_details=[
                    ClassAnalysis(
                        name="Service",
                        path="app/main.py",
                        line_number=1,
                        methods=[
                            FunctionAnalysis(
                                name="run",
                                path="app/main.py",
                                line_number=2,
                            )
                        ],
                    )
                ],
            ),
            ASTAnalysis(path="app/helpers.py", language="python"),
        ],
        [
            DependencyAnalysis(
                source_file="app/main.py",
                target_module="app.helpers",
            )
        ],
    )

    assert {
        "source": "class:app/main.py:Service:1",
        "target": "method:app/main.py:Service.run:2",
        "relationship": "has_method",
    } in [edge.model_dump() for edge in graph.edges]


def test_entity_graph_resolves_function_method_and_inheritance_relationships():
    parser = ASTParser()
    analyses = [
        parser.analyze_source_file(
            SourceFile(
                path="backend/app/main.py",
                language="python",
                content=(
                    "from app.helpers import helper as imported_helper\n"
                    "from app.base import Base\n"
                    "import app.helpers as helpers\n"
                    "def caller():\n"
                    "    imported_helper()\n"
                    "    helpers.helper()\n"
                    "class Child(Base):\n"
                    "    def run(self):\n"
                    "        self.validate()\n"
                    "        imported_helper()\n"
                    "    def validate(self):\n"
                    "        pass\n"
                ),
            )
        ),
        parser.analyze_source_file(
            SourceFile(
                path="backend/app/helpers.py",
                language="python",
                content="def helper():\n    pass\n",
            )
        ),
        parser.analyze_source_file(
            SourceFile(
                path="backend/app/base.py",
                language="python",
                content="class Base:\n    pass\n",
            )
        ),
    ]
    ast_analysis = [analysis for analysis in analyses if analysis is not None]
    dependencies = DependencyAnalyzer().analyze(ast_analysis)
    graph = build_entity_graph(ast_analysis, dependencies)

    assert [edge.model_dump() for edge in graph.edges if edge.relationship == "calls"] == [
        {
            "source": "function:backend/app/main.py:caller:4",
            "target": "function:backend/app/helpers.py:helper:1",
            "relationship": "calls",
        },
        {
            "source": "method:backend/app/main.py:Child.run:8",
            "target": "method:backend/app/main.py:Child.validate:11",
            "relationship": "calls",
        },
        {
            "source": "method:backend/app/main.py:Child.run:8",
            "target": "function:backend/app/helpers.py:helper:1",
            "relationship": "calls",
        },
    ]
    assert {
        "source": "class:backend/app/main.py:Child:7",
        "target": "class:backend/app/base.py:Base:1",
        "relationship": "inherits",
    } in [edge.model_dump() for edge in graph.edges]


def test_code_relationships_resolve_relative_imported_symbols():
    parser = ASTParser()
    ast_analysis = [
        parser.analyze_source_file(
            SourceFile(
                path="backend/app/routers/analysis.py",
                language="python",
                content=(
                    "from ..helpers import helper\n"
                    "from ..base import Base\n"
                    "def caller():\n"
                    "    helper()\n"
                    "class Child(Base):\n"
                    "    pass\n"
                ),
            )
        ),
        parser.analyze_source_file(
            SourceFile(
                path="backend/app/helpers.py",
                language="python",
                content="def helper():\n    pass\n",
            )
        ),
        parser.analyze_source_file(
            SourceFile(
                path="backend/app/base.py",
                language="python",
                content="class Base:\n    pass\n",
            )
        ),
    ]
    analyses = [analysis for analysis in ast_analysis if analysis is not None]
    dependencies = DependencyAnalyzer().analyze(analyses)
    graph = build_entity_graph(analyses, dependencies)

    assert {
        "source": "function:backend/app/routers/analysis.py:caller:3",
        "target": "function:backend/app/helpers.py:helper:1",
        "relationship": "calls",
    } in [edge.model_dump() for edge in graph.edges]
    assert {
        "source": "class:backend/app/routers/analysis.py:Child:5",
        "target": "class:backend/app/base.py:Base:1",
        "relationship": "inherits",
    } in [edge.model_dump() for edge in graph.edges]


def test_ast_parser_keeps_phase_three_metadata_out_of_api_fields():
    analysis = ASTParser().analyze_source_file(
        SourceFile(
            path="app.py",
            language="python",
            content="def caller():\n    print('external')\n",
        )
    )

    assert analysis is not None
    assert analysis.model_dump() == {
        "path": "app.py",
        "language": "python",
        "imports": [],
        "classes": [],
        "functions": ["caller"],
        "function_details": [
            {
                "name": "caller",
                "path": "app.py",
                "line_number": 1,
                "parameters": [],
            }
        ],
        "class_details": [],
    }
    assert analysis.function_details[0].call_references[0].expression == "print"


def test_code_relationships_skip_external_dynamic_and_ambiguous_references():
    parser = ASTParser()
    ast_analysis = [
        parser.analyze_source_file(
            SourceFile(
                path="app/main.py",
                language="python",
                content=(
                    "def caller():\n"
                    "    print('external')\n"
                    "    getattr(target, 'run')()\n"
                    "    helper()\n"
                    "class Child(ExternalBase):\n"
                    "    pass\n"
                ),
            )
        ),
        parser.analyze_source_file(
            SourceFile(
                path="one/helpers.py",
                language="python",
                content="def helper():\n    pass\n",
            )
        ),
        parser.analyze_source_file(
            SourceFile(
                path="two/helpers.py",
                language="python",
                content="def helper():\n    pass\n",
            )
        ),
    ]
    analyses = [analysis for analysis in ast_analysis if analysis is not None]
    graph = build_entity_graph(analyses, [])

    assert [edge for edge in graph.edges if edge.relationship in {"calls", "inherits"}] == []


def test_code_relationships_deduplicate_recursive_calls_and_support_multiple_bases():
    parser = ASTParser()
    analysis = parser.analyze_source_file(
        SourceFile(
            path="app/models.py",
            language="python",
            content=(
                "class First:\n"
                "    pass\n"
                "class Second:\n"
                "    pass\n"
                "class Child(First, Second):\n"
                "    def run(self):\n"
                "        self.run()\n"
                "        self.run()\n"
            ),
        )
    )

    assert analysis is not None
    graph = build_entity_graph([analysis], [])
    code_edges = [
        edge.model_dump()
        for edge in graph.edges
        if edge.relationship in {"calls", "inherits"}
    ]

    assert code_edges == [
        {
            "source": "class:app/models.py:Child:5",
            "target": "class:app/models.py:First:1",
            "relationship": "inherits",
        },
        {
            "source": "class:app/models.py:Child:5",
            "target": "class:app/models.py:Second:3",
            "relationship": "inherits",
        },
        {
            "source": "method:app/models.py:Child.run:6",
            "target": "method:app/models.py:Child.run:6",
            "relationship": "calls",
        },
    ]


def test_dependency_analyzer_resolves_modules_inside_backend():
    dependencies = DependencyAnalyzer().analyze(
        [
            ASTAnalysis(
                path="backend/app/main.py",
                language="python",
                imports=[
                    "app.routers.analysis",
                    "app.services.github_service",
                    "httpx",
                ],
            ),
            ASTAnalysis(
                path="backend/app/routers/analysis.py",
                language="python",
                imports=["app.services.github_service"],
            ),
            ASTAnalysis(
                path="backend/app/services/github_service.py",
                language="python",
            ),
        ]
    )

    assert [dependency.model_dump() for dependency in dependencies] == [
        {
            "source_file": "backend/app/main.py",
            "target_module": "app.routers.analysis",
        },
        {
            "source_file": "backend/app/main.py",
            "target_module": "app.services.github_service",
        },
        {
            "source_file": "backend/app/routers/analysis.py",
            "target_module": "app.services.github_service",
        },
    ]


def test_dependency_analyzer_resolves_package_init_modules():
    dependencies = DependencyAnalyzer().analyze(
        [
            ASTAnalysis(
                path="backend/app/main.py",
                language="python",
                imports=["app.services", "app.services.config"],
            ),
            ASTAnalysis(
                path="backend/app/services/__init__.py",
                language="python",
            ),
            ASTAnalysis(
                path="backend/app/services/config.py",
                language="python",
            ),
        ]
    )

    assert [dependency.model_dump() for dependency in dependencies] == [
        {
            "source_file": "backend/app/main.py",
            "target_module": "app.services",
        },
        {
            "source_file": "backend/app/main.py",
            "target_module": "app.services.config",
        },
    ]


def test_architecture_analyzer_detects_components_and_relationships():
    dependencies = [
        DependencyAnalysis(
            source_file="app/routes/api.py",
            target_module="app.services.users",
        )
    ]

    architecture = ArchitectureAnalyzer().analyze(
        [
            ASTAnalysis(path="app/routes/api.py", language="python"),
            ASTAnalysis(path="app/models/user.py", language="python"),
            ASTAnalysis(path="app/services/users.py", language="python"),
            ASTAnalysis(path="app/utlis/formatters.py", language="python"),
            ASTAnalysis(path="config.py", language="python"),
            ASTAnalysis(path="app.py", language="python"),
            ASTAnalysis(path="app/main.py", language="python"),
            ASTAnalysis(path="venv/routes/ignored.py", language="python"),
            ASTAnalysis(path="site-packages/models/ignored.py", language="python"),
        ],
        dependencies,
    )

    assert [(component.name, component.component_type) for component in architecture.components] == [
        ("API", "API"),
        ("Data", "Data"),
        ("Services", "Services"),
        ("utlis", "Package"),
        ("Configuration", "Configuration"),
        ("Application", "Application"),
    ]
    assert architecture.relationships[0].source_component == "API"
    assert architecture.relationships[0].target_component == "Services"
    assert architecture.relationships[0].relationship_type == "imports"
    assert architecture.relationships[0].label == "Imports / depends on"
    assert architecture.relationships[0].evidence_count == 1
    assert architecture.relationships[0].supporting_files == ["app/routes/api.py"]


def test_architecture_classifier_does_not_infer_ml_from_names_or_directory_conventions():
    files = [
        SourceFile(
            path="algorithms/optimizer.py",
            language="python",
            content="def predict(values):\n    return sorted(values)\n",
        ),
        SourceFile(
            path="models.py",
            language="python",
            content="class ModelConfig:\n    pass\n",
        ),
        SourceFile(
            path="training/pipeline.py",
            language="python",
            content="def prepare_training_data(rows):\n    return rows\n",
        ),
    ]
    architecture = ArchitectureAnalyzer().analyze(
        [ASTAnalysis(path=item.path, language=item.language) for item in files],
        [],
        source_files=files,
    )

    assert all(component.component_type != "ML / Processing" for component in architecture.components)
    assert any(component.component_type == "Algorithms" for component in architecture.components)
    assert any(component.name == "Data" for component in architecture.components)
    assert all(component.evidence for component in architecture.components)


def test_architecture_classifier_requires_and_reports_real_ml_framework_imports():
    source = SourceFile(
        path="app/predictor.py",
        language="python",
        content="from sklearn.pipeline import Pipeline\n",
    )
    architecture = ArchitectureAnalyzer().analyze(
        [ASTAnalysis(path=source.path, language=source.language)],
        [],
        source_files=[source],
    )

    component = architecture.components[0]
    assert component.component_type == "ML / Processing"
    assert component.confidence == "high"
    assert any("sklearn" in evidence for evidence in component.evidence)


def test_pdf_report_contains_provenance_without_fictional_agent_sections():
    pytest.importorskip("pypdf")
    from io import BytesIO
    from pypdf import PdfReader

    analysis = RepositoryAnalysis(
        analysis_id="analysis-123",
        name="target",
        owner="owner",
        description="Example",
        default_branch="main",
        stars=1,
        forks=0,
        repository_size=10,
        languages={"Python": 100},
    )
    analysis.coverage.commit_id = "821c9a01b76e846dd03956a1430cfe1b593159ae"
    analysis.coverage.repository = "owner/target"
    analysis.coverage.branch = "main"
    pdf_bytes = build_pdf_report(analysis)
    text = "\n".join(
        page.extract_text() or ""
        for page in PdfReader(BytesIO(pdf_bytes)).pages
    )
    assert "analysis-123" in text
    assert "owner/target" in text
    assert "main" in text
    assert "821c9a01b76e846dd03956a1430cfe1b593159ae" in text
    assert "Repository Agent" not in text
    assert "Architecture Agent" not in text
    assert "Security Agent" not in text
    assert "Architecture Drift" in text
    assert "https://github.com/owner/target" in text
