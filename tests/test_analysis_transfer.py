from fastapi.testclient import TestClient

from app import main
from app.schemas import RepositoryAnalysis, SourceFile
from app.services.analysis_transfer_store import AnalysisTransferStore


TEST_ACCESS_KEY = "test-only-" + "x" * 32


def configure_analysis_access(monkeypatch):
    monkeypatch.setenv("REPOMIND_ANALYSIS_ACCESS_KEY", TEST_ACCESS_KEY)
    return {"Authorization": f"Bearer {TEST_ACCESS_KEY}"}


def example_analysis() -> RepositoryAnalysis:
    return RepositoryAnalysis(
        name="hello-world",
        owner="octocat",
        description="Example repository",
        default_branch="main",
        stars=12,
        forks=3,
        repository_size=64,
        languages={"Python": 100},
        source_files=[
            SourceFile(
                path="src/main.py",
                language="python",
                content="print('hello')\n",
            )
        ],
        source_files_count=1,
    )


def test_temporary_analysis_transfer_returns_existing_analysis(monkeypatch):
    headers = configure_analysis_access(monkeypatch)
    client = TestClient(main.create_app())
    analysis = example_analysis().model_dump(mode="json")

    created = client.post(
        "/analysis-results",
        json={"analysis": analysis},
        headers=headers,
    )

    assert created.status_code == 201
    result_id = created.json()["result_id"]
    assert len(result_id) == 43
    assert created.json()["expires_in_seconds"] == 600

    retrieved = client.post(
        "/analysis-results/retrieve",
        json={"result_id": result_id},
        headers=headers,
    )

    assert retrieved.status_code == 200
    assert retrieved.json()["name"] == "hello-world"
    assert retrieved.json()["source_files"][0]["content"] == "print('hello')\n"
    assert client.post(
        "/analysis-results/retrieve",
        json={"result_id": result_id},
        headers=headers,
    ).status_code == 200


def test_repository_analysis_retains_snapshot_for_architecture_drift(monkeypatch):
    headers = configure_analysis_access(monkeypatch)
    analysis = example_analysis()
    analysis.analysis_id = "analysis-for-drift"
    analysis.coverage.repository = "octocat/hello-world"
    analysis.coverage.branch = "main"
    analysis.coverage.commit_id = "commit-123"

    class StubGitHubService:
        async def analyze_repository(self, repository_url: str) -> RepositoryAnalysis:
            assert repository_url == "https://github.com/octocat/hello-world"
            return analysis

    monkeypatch.setattr(
        "app.routers.analysis.GitHubService",
        StubGitHubService,
    )
    client = TestClient(main.create_app())

    response = client.post(
        "/analyze",
        json={"repository_url": "https://github.com/octocat/hello-world"},
        headers=headers,
    )

    assert response.status_code == 200
    snapshot = client.app.state.analysis_transfer_store.retrieve_snapshot("analysis-for-drift")
    assert snapshot is not None
    assert snapshot.owner == "octocat"
    assert snapshot.name == "hello-world"
    assert snapshot.coverage.commit_id == "commit-123"


def test_analysis_snapshot_endpoint_restores_by_analysis_id(monkeypatch):
    headers = configure_analysis_access(monkeypatch)
    analysis = example_analysis()
    analysis.analysis_id = "snapshot-analysis-id"
    analysis.normalized_repository_url = "https://github.com/octocat/hello-world"
    analysis.coverage.repository = "octocat/hello-world"
    analysis.coverage.branch = "main"
    analysis.coverage.commit_id = "snapshot-commit"
    client = TestClient(main.create_app())
    client.app.state.analysis_transfer_store.store_snapshot(analysis)

    response = client.get(
        "/analysis-snapshots/snapshot-analysis-id",
        headers=headers,
    )

    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    assert response.json()["analysis_id"] == "snapshot-analysis-id"
    assert response.json()["normalized_repository_url"] == "https://github.com/octocat/hello-world"
    assert response.json()["coverage"]["commit_id"] == "snapshot-commit"


def test_analysis_snapshot_endpoint_rejects_unknown_or_expired_id(monkeypatch):
    headers = configure_analysis_access(monkeypatch)
    current_time = [100.0]
    snapshot_store = AnalysisTransferStore(
        ttl_seconds=30,
        clock=lambda: current_time[0],
    )
    client = TestClient(main.create_app(snapshot_store))
    analysis = example_analysis()
    analysis.analysis_id = "expired-snapshot-id"
    snapshot_store.store_snapshot(analysis)
    current_time[0] += 31

    response = client.get(
        "/analysis-snapshots/expired-snapshot-id",
        headers=headers,
    )

    assert response.status_code == 404
    assert "Run repository analysis again" in response.json()["detail"]


def test_analysis_snapshot_endpoint_requires_authorization(monkeypatch):
    configure_analysis_access(monkeypatch)
    response = TestClient(main.create_app()).get(
        "/analysis-snapshots/private-analysis-id",
    )

    assert response.status_code == 401


def test_temporary_analysis_transfer_accepts_payloads_larger_than_default_limit(monkeypatch):
    headers = configure_analysis_access(monkeypatch)
    client = TestClient(main.create_app())
    analysis = example_analysis().model_dump(mode="json")
    analysis["source_files"] = [
        SourceFile(
            path=f"src/module_{index}.py",
            language="python",
            content="x" * 850_000,
        ).model_dump(mode="json")
        for index in range(3)
    ]

    created = client.post(
        "/analysis-results",
        json={"analysis": analysis},
        headers=headers,
    )

    assert created.status_code == 201
    result_id = created.json()["result_id"]
    retrieved = client.post(
        "/analysis-results/retrieve",
        json={"result_id": result_id},
        headers=headers,
    )
    assert retrieved.status_code == 200
    assert len(retrieved.json()["source_files"]) == 3
    assert len(retrieved.json()["source_files"][0]["content"]) == 850_000


def test_temporary_analysis_transfer_rejects_payloads_above_its_bounded_limit():
    client = TestClient(main.create_app())
    oversized_body = b'{"analysis":{},"padding":"' + b"x" * (16 * 1024 * 1024)

    response = client.post(
        "/analysis-results",
        content=oversized_body,
        headers={"Content-Type": "application/json"},
    )

    assert response.status_code == 413
    assert response.json()["detail"] == "Request body exceeds the endpoint size limit."


def test_transfer_references_keep_distinct_repository_analyses_isolated(monkeypatch):
    headers = configure_analysis_access(monkeypatch)
    client = TestClient(main.create_app())
    first = example_analysis()
    first.analysis_id = "run-vitalsense"
    first.normalized_repository_url = "https://github.com/example/vitalsense"
    first.name = "vitalsense"
    first.owner = "example"
    first.coverage.repository = "example/vitalsense"
    second = example_analysis()
    second.analysis_id = "run-hello-world"
    second.normalized_repository_url = "https://github.com/octocat/hello-world"

    first_reference = client.post(
        "/analysis-results",
        json={"analysis": first.model_dump(mode="json")},
        headers=headers,
    ).json()["result_id"]
    second_reference = client.post(
        "/analysis-results",
        json={"analysis": second.model_dump(mode="json")},
        headers=headers,
    ).json()["result_id"]

    first_result = client.post(
        "/analysis-results/retrieve",
        json={"result_id": first_reference},
        headers=headers,
    ).json()
    second_result = client.post(
        "/analysis-results/retrieve",
        json={"result_id": second_reference},
        headers=headers,
    ).json()

    assert first_reference != second_reference
    assert (first_result["analysis_id"], first_result["owner"], first_result["name"]) == (
        "run-vitalsense",
        "example",
        "vitalsense",
    )
    assert (second_result["analysis_id"], second_result["owner"], second_result["name"]) == (
        "run-hello-world",
        "octocat",
        "hello-world",
    )


def test_analysis_transfer_retrieval_rejects_unknown_reference(monkeypatch):
    headers = configure_analysis_access(monkeypatch)
    client = TestClient(main.create_app())

    response = client.post(
        "/analysis-results/retrieve",
        json={"result_id": "A" * 43},
        headers=headers,
    )

    assert response.status_code == 404
    assert response.json()["detail"] == "Analysis result reference is invalid or has expired."


def test_analysis_transfer_expires_and_cleans_up(monkeypatch):
    headers = configure_analysis_access(monkeypatch)
    current_time = [100.0]
    store = AnalysisTransferStore(
        ttl_seconds=30,
        clock=lambda: current_time[0],
    )
    client = TestClient(main.create_app(store))

    created = client.post(
        "/analysis-results",
        json={"analysis": example_analysis().model_dump(mode="json")},
        headers=headers,
    )
    assert created.status_code == 201
    result_id = created.json()["result_id"]

    current_time[0] += 31
    response = client.post(
        "/analysis-results/retrieve",
        json={"result_id": result_id},
        headers=headers,
    )

    assert response.status_code == 404


def test_analysis_transfer_creation_and_retrieval_require_access_key(monkeypatch):
    configure_analysis_access(monkeypatch)
    client = TestClient(main.create_app())
    analysis = example_analysis().model_dump(mode="json")

    create_response = client.post(
        "/analysis-results",
        json={"analysis": analysis},
    )
    retrieve_response = client.post(
        "/analysis-results/retrieve",
        json={"result_id": "A" * 43},
    )

    assert create_response.status_code == 401
    assert retrieve_response.status_code == 401
