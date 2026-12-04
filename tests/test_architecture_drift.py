import pytest
from fastapi.testclient import TestClient

from app import main
from app.schemas import (
    AnalysisCoverage,
    ArchitectureAnalysis,
    ArchitectureComponent,
    ArchitectureDriftRule,
    ArchitectureDriftConfiguration,
    ArchitectureExpected,
    ArchitectureRelationship,
    RepositoryAnalysis,
)
from app.services.architecture_drift_analyzer import ArchitectureDriftAnalyzer
from app.services.analysis_transfer_store import AnalysisTransferStore


TEST_ACCESS_KEY = "test-only-" + "x" * 32


def configure_analysis_access(monkeypatch):
    monkeypatch.setenv("REPOMIND_ANALYSIS_ACCESS_KEY", TEST_ACCESS_KEY)
    return {"Authorization": f"Bearer {TEST_ACCESS_KEY}"}


def component(name: str, component_type: str = "Application") -> ArchitectureComponent:
    return ArchitectureComponent(
        id=name.lower().replace(" ", "-"),
        name=name,
        component_type=component_type,
        files=[f"{name.lower().replace(' ', '-')}/main.py"],
        source_file_count=1,
        confidence="high",
    )


def repository(
    components: list[ArchitectureComponent] | None = None,
    relationships: list[ArchitectureRelationship] | None = None,
) -> RepositoryAnalysis:
    return RepositoryAnalysis(
        name="drift-demo",
        owner="octocat",
        description="Architecture drift test",
        default_branch="main",
        stars=1,
        forks=0,
        repository_size=10,
        languages={"Python": 100},
        architecture_analysis=ArchitectureAnalysis(
            components=components or [],
            relationships=relationships or [],
            architecture_pattern="Test architecture",
            confidence="high",
            primary_language="python",
        ),
        ast_files_count=3,
    )


def relationship(source: str, target: str, relationship_type: str = "depends_on") -> ArchitectureRelationship:
    return ArchitectureRelationship(
        source_component=source,
        target_component=target,
        relationship_type=relationship_type,
        label="Imports / depends on",
        evidence_count=1,
        confidence="high",
        supporting_files=[f"{source.lower()}/main.py"],
    )


def analysis_reference(analysis: RepositoryAnalysis) -> dict[str, str | None]:
    return {
        "analysis_id": analysis.analysis_id,
        "repository": f"{analysis.owner}/{analysis.name}@{analysis.default_branch}",
        "branch": analysis.coverage.branch or analysis.default_branch,
        "commit_id": analysis.coverage.commit_id,
    }


def test_forbidden_dependency_is_detected():
    actual = repository(
        [component("Presentation"), component("Database")],
        [relationship("Presentation", "Database")],
    )
    expected = ArchitectureExpected(
        rules=[
            ArchitectureDriftRule(
                source_component="Presentation",
                target_component="Database",
                allowed=False,
            )
        ]
    )
    result = ArchitectureDriftAnalyzer().analyze(actual, expected=expected)
    assert any(finding.category == "forbidden_dependency" for finding in result.findings)


def test_circular_dependency_is_detected():
    actual = repository(
        [component("A"), component("B")],
        [relationship("A", "B"), relationship("B", "A")],
    )
    result = ArchitectureDriftAnalyzer().analyze(actual)
    assert any(finding.category == "circular_dependency" for finding in result.findings)


def test_circular_dependency_rotations_create_one_finding():
    actual = repository(
        [component("A"), component("B"), component("C")],
        [
            relationship("A", "B"),
            relationship("B", "C"),
            relationship("C", "A"),
        ],
    )
    result = ArchitectureDriftAnalyzer().analyze(actual)
    cycles = [
        finding
        for finding in result.findings
        if finding.category == "circular_dependency"
    ]
    assert len(cycles) == 1
    assert "A -> B -> C -> A" in cycles[0].explanation


def test_different_cycles_remain_distinct():
    actual = repository(
        [component("A"), component("B"), component("C"), component("D")],
        [
            relationship("A", "B"),
            relationship("B", "C"),
            relationship("C", "A"),
            relationship("A", "D"),
            relationship("D", "A"),
        ],
    )
    result = ArchitectureDriftAnalyzer().analyze(actual)
    cycles = [
        finding
        for finding in result.findings
        if finding.category == "circular_dependency"
    ]
    assert len(cycles) == 2
    assert len({finding.id for finding in cycles}) == 2


def test_reverse_cycles_with_same_vertices_remain_distinct_and_evidence_follows_edges():
    actual = repository(
        [component("A"), component("B"), component("C")],
        [
            relationship("A", "B", "imports"),
            relationship("B", "C", "calls"),
            relationship("C", "A", "inherits"),
            relationship("A", "C", "references"),
            relationship("C", "B", "imports"),
            relationship("B", "A", "calls"),
            relationship("A", "B", "imports"),
        ],
    )
    result = ArchitectureDriftAnalyzer().analyze(actual)
    cycles = [
        finding
        for finding in result.findings
        if finding.category == "circular_dependency"
    ]

    assert len(cycles) == 5
    assert len({finding.id for finding in cycles}) == 5
    assert all(finding.evidence_status == "available" for finding in cycles)
    assert all(set(finding.affected_files) <= {"a/main.py", "b/main.py", "c/main.py"} for finding in cycles)
    triangle_cycles = {
        finding.explanation.split("Cyclic component path detected: ", 1)[1].split(". Relationship", 1)[0]
        for finding in cycles
        if len(finding.affected_files) == 3
    }
    assert triangle_cycles == {"A -> B -> C -> A", "A -> C -> B -> A"}
    assert all(" -[" in finding.actual_relationship for finding in cycles)


def test_cycle_source_file_comes_from_first_directed_edge():
    relationships = [
        relationship("A", "B"),
        relationship("B", "C"),
        relationship("C", "A"),
    ]
    relationships[0].supporting_files = ["z-first-edge.py"]
    relationships[1].supporting_files = ["a-second-edge.py"]
    relationships[2].supporting_files = ["m-third-edge.py"]
    actual = repository(
        [component("A"), component("B"), component("C")],
        relationships,
    )

    cycle = next(
        finding
        for finding in ArchitectureDriftAnalyzer().analyze(actual).findings
        if finding.category == "circular_dependency"
    )

    assert cycle.source_file_path == "z-first-edge.py"
    assert cycle.affected_files == [
        "a-second-edge.py",
        "m-third-edge.py",
        "z-first-edge.py",
    ]


def test_missing_required_relationship_is_detected():
    actual = repository([component("API"), component("Data")])
    expected = ArchitectureExpected(
        rules=[
            ArchitectureDriftRule(
                source_component="API",
                target_component="Data",
                required=True,
                allowed=True,
            )
        ]
    )
    result = ArchitectureDriftAnalyzer().analyze(actual, expected=expected)
    assert any(finding.category == "missing_required_relationship" for finding in result.findings)


def test_baseline_detects_added_removed_and_relationship_changes():
    from app.schemas import ArchitectureBaseline

    actual = repository(
        [component("API"), component("New Service")],
        [relationship("API", "New Service")],
    )
    baseline = ArchitectureBaseline(
        baseline_id="baseline-test",
        repository="octocat/drift-demo",
        branch="main",
        created_at="2026-01-01T00:00:00+00:00",
        version=1,
        confirmed=True,
        name="Test baseline",
        components=[component("API"), component("Old Service")],
        relationships=[relationship("API", "Old Service")],
    )
    result = ArchitectureDriftAnalyzer().analyze(actual, baseline=baseline)
    categories = {finding.category for finding in result.findings}
    assert {"unexpected_component", "removed_component", "unexpected_structural_change"} <= categories


def test_duplicate_findings_are_removed(monkeypatch):
    actual = repository(
        [component("Presentation"), component("Database")],
        [relationship("Presentation", "Database")],
    )
    expected = ArchitectureExpected(
        rules=[
            ArchitectureDriftRule(source_component="Presentation", target_component="Database", allowed=False),
            ArchitectureDriftRule(source_component="Presentation", target_component="Database", allowed=False),
        ]
    )
    result = ArchitectureDriftAnalyzer().analyze(actual, expected=expected)
    forbidden = [finding for finding in result.findings if finding.category == "forbidden_dependency"]
    assert len(forbidden) == 1


def test_drift_score_is_bounded_and_explainable():
    actual = repository(
        [component(f"Component {index}") for index in range(6)],
        [
            relationship(f"Component {index}", f"Component {(index + 1) % 6}")
            for index in range(6)
        ],
    )
    result = ArchitectureDriftAnalyzer().analyze(actual)
    assert 0 <= result.drift_score.score <= 100
    assert result.drift_score.formula
    assert result.drift_score.explanation
    assert result.drift_score.breakdown
    assert result.drift_score.critical_count >= 0
    assert result.drift_score.high_count >= 0


def test_many_low_findings_do_not_replace_critical_floor():
    actual = repository(
        [component("Critical")],
        [],
    )
    low_only = ArchitectureDriftAnalyzer()._score(
        [
            type("Finding", (), {
                "severity": "low",
                "target_component": None,
                "source_component": "Low",
                "evidence_status": "unavailable",
            })()
            for _ in range(20)
        ]
    )
    with_critical = ArchitectureDriftAnalyzer()._score(
        [
            type("Finding", (), {
                "severity": "low",
                "target_component": None,
                "source_component": "Low",
                "evidence_status": "unavailable",
            })()
            for _ in range(20)
        ]
        + [
            type("Finding", (), {
                "severity": "critical",
                "target_component": "Database",
                "source_component": "Presentation",
                "evidence_status": "available",
            })()
        ]
    )
    assert with_critical.score > low_only.score
    assert with_critical.critical_count == 1


def test_coupling_below_threshold_is_not_reported():
    actual = repository(
        [component("A"), component("B"), component("C"), component("D")],
        [relationship("A", "B"), relationship("A", "C"), relationship("A", "D")],
    )
    result = ArchitectureDriftAnalyzer().analyze(actual)
    assert not any(finding.category == "unexpected_coupling" for finding in result.findings)


def test_coupling_at_configured_threshold_is_reported_with_evidence():
    actual = repository(
        [component("A"), component("B"), component("C"), component("D"), component("E"), component("F"), component("G")],
        [
            relationship("A", "B"),
            relationship("A", "C"),
            relationship("A", "D"),
            relationship("A", "E"),
            relationship("A", "F"),
            relationship("A", "G"),
        ],
    )
    result = ArchitectureDriftAnalyzer(
        ArchitectureDriftConfiguration(coupling_threshold=5)
    ).analyze(actual)
    coupling = [finding for finding in result.findings if finding.category == "unexpected_coupling"]
    assert len(coupling) == 1
    assert coupling[0].evidence_status == "available"
    assert coupling[0].source_component == "A"
    assert coupling[0].evidence


def test_forbidden_dependency_is_not_also_coupling():
    actual = repository(
        [component("A"), component("B"), component("C"), component("D"), component("E"), component("F")],
        [
            relationship("A", "B"),
            relationship("A", "C"),
            relationship("A", "D"),
            relationship("A", "E"),
            relationship("A", "F"),
        ],
    )
    expected = ArchitectureExpected(
        rules=[
            ArchitectureDriftRule(
                source_component="A",
                target_component="B",
                allowed=False,
            )
        ]
    )
    result = ArchitectureDriftAnalyzer().analyze(actual, expected=expected)
    forbidden = [finding for finding in result.findings if finding.category == "forbidden_dependency"]
    coupling = [finding for finding in result.findings if finding.category == "unexpected_coupling"]
    assert forbidden
    assert not coupling


def test_incomplete_graph_has_coverage_limitations():
    actual = repository([component("Package")])
    result = ArchitectureDriftAnalyzer().analyze(actual)
    assert result.coverage.architecture_components == 1
    assert result.coverage.limitations


def test_finding_evidence_marks_source_target_and_status():
    actual = repository(
        [component("Presentation"), component("Database")],
        [relationship("Presentation", "Database")],
    )
    expected = ArchitectureExpected(
        rules=[
            ArchitectureDriftRule(
                source_component="Presentation",
                target_component="Database",
                allowed=False,
            )
        ]
    )
    result = ArchitectureDriftAnalyzer().analyze(actual, expected=expected)
    finding = next(item for item in result.findings if item.category == "forbidden_dependency")
    assert finding.source_component == "Presentation"
    assert finding.target_component == "Database"
    assert finding.relationship_type == "depends_on"
    assert finding.source_file_path
    assert finding.evidence_status == "available"


def test_architecture_drift_api_requires_authorization(monkeypatch):
    configure_analysis_access(monkeypatch)
    client = TestClient(main.create_app())
    response = client.post(
        "/architecture-drift/analyze",
        json={"analysis": repository().model_dump(mode="json")},
    )
    assert response.status_code == 401


def test_architecture_drift_api_accepts_valid_authorization(monkeypatch):
    headers = configure_analysis_access(monkeypatch)
    client = TestClient(main.create_app())
    response = client.post(
        "/architecture-drift/analyze",
        json={"analysis": repository([component("API")]).model_dump(mode="json")},
        headers=headers,
    )
    assert response.status_code == 200
    assert response.json()["analysis_id"]


def test_drift_endpoints_resolve_the_same_stored_analysis_snapshot(monkeypatch):
    headers = configure_analysis_access(monkeypatch)
    actual = repository([component("API")])
    actual.analysis_id = "stored-analysis-123"
    actual.coverage = AnalysisCoverage(
        repository="octocat/drift-demo",
        branch="main",
        commit_id="commit-123",
    )
    client = TestClient(main.create_app())
    client.app.state.analysis_transfer_store.store_snapshot(actual)

    class UnavailableReasoningAgent:
        async def analyze(self, repository):
            return type("UnavailableResult", (), {
                "status": "unavailable",
                "architecture_summary": "",
            })()

    monkeypatch.setattr(
        "app.routers.architecture_drift.ReasoningAgent",
        UnavailableReasoningAgent,
    )
    reference = analysis_reference(actual)

    analyzed = client.post(
        "/architecture-drift/analyze",
        json=reference,
        headers=headers,
    )
    suggested = client.post(
        "/architecture-drift/suggest",
        json=reference,
        headers=headers,
    )

    assert analyzed.status_code == 200
    assert analyzed.json()["source_analysis_id"] == actual.analysis_id
    assert analyzed.json()["source_commit_id"] == "commit-123"
    assert suggested.status_code == 200
    assert suggested.json()["suggested_architecture"]["components"]


def test_drift_reference_rejects_unknown_analysis_id_with_reanalysis_message(monkeypatch):
    headers = configure_analysis_access(monkeypatch)
    client = TestClient(main.create_app())
    response = client.post(
        "/architecture-drift/analyze",
        json={
            "analysis_id": "missing-analysis",
            "repository": "octocat/drift-demo@main",
            "branch": "main",
            "commit_id": "commit-123",
        },
        headers=headers,
    )

    assert response.status_code == 404
    assert "Run repository analysis again" in response.json()["detail"]


def test_drift_reference_rejects_a_different_repository(monkeypatch):
    headers = configure_analysis_access(monkeypatch)
    actual = repository([component("API")])
    actual.analysis_id = "stored-analysis-repo"
    actual.coverage = AnalysisCoverage(
        repository="octocat/drift-demo",
        branch="main",
        commit_id="commit-123",
    )
    client = TestClient(main.create_app())
    client.app.state.analysis_transfer_store.store_snapshot(actual)

    response = client.post(
        "/architecture-drift/suggest",
        json={
            **analysis_reference(actual),
            "repository": "someone-else/drift-demo@main",
        },
        headers=headers,
    )

    assert response.status_code == 409
    assert "does not match the stored repository" in response.json()["detail"]


def test_drift_reference_rejects_a_different_commit(monkeypatch):
    headers = configure_analysis_access(monkeypatch)
    actual = repository([component("API")])
    actual.analysis_id = "stored-analysis-commit"
    actual.coverage = AnalysisCoverage(
        repository="octocat/drift-demo",
        branch="main",
        commit_id="commit-123",
    )
    client = TestClient(main.create_app())
    client.app.state.analysis_transfer_store.store_snapshot(actual)

    response = client.post(
        "/architecture-drift/analyze",
        json={
            **analysis_reference(actual),
            "commit_id": "commit-other",
        },
        headers=headers,
    )

    assert response.status_code == 409
    assert "does not match the stored repository" in response.json()["detail"]


def test_drift_reference_rejects_expired_analysis_snapshot(monkeypatch):
    headers = configure_analysis_access(monkeypatch)
    current_time = [100.0]
    analysis_store = AnalysisTransferStore(
        ttl_seconds=30,
        clock=lambda: current_time[0],
    )
    client = TestClient(main.create_app(analysis_store))
    actual = repository([component("API")])
    actual.analysis_id = "expired-analysis"
    actual.coverage = AnalysisCoverage(
        repository="octocat/drift-demo",
        branch="main",
        commit_id="commit-123",
    )
    analysis_store.store_snapshot(actual)
    current_time[0] += 31

    response = client.post(
        "/architecture-drift/suggest",
        json=analysis_reference(actual),
        headers=headers,
    )

    assert response.status_code == 404
    assert "unavailable or expired" in response.json()["detail"]


def test_drift_runs_have_unique_ids_and_retain_source_analysis_id(monkeypatch):
    headers = configure_analysis_access(monkeypatch)
    client = TestClient(main.create_app())
    actual = repository([component("API")])
    actual.analysis_id = "repository-run-123"
    actual.coverage = AnalysisCoverage(
        repository="owner/repo",
        branch="main",
        commit_id="commit-123",
    )
    payload = {"analysis": actual.model_dump(mode="json")}

    first = client.post("/architecture-drift/analyze", json=payload, headers=headers)
    second = client.post("/architecture-drift/analyze", json=payload, headers=headers)

    assert first.status_code == second.status_code == 200
    assert first.json()["analysis_id"] != second.json()["analysis_id"]
    assert first.json()["source_analysis_id"] == "repository-run-123"
    assert second.json()["source_analysis_id"] == "repository-run-123"
    assert first.json()["source_commit_id"] == "commit-123"
    assert [finding["id"] for finding in first.json()["findings"]] == [
        finding["id"] for finding in second.json()["findings"]
    ]


def test_missing_baseline_keeps_recovered_architecture_and_heuristic_drift():
    actual = repository([component("API"), component("Services")])
    actual.analysis_id = "repository-run-no-baseline"
    actual.architecture_analysis.relationships = [
        ArchitectureRelationship(
            source_component="API",
            target_component="Services",
            relationship_type="imports",
            label="API imports Services",
            evidence_count=1,
            supporting_files=["src/routes.py"],
        )
    ]

    result = ArchitectureDriftAnalyzer().analyze(actual)

    assert result.source_analysis_id == "repository-run-no-baseline"
    assert result.baseline_id is None
    assert [item.name for item in result.actual_architecture.components] == ["API", "Services"]
    assert result.actual_architecture.relationships[0].supporting_files == ["src/routes.py"]


def test_architecture_drift_api_preserves_distinct_directed_cycles(monkeypatch):
    headers = configure_analysis_access(monkeypatch)
    client = TestClient(main.create_app())
    relationships = [
        relationship("A", "B", "imports"),
        relationship("B", "C", "calls"),
        relationship("C", "A", "inherits"),
        relationship("A", "C", "references"),
        relationship("C", "B", "imports"),
        relationship("B", "A", "calls"),
    ]
    for relation, path in zip(
        relationships,
        ["z-ab.py", "a-bc.py", "m-ca.py", "q-ac.py", "x-cb.py", "y-ba.py"],
    ):
        relation.supporting_files = [path]
    actual = repository(
        [component("A"), component("B"), component("C")],
        relationships,
    )

    response = client.post(
        "/architecture-drift/analyze",
        json={"analysis": actual.model_dump(mode="json")},
        headers=headers,
    )

    assert response.status_code == 200
    payload = response.json()
    cycles = [
        finding
        for finding in payload["findings"]
        if finding["category"] == "circular_dependency"
    ]
    assert len(cycles) == 5
    assert len({finding["id"] for finding in cycles}) == 5
    assert all(finding["evidence_status"] == "available" for finding in cycles)
    assert all(
        set(finding["affected_files"])
        <= {"z-ab.py", "a-bc.py", "m-ca.py", "q-ac.py", "x-cb.py", "y-ba.py"}
        for finding in cycles
    )
    triangle_cycles = {
        finding["explanation"].split("Cyclic component path detected: ", 1)[1].split(". Relationship", 1)[0]
        for finding in cycles
        if len(finding["affected_files"]) == 3
    }
    assert triangle_cycles == {"A -> B -> C -> A", "A -> C -> B -> A"}
    assert {
        finding["explanation"].split("Cyclic component path detected: ", 1)[1]
        .split(". Relationship", 1)[0]: finding["source_file_path"]
        for finding in cycles
        if len(finding["affected_files"]) == 3
    } == {
        "A -> B -> C -> A": "z-ab.py",
        "A -> C -> B -> A": "q-ac.py",
    }
    assert payload["violation_count"] == len(payload["findings"])
    assert payload["drift_score"]["score"] == ArchitectureDriftAnalyzer()._score(
        [
            type("Finding", (), {
                "severity": finding["severity"],
                "target_component": finding["target_component"],
                "source_component": finding["source_component"],
                "evidence_status": finding["evidence_status"],
            })()
            for finding in payload["findings"]
        ]
    ).score


def test_baseline_requires_explicit_confirmation(monkeypatch):
    headers = configure_analysis_access(monkeypatch)
    client = TestClient(main.create_app())
    response = client.post(
        "/architecture-drift/baselines",
        json={
            "name": "Unconfirmed",
            "confirmed": False,
            "analysis": repository([component("API")]).model_dump(mode="json"),
        },
        headers=headers,
    )
    assert response.status_code == 400


def test_baseline_creation_rejects_no_recovered_components(monkeypatch):
    headers = configure_analysis_access(monkeypatch)
    client = TestClient(main.create_app())
    response = client.post(
        "/architecture-drift/baselines",
        json={
            "name": "Incomplete",
            "confirmed": True,
            "analysis": repository([]).model_dump(mode="json"),
        },
        headers=headers,
    )
    assert response.status_code == 400


def test_baseline_creation_serialization_and_retrieval(monkeypatch):
    headers = configure_analysis_access(monkeypatch)
    client = TestClient(main.create_app())
    created = client.post(
        "/architecture-drift/baselines",
        json={
            "name": "Confirmed baseline",
            "confirmed": True,
            "analysis": repository([component("API")]).model_dump(mode="json"),
            "branch": "main",
            "commit_id": "abc123",
        },
        headers=headers,
    )
    assert created.status_code == 201
    baseline_id = created.json()["baseline"]["baseline_id"]

    retrieved = client.get(
        f"/architecture-drift/baselines/{baseline_id}",
        headers=headers,
    )
    assert retrieved.status_code == 200
    assert retrieved.json()["confirmed"] is True
    assert retrieved.json()["repository"] == "octocat/drift-demo"


def test_baseline_retains_branch_and_commit_from_analysis_coverage(monkeypatch):
    headers = configure_analysis_access(monkeypatch)
    client = TestClient(main.create_app())
    analysis = repository([component("API")])
    analysis.coverage.branch = "release"
    analysis.coverage.commit_id = "commit-from-analysis"
    created = client.post(
        "/architecture-drift/baselines",
        json={
            "name": "Coverage metadata baseline",
            "confirmed": True,
            "analysis": analysis.model_dump(mode="json"),
        },
        headers=headers,
    )
    assert created.status_code == 201
    baseline = created.json()["baseline"]
    assert baseline["branch"] == "release"
    assert baseline["commit_id"] == "commit-from-analysis"


def test_duplicate_baseline_creation_returns_same_stable_id(monkeypatch):
    headers = configure_analysis_access(monkeypatch)
    client = TestClient(main.create_app())
    payload = {
        "name": "Stable",
        "confirmed": True,
        "analysis": repository([component("API")]).model_dump(mode="json"),
        "branch": "main",
        "commit_id": "abc123",
    }
    first = client.post("/architecture-drift/baselines", json=payload, headers=headers)
    second = client.post("/architecture-drift/baselines", json=payload, headers=headers)
    assert first.status_code == 201
    assert second.status_code == 201
    assert first.json()["baseline"]["baseline_id"] == second.json()["baseline"]["baseline_id"]


def test_compare_rejects_baseline_from_different_repository(monkeypatch):
    headers = configure_analysis_access(monkeypatch)
    client = TestClient(main.create_app())
    created = client.post(
        "/architecture-drift/baselines",
        json={
            "name": "Confirmed",
            "confirmed": True,
            "analysis": repository([component("API")]).model_dump(mode="json"),
        },
        headers=headers,
    )
    baseline_id = created.json()["baseline"]["baseline_id"]
    other = repository([component("API")])
    other.owner = "different-owner"
    response = client.post(
        "/architecture-drift/compare",
        json={
            "baseline_id": baseline_id,
            "analysis": other.model_dump(mode="json"),
        },
        headers=headers,
    )
    assert response.status_code == 409


def test_compare_missing_baseline_returns_404(monkeypatch):
    headers = configure_analysis_access(monkeypatch)
    client = TestClient(main.create_app())
    response = client.post(
        "/architecture-drift/compare",
        json={
            "baseline_id": "missing",
            "analysis": repository([component("API")]).model_dump(mode="json"),
        },
        headers=headers,
    )
    assert response.status_code == 404


def test_suggestion_is_not_confirmed(monkeypatch):
    headers = configure_analysis_access(monkeypatch)

    class UnavailableReasoningAgent:
        async def analyze(self, repository):
            class UnavailableResult:
                status = "unavailable"
                architecture_summary = ""
            return UnavailableResult()

    monkeypatch.setattr(
        "app.routers.architecture_drift.ReasoningAgent",
        UnavailableReasoningAgent,
    )
    client = TestClient(main.create_app())
    response = client.post(
        "/architecture-drift/suggest",
        json={"analysis": repository([component("API")]).model_dump(mode="json")},
        headers=headers,
    )
    assert response.status_code == 200
    assert response.json()["confirmed"] is False
    assert response.json()["suggested_architecture"]["components"]
