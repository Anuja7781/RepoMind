from fastapi.testclient import TestClient

from app import main
from app.schemas import (
    DatabaseEvidence,
    DatabaseGraphResult,
    DatabaseNode,
    RepositoryAnalysis,
    SourceFile,
)
from app.services.analysis_transfer_store import AnalysisTransferStore
from app.services.database_graph_store import DatabaseGraphStore


TEST_ACCESS_KEY = "test-only-" + "x" * 32


def configure_analysis_access(monkeypatch):
    monkeypatch.setenv("REPOMIND_ANALYSIS_ACCESS_KEY", TEST_ACCESS_KEY)
    return {"Authorization": f"Bearer {TEST_ACCESS_KEY}"}


def analysis_with_artifacts(
    artifacts: list[SourceFile],
    *,
    analysis_id: str = "database-analysis",
    commit_id: str | None = "commit-123",
) -> RepositoryAnalysis:
    analysis = RepositoryAnalysis(
        analysis_id=analysis_id,
        normalized_repository_url="https://github.com/octocat/database-demo",
        owner="octocat",
        name="database-demo",
        description="Database Graph API test",
        default_branch="main",
        stars=0,
        forks=0,
        repository_size=1,
        languages={"SQL": 1},
        database_artifact_files=artifacts,
    )
    analysis.coverage.repository = "octocat/database-demo"
    analysis.coverage.branch = "main"
    analysis.coverage.commit_id = commit_id
    return analysis


def payload(analysis: RepositoryAnalysis) -> dict[str, object]:
    return {
        "analysis_id": analysis.analysis_id,
        "repository": f"{analysis.owner}/{analysis.name}",
        "branch": analysis.coverage.branch,
        "commit_sha": analysis.coverage.commit_id,
    }


def create_client(
    analysis: RepositoryAnalysis,
    *,
    snapshot_ttl: int = 600,
    graph_ttl: int = 600,
    clock=lambda: 100.0,
) -> TestClient:
    snapshot_store = AnalysisTransferStore(ttl_seconds=snapshot_ttl, clock=clock)
    snapshot_store.store_snapshot(analysis)
    graph_store = DatabaseGraphStore(ttl_seconds=graph_ttl, clock=clock)
    return TestClient(main.create_app(snapshot_store, graph_store))


def test_postgresql_database_graph_api_returns_graph_and_retrievable_result(monkeypatch):
    headers = configure_analysis_access(monkeypatch)
    analysis = analysis_with_artifacts([
        SourceFile(
            path="db/schema.sql",
            language="database",
            content="CREATE TABLE public.users (id BIGINT PRIMARY KEY, email TEXT UNIQUE);",
        )
    ])
    client = create_client(analysis)

    response = client.post(
        "/database-graph/analyze",
        json=payload(analysis),
        headers=headers,
    )

    assert response.status_code == 200, response.text
    assert response.headers["cache-control"] == "no-store"
    body = response.json()
    result = body["result"]
    assert result["repository"] == "octocat/database-demo"
    assert result["source_commit_id"] == "commit-123"
    assert any(node["label"] == "public.users" for node in result["graph"]["nodes"])
    assert result["capabilities"]
    assert result["coverage"]["technologies_detected"]

    retrieved = client.get(
        f"/database-graph/{body['database_graph_id']}",
        headers=headers,
    )
    assert retrieved.status_code == 200
    assert retrieved.json() == body


def test_mongodb_database_graph_api_uses_internal_artifact_snapshot(monkeypatch):
    headers = configure_analysis_access(monkeypatch)
    analysis = analysis_with_artifacts([
        SourceFile(
            path="models/user.js",
            language="database",
            content=(
                "const mongoose = require('mongoose');\n"
                "const userSchema = new mongoose.Schema({ email: String });\n"
                "mongoose.model('User', userSchema);\n"
            ),
        )
    ])
    client = create_client(analysis)

    response = client.post(
        "/database-graph/analyze",
        json=payload(analysis),
        headers=headers,
    )

    assert response.status_code == 200
    result = response.json()["result"]
    assert any(node["label"] == "User" for node in result["graph"]["nodes"])
    assert "mongodb" in result["coverage"]["technologies_detected"]


def test_mixed_database_graph_keeps_technologies_separate(monkeypatch):
    headers = configure_analysis_access(monkeypatch)
    analysis = analysis_with_artifacts([
        SourceFile(
            path="orders/schema.sql",
            language="database",
            content="CREATE TABLE public.users (id BIGINT PRIMARY KEY);",
        ),
        SourceFile(
            path="identity/models.js",
            language="database",
            content=(
                "const mongoose = require('mongoose');\n"
                "const userSchema = new mongoose.Schema({ email: String });\n"
                "mongoose.model('User', userSchema);\n"
            ),
        ),
        SourceFile(
            path="cache/redis.py",
            language="database",
            content="import redis\nclient = redis.Redis()\nclient.set('session:42', 'ok')",
        ),
        SourceFile(
            path="graph/model.cypher",
            language="database",
            content="MATCH (person:Person)-[:KNOWS]->(friend:Person) RETURN person;",
        ),
    ])
    client = create_client(analysis)

    response = client.post(
        "/database-graph/analyze",
        json=payload(analysis),
        headers=headers,
    )

    assert response.status_code == 200
    result = response.json()["result"]
    technologies = set(result["coverage"]["technologies_detected"])
    assert {"generic-relational", "mongodb", "redis", "neo4j"} <= technologies
    assert set(result["coverage"]["per_technology"]) >= technologies
    assert all(
        edge["technology"] == nodes[edge["source"]]["technology"]
        and edge["technology"] == nodes[edge["target"]]["technology"]
        for edge in result["graph"]["edges"]
        for nodes in [{
            node["id"]: node for node in result["graph"]["nodes"]
        }]
    )


def test_empty_database_graph_is_a_valid_success(monkeypatch):
    headers = configure_analysis_access(monkeypatch)
    analysis = analysis_with_artifacts([
        SourceFile(
            path="src/calculator.py",
            language="python",
            content="def add(a, b):\n    return a + b\n",
        )
    ])
    client = create_client(analysis)

    response = client.post(
        "/database-graph/analyze",
        json=payload(analysis),
        headers=headers,
    )

    assert response.status_code == 200
    assert response.json()["result"]["graph"] == {"nodes": [], "edges": []}


def test_invalid_analysis_request_is_rejected(monkeypatch):
    headers = configure_analysis_access(monkeypatch)
    client = create_client(analysis_with_artifacts([]))

    response = client.post(
        "/database-graph/analyze",
        json={
            "analysis_id": " ",
            "repository": "octocat/database-demo",
            "branch": "main",
        },
        headers=headers,
    )

    assert response.status_code == 422


def test_missing_snapshot_returns_not_found(monkeypatch):
    headers = configure_analysis_access(monkeypatch)
    analysis = analysis_with_artifacts([])
    client = create_client(analysis)
    request_payload = payload(analysis)
    request_payload["analysis_id"] = "missing-snapshot"

    response = client.post(
        "/database-graph/analyze",
        json=request_payload,
        headers=headers,
    )

    assert response.status_code == 404


def test_expired_snapshot_returns_gone(monkeypatch):
    headers = configure_analysis_access(monkeypatch)
    now = [100.0]
    analysis = analysis_with_artifacts([])
    client = create_client(analysis, snapshot_ttl=10, clock=lambda: now[0])
    now[0] += 11

    response = client.post(
        "/database-graph/analyze",
        json=payload(analysis),
        headers=headers,
    )

    assert response.status_code == 410


def test_repository_branch_and_commit_mismatches_return_conflict(monkeypatch):
    headers = configure_analysis_access(monkeypatch)
    analysis = analysis_with_artifacts([])
    client = create_client(analysis)

    for field, value in (
        ("repository", "octocat/other-repository"),
        ("branch", "release"),
        ("commit_sha", "different-commit"),
    ):
        request_payload = payload(analysis)
        request_payload[field] = value
        response = client.post(
            "/database-graph/analyze",
            json=request_payload,
            headers=headers,
        )
        assert response.status_code == 409


def test_access_denied(monkeypatch):
    configure_analysis_access(monkeypatch)
    analysis = analysis_with_artifacts([])
    client = create_client(analysis)

    response = client.post(
        "/database-graph/analyze",
        json=payload(analysis),
    )

    assert response.status_code == 401


def test_graph_response_redacts_database_secrets(monkeypatch):
    headers = configure_analysis_access(monkeypatch)
    analysis = analysis_with_artifacts([
        SourceFile(
            path="db/schema.sql",
            language="database",
            content=(
                "CREATE TABLE credentials ("
                "id INT, api_key TEXT DEFAULT 'sensitive-api-value', "
                "password TEXT DEFAULT 'sensitive-password-value');"
            ),
        ),
        SourceFile(
            path="config/database.env",
            language="database",
            content="DATABASE_URL=postgresql://alice:super-secret@db.example/app",
        ),
    ])
    client = create_client(analysis)

    response = client.post(
        "/database-graph/analyze",
        json=payload(analysis),
        headers=headers,
    )
    serialized = response.text

    assert response.status_code == 200
    for secret in (
        "sensitive-api-value",
        "sensitive-password-value",
        "super-secret",
        "postgresql://alice",
    ):
        assert secret not in serialized
    assert "database_artifact_files" not in serialized


def test_graph_api_redacts_secret_categories_from_evidence_and_properties(monkeypatch):
    headers = configure_analysis_access(monkeypatch)
    analysis = analysis_with_artifacts([])
    values = (
        "password=secret-password",
        "pwd=secret-pwd",
        "secret=secret-value",
        "token=secret-token",
        "api_key=secret-api-key",
        "access_key=secret-access-key",
        "private_key=secret-private-key",
        "client_secret=secret-client-secret",
        "DATABASE_URL=postgresql://alice:secret-uri-password@db.example/app",
        "connection_string=postgresql://bob:secret-connection-password@db.example/app",
        "-----BEGIN PRIVATE KEY-----\nsecret-private-pem\n-----END PRIVATE KEY-----",
        "-----BEGIN CERTIFICATE-----\nsecret-certificate\n-----END CERTIFICATE-----",
        "-----BEGIN PRIVATE KEY-----\nincomplete-private-pem",
    )
    result = DatabaseGraphResult(
        source_analysis_id=analysis.analysis_id,
        repository="octocat/database-demo",
        branch="main",
        graph={
            "nodes": [
                DatabaseNode(
                    id="node",
                    label="table",
                    node_type="table",
                    technology="postgresql",
                    properties={"password": "property-secret", "description": values[0]},
                    evidence=[
                        DatabaseEvidence(
                            evidence_type="declaration",
                            detection_method="test",
                            source_file="db/schema.sql",
                            excerpt="\n".join(values),
                        )
                    ],
                )
            ]
        },
    )
    monkeypatch.setattr(
        "app.routers.database_graph.DatabaseGraphAnalyzer.analyze_repository",
        lambda _self, _: result,
    )
    client = create_client(analysis)

    response = client.post(
        "/database-graph/analyze",
        json=payload(analysis),
        headers=headers,
    )

    assert response.status_code == 200, response.text
    serialized = response.text
    for secret in (
        "secret-password",
        "secret-pwd",
        "secret-value",
        "secret-token",
        "secret-api-key",
        "secret-access-key",
        "secret-private-key",
        "secret-client-secret",
        "secret-uri-password",
        "secret-connection-password",
        "secret-private-pem",
        "secret-certificate",
        "incomplete-private-pem",
        "property-secret",
    ):
        assert secret not in serialized
    assert "<redacted-pem-content>" in serialized
    assert response.json()["result"]["graph"]["nodes"][0]["properties"]["password"] == "<redacted>"


def test_analysis_creation_and_transfer_preserve_private_database_artifacts(monkeypatch):
    headers = configure_analysis_access(monkeypatch)
    artifact = SourceFile(
        path="db/schema.sql",
        language="database",
        content="CREATE TABLE private_table (id INT);",
    )
    analysis = analysis_with_artifacts([artifact], analysis_id="transferred-analysis")
    client = create_client(analysis)

    transfer_create = client.post(
        "/analysis-results",
        json={
            "analysis": {
                **analysis.model_dump(mode="json"),
                "database_artifact_files": [artifact.model_dump(mode="json")],
            }
        },
        headers=headers,
    )
    assert transfer_create.status_code == 201
    transfer_retrieval = client.post(
        "/analysis-results/retrieve",
        json={"result_id": transfer_create.json()["result_id"]},
        headers=headers,
    )
    assert transfer_retrieval.status_code == 200
    assert "database_artifact_files" not in transfer_retrieval.json()

    snapshot = client.app.state.analysis_transfer_store.retrieve_snapshot(
        "transferred-analysis"
    )
    assert snapshot is not None
    assert [item.path for item in snapshot.database_artifact_files] == ["db/schema.sql"]

    public_snapshot = client.get(
        "/analysis-snapshots/transferred-analysis",
        headers=headers,
    )
    assert public_snapshot.status_code == 200
    assert "database_artifact_files" not in public_snapshot.json()

    graph = client.post(
        "/database-graph/analyze",
        json=payload(analysis),
        headers=headers,
    )
    assert graph.status_code == 200
    assert any(
        node["label"] == "private_table"
        for node in graph.json()["result"]["graph"]["nodes"]
    )


def test_analyze_endpoint_keeps_database_artifacts_internal(monkeypatch):
    headers = configure_analysis_access(monkeypatch)
    analysis = analysis_with_artifacts([
        SourceFile(
            path="db/schema.sql",
            language="database",
            content="CREATE TABLE users (id INT);",
        )
    ])

    class StubGitHubService:
        async def analyze_repository(self, repository_url: str):
            assert repository_url == "https://github.com/octocat/database-demo"
            return analysis

    monkeypatch.setattr("app.routers.analysis.GitHubService", StubGitHubService)
    client = TestClient(main.create_app())

    response = client.post(
        "/analyze",
        json={"repository_url": "https://github.com/octocat/database-demo"},
        headers=headers,
    )

    assert response.status_code == 200
    assert "database_artifact_files" not in response.json()
    snapshot = client.app.state.analysis_transfer_store.retrieve_snapshot(
        analysis.analysis_id
    )
    assert snapshot is not None
    assert snapshot.database_artifact_files[0].path == "db/schema.sql"


def test_graph_result_retrieval_rejects_missing_result(monkeypatch):
    headers = configure_analysis_access(monkeypatch)
    client = create_client(analysis_with_artifacts([]))

    response = client.get(
        "/database-graph/missing-result",
        headers=headers,
    )

    assert response.status_code == 404


def test_graph_result_retrieval_honors_ttl(monkeypatch):
    headers = configure_analysis_access(monkeypatch)
    now = [100.0]
    analysis = analysis_with_artifacts([])
    client = create_client(
        analysis,
        graph_ttl=10,
        clock=lambda: now[0],
    )
    created = client.post(
        "/database-graph/analyze",
        json=payload(analysis),
        headers=headers,
    )
    assert created.status_code == 200
    now[0] += 11

    retrieved = client.get(
        f"/database-graph/{created.json()['database_graph_id']}",
        headers=headers,
    )

    assert retrieved.status_code == 404
