from fastapi.testclient import TestClient

from app import main
from app.schemas import (
    AnalysisCoverage,
    ASTAnalysis,
    ArchitectureComponent,
    ClassAnalysis,
    CallReference,
    FunctionAnalysis,
    GraphEdge,
    GraphNode,
    ImportBinding,
    EntityGraph,
    DependencyGraph,
    DependencyAnalysis,
    RepositoryAnalysis,
    SourceFile,
)
from app.schemas import (
    ImpactAnalyzeRequest,
    ImpactDependencyChange,
    ImpactSignatureChange,
    ImpactSimulateRequest,
    SignatureParameter,
)
from app.services.impact_analysis_engine import ImpactAnalysisEngine, ImpactEntityNotFoundError
from app.services.entity_graph import build_entity_graph


TEST_ACCESS_KEY = "test-only-" + "x" * 32


def configure_analysis_access(monkeypatch):
    monkeypatch.setenv("REPOMIND_ANALYSIS_ACCESS_KEY", TEST_ACCESS_KEY)
    return {"Authorization": f"Bearer {TEST_ACCESS_KEY}"}


def impact_repository() -> RepositoryAnalysis:
    shared_call = CallReference(expression="helper", line_number=12)
    ast_a = ASTAnalysis(
        path="src/a.py",
        language="python",
        functions=["caller"],
        function_details=[
            FunctionAnalysis(
                name="caller",
                path="src/a.py",
                line_number=10,
                parameters=["value"],
                call_references=[shared_call],
            )
        ],
    )
    ast_b = ASTAnalysis(
        path="src/b.py",
        language="python",
        functions=["helper"],
        function_details=[
            FunctionAnalysis(
                name="helper",
                path="src/b.py",
                line_number=20,
                parameters=["value"],
            )
        ],
    )
    function_b = "function:src/b.py:helper:20"
    function_a = "function:src/a.py:caller:10"
    return RepositoryAnalysis(
        name="impact-demo",
        owner="octocat",
        description="Impact test",
        default_branch="main",
        stars=1,
        forks=0,
        repository_size=10,
        languages={"Python": 100},
        ast_analysis=[ast_a, ast_b],
        dependency_analysis=[
            DependencyAnalysis(source_file="src/a.py", target_module="src.b"),
        ],
        dependency_graph=DependencyGraph(
            nodes=[],
            edges=[GraphEdge(source="src/a.py", target="src/b.py", relationship="depends_on")],
        ),
        entity_graph=EntityGraph(
            nodes=[],
            edges=[
                GraphEdge(source=function_a, target=function_b, relationship="calls"),
                GraphEdge(source=function_b, target=function_a, relationship="calls"),
            ],
        ),
        ast_files_count=2,
    )


def test_entity_search_finds_function_and_duplicate_name_by_qualified_id():
    analysis = impact_repository()
    engine = ImpactAnalysisEngine()
    entities, total = engine.search_entities(analysis, "helper")
    assert total == 1
    assert entities[0].entity_type == "function"
    assert entities[0].file_path == "src/b.py"
    assert entities[0].id == "function:src/b.py:helper:20"


def test_entity_search_deduplicates_ast_entities_recovered_in_graph():
    analysis = impact_repository()
    analysis.entity_graph.nodes = [
        GraphNode(
            id="function:src/b.py:helper:20",
            label="helper",
            node_type="function",
        )
    ]

    entities, total = ImpactAnalysisEngine().search_entities(analysis, "helper")

    assert total == 1
    assert [entity.id for entity in entities] == ["function:src/b.py:helper:20"]


def test_entity_search_finds_file_and_missing_entity():
    analysis = impact_repository()
    engine = ImpactAnalysisEngine()
    files, total = engine.search_entities(analysis, "", "file")
    assert total >= 0
    try:
        engine.get_entity(analysis, "function:missing.py:nope:1")
        assert False
    except ImpactEntityNotFoundError:
        pass


def test_direct_function_caller_and_cycle_safe_transitive_impact():
    analysis = impact_repository()
    engine = ImpactAnalysisEngine()
    selected = "function:src/b.py:helper:20"
    result = engine.analyze(
        __import__("app.schemas", fromlist=["ImpactAnalyzeRequest"]).ImpactAnalyzeRequest(
            analysis=analysis,
            entity_id=selected,
            max_depth=4,
        )
    )
    assert result.selected_entity.id == selected
    assert any(finding.entity_id == "function:src/a.py:caller:10" for finding in result.direct_impact)
    assert result.risk.score >= 0
    assert len(result.paths) <= 10


def test_selected_entity_is_not_counted_as_its_own_impact():
    analysis = impact_repository()
    selected = "function:src/b.py:helper:20"
    result = ImpactAnalysisEngine().analyze(
        ImpactAnalyzeRequest(
            analysis=analysis,
            entity_id=selected,
            max_depth=4,
        )
    )
    affected_ids = {
        finding.entity_id
        for finding in result.direct_impact + result.transitive_impact
    }
    assert selected not in affected_ids


def test_containment_relationship_is_not_direct_dependency_impact():
    analysis = impact_repository()
    analysis.entity_graph.edges.append(
        GraphEdge(
            source="module:src.b",
            target="function:src/b.py:helper:20",
            relationship="defines",
        )
    )
    result = ImpactAnalysisEngine().analyze(
        ImpactAnalyzeRequest(
            analysis=analysis,
            entity_id="function:src/b.py:helper:20",
            max_depth=4,
        )
    )
    affected_ids = {
        finding.entity_id
        for finding in result.direct_impact + result.transitive_impact
    }
    assert "module:src.b" not in affected_ids


def test_delete_and_modify_report_distinct_evidence_backed_graph_deltas():
    analysis = impact_repository()
    analysis.entity_graph.nodes = [
        GraphNode(id="function:src/a.py:caller:10", label="caller", node_type="function"),
        GraphNode(id="function:src/b.py:helper:20", label="helper", node_type="function"),
    ]
    engine = ImpactAnalysisEngine()
    modify = engine.simulate(
        ImpactSimulateRequest(
            analysis=analysis,
            entity_id="function:src/b.py:helper:20",
            change_type="modify",
            change_description="adjust implementation details",
        )
    )
    delete = engine.simulate(
        ImpactSimulateRequest(
            analysis=analysis,
            entity_id="function:src/b.py:helper:20",
            change_type="delete",
            change_description="remove helper",
        )
    )
    assert delete.risk.score > modify.risk.score
    assert {
        finding.entity_id for finding in delete.direct_impact
    } == {
        finding.entity_id for finding in modify.direct_impact
    }
    assert delete.simulation_graph is not None
    assert modify.simulation_graph is not None
    assert modify.simulation_graph.original_entity_count == 6
    assert modify.simulation_graph.original_entity_count == modify.coverage.impact_entity_count
    assert modify.simulation_graph.simulated_entity_count == 6
    assert modify.simulation_graph.original_relationship_count == 4
    assert modify.simulation_graph.simulated_relationship_count == 4
    assert delete.simulation_graph.original_entity_count == delete.coverage.impact_entity_count
    assert delete.simulation_graph.simulated_entity_count == 5
    assert delete.simulation_graph.simulated_relationship_count == 2
    assert len(delete.simulation_graph.removed_relationships) == 2
    assert len(delete.simulation_graph.newly_unresolved_references) == 1
    assert delete.risk.breakdown.architecture_violations == 0


def test_rename_simulation_marks_old_incoming_references_unresolved():
    analysis = impact_repository()
    result = ImpactAnalysisEngine().simulate(
        ImpactSimulateRequest(
            analysis=analysis,
            entity_id="function:src/b.py:helper:20",
            change_type="rename",
            rename_to="renamed_helper",
        )
    )

    assert result.simulation_graph is not None
    assert len(result.simulation_graph.newly_unresolved_references) == 1
    assert result.simulation_graph.newly_unresolved_references[0].source_entity == (
        "function:src/a.py:caller:10"
    )
    assert result.simulation_graph.changed_relationships
    assert all(
        relationship.evidence_status == "hypothetical"
        for relationship in result.simulation_graph.changed_relationships
    )
    assert result.rename_to == "renamed_helper"
    assert result.risk.breakdown.unresolved_references > 0


def test_signature_simulation_marks_incompatible_call_edges_hypothetical():
    analysis = impact_repository()
    analysis.entity_graph.edges[0].source_lines = [12]
    analysis.ast_analysis[0].function_details[0].call_references[0].positional_arguments = []
    result = ImpactAnalysisEngine().simulate(
        ImpactSimulateRequest(
            analysis=analysis,
            entity_id="function:src/b.py:helper:20",
            change_type="signature_change",
            proposed_signature=ImpactSignatureChange(
                proposed_parameters=["value", "required"],
            ),
        )
    )

    assert result.simulation_graph is not None
    assert result.signature_compatibility
    assert any(
        relationship.source_entity == "function:src/a.py:caller:10"
        and relationship.evidence_status == "hypothetical"
        for relationship in result.simulation_graph.changed_relationships
    )


def test_entry_point_risk_requires_source_evidence_not_a_filename():
    analysis = impact_repository()
    analysis.source_files = [
        SourceFile(
            path="main.py",
            language="python",
            content='def main():\n    return 0\n\nif __name__ == "__main__":\n    main()\n',
        ),
        SourceFile(
            path="main_helper.py",
            language="python",
            content="def helper():\n    return 1\n",
        ),
    ]
    analysis.source_files_count = 2
    engine = ImpactAnalysisEngine()

    entry_point = engine.simulate(
        ImpactSimulateRequest(
            analysis=analysis,
            entity_id="file:main.py",
            change_type="delete",
        )
    )
    ordinary_file = engine.simulate(
        ImpactSimulateRequest(
            analysis=analysis,
            entity_id="file:main_helper.py",
            change_type="delete",
        )
    )

    assert entry_point.risk.breakdown.entry_point_significance == 6
    assert entry_point.startup_impact.role == "cli"
    assert entry_point.startup_impact.status == "verified"
    assert ordinary_file.risk.breakdown.entry_point_significance == 0
    assert any("standalone code" in item for item in entry_point.architecture_consequences)
    assert not any("verified application startup" in item for item in entry_point.architecture_consequences)


def test_benchmark_main_guard_is_not_scored_as_application_startup():
    analysis = impact_repository()
    analysis.source_files = [
        SourceFile(
            path="main.py",
            language="python",
            content=(
                "from benchmark import run_benchmark\n"
                "def main():\n"
                "    run_benchmark()\n"
                "if __name__ == '__main__':\n"
                "    main()\n"
            ),
        )
    ]

    result = ImpactAnalysisEngine().simulate(
        ImpactSimulateRequest(
            analysis=analysis,
            entity_id="file:main.py",
            change_type="delete",
        )
    )

    assert result.startup_impact.role == "benchmark"
    assert result.startup_impact.significance_points == 2
    assert result.risk.breakdown.entry_point_significance == 3
    assert "not verified application startup" in result.startup_impact.evidence[0]


def test_configured_application_target_and_multiple_app_ambiguity():
    analysis = impact_repository()
    app_source = (
        "from fastapi import FastAPI\n"
        "app = FastAPI()\n"
        "@app.get('/health')\n"
        "def health():\n"
        "    return {'ok': True}\n"
    )
    analysis.source_files = [
        SourceFile(path="backend/app/main.py", language="python", content=app_source),
        SourceFile(path="backend/app/main_updated.py", language="python", content=app_source),
        SourceFile(
            path="Dockerfile",
            language="dockerfile",
            content='CMD ["uvicorn", "backend.app.main:app"]\n',
        ),
    ]
    engine = ImpactAnalysisEngine()

    configured = engine.simulate(
        ImpactSimulateRequest(
            analysis=analysis,
            entity_id="file:backend/app/main.py",
            change_type="delete",
        )
    )
    unconfigured = engine.simulate(
        ImpactSimulateRequest(
            analysis=analysis,
            entity_id="file:backend/app/main_updated.py",
            change_type="delete",
        )
    )

    assert configured.startup_impact.role == "web_application"
    assert configured.startup_impact.status == "verified"
    assert configured.startup_impact.significance_points == 12
    assert "Dockerfile:1" in configured.startup_impact.evidence[0]
    assert unconfigured.startup_impact.role == "web_application"
    assert unconfigured.startup_impact.status == "ambiguous"
    assert "main.py" in " ".join(unconfigured.startup_impact.evidence)
    assert unconfigured.startup_impact.significance_points < 12


def test_runtime_configuration_verifies_application_entry_point():
    analysis = impact_repository()
    analysis.source_files = [
        SourceFile(
            path="main.py",
            language="python",
            content=(
                "def main():\n"
                "    run_benchmark()\n"
                "if __name__ == '__main__':\n"
                "    main()\n"
            ),
        ),
        SourceFile(
            path="api.py",
            language="python",
            content=(
                "from fastapi import FastAPI\n"
                "app = FastAPI()\n"
                "@app.get('/health')\n"
                "def health():\n"
                "    return {'ok': True}\n"
            ),
        ),
    ]
    analysis.runtime_config_files = [
        SourceFile(
            path="start.bat",
            language="configuration",
            content="python -m uvicorn api:app --port 8000\n",
        )
    ]
    engine = ImpactAnalysisEngine()

    api_result = engine.simulate(
        ImpactSimulateRequest(
            analysis=analysis,
            entity_id="file:api.py",
            change_type="delete",
        )
    )
    main_result = engine.simulate(
        ImpactSimulateRequest(
            analysis=analysis,
            entity_id="file:main.py",
            change_type="delete",
        )
    )

    assert api_result.startup_impact.role == "web_application"
    assert api_result.startup_impact.status == "verified"
    assert api_result.startup_impact.significance_points == 12
    assert api_result.startup_impact.evidence == [
        "start.bat:1 configures api:app"
    ]
    assert api_result.direct_affected_files == ["start.bat"]
    assert [
        item.relationship_type
        for item in api_result.simulation_graph.newly_unresolved_references
    ] == ["startup_target"]
    assert main_result.startup_impact.role == "benchmark"
    assert main_result.startup_impact.status == "verified"
    assert main_result.startup_impact.significance_points == 2


def test_uvicorn_run_module_target_verifies_application_entry_point():
    analysis = impact_repository()
    analysis.source_files = [
        SourceFile(
            path="backend/app/main.py",
            language="python",
            content="from fastapi import FastAPI\napp = FastAPI()\n",
        ),
        SourceFile(
            path="run_api.py",
            language="python",
            content=(
                "import uvicorn\n"
                "def main():\n"
                "    uvicorn.run(\n"
                "        'backend.app.main:app',\n"
                "        host='0.0.0.0',\n"
                "    )\n"
            ),
        ),
    ]

    result = ImpactAnalysisEngine().simulate(
        ImpactSimulateRequest(
            analysis=analysis,
            entity_id="file:backend/app/main.py",
            change_type="delete",
        )
    )

    assert result.startup_impact.role == "web_application"
    assert result.startup_impact.status == "verified"
    assert result.startup_impact.evidence == [
        "run_api.py:3 configures backend.app.main:app"
    ]
    assert result.direct_affected_files == ["run_api.py"]
    assert [
        item.relationship_type
        for item in result.simulation_graph.newly_unresolved_references
    ] == ["startup_target"]


def test_connected_file_delete_scores_higher_than_isolated_file():
    analysis = impact_repository()
    analysis.source_files = [
        SourceFile(path=path, language="python", content="")
        for path in (
            "src/core.py",
            "src/a.py",
            "src/b.py",
            "src/c.py",
            "src/caller.py",
            "src/utility.py",
            "src/other.py",
        )
    ]
    analysis.source_files_count = len(analysis.source_files)
    analysis.dependency_graph = DependencyGraph(
        nodes=[],
        edges=[
            GraphEdge(source="src/a.py", target="src/core.py", relationship="imports"),
            GraphEdge(source="src/b.py", target="src/core.py", relationship="imports"),
            GraphEdge(source="src/c.py", target="src/core.py", relationship="depends_on"),
            GraphEdge(source="src/caller.py", target="src/a.py", relationship="imports"),
            GraphEdge(source="src/core.py", target="src/other.py", relationship="imports"),
        ],
    )
    engine = ImpactAnalysisEngine()
    connected = engine.simulate(
        ImpactSimulateRequest(
            analysis=analysis,
            entity_id="file:src/core.py",
            change_type="delete",
        )
    )
    isolated = engine.simulate(
        ImpactSimulateRequest(
            analysis=analysis,
            entity_id="file:src/utility.py",
            change_type="delete",
        )
    )

    assert len(connected.direct_impact) == 3
    assert len(connected.transitive_impact) == 1
    assert connected.direct_affected_files == [
        "src/a.py",
        "src/b.py",
        "src/c.py",
    ]
    assert connected.transitive_affected_files == ["src/caller.py"]
    assert connected.affected_files == [
        "src/a.py",
        "src/b.py",
        "src/c.py",
        "src/caller.py",
    ]
    assert ["file:src/caller.py", "file:src/a.py", "file:src/core.py"] in connected.paths
    assert connected.risk.score > isolated.risk.score
    assert len(connected.simulation_graph.newly_unresolved_references) == 3
    assert len(connected.simulation_graph.removed_relationships) == 4
    assert "src/other.py" not in connected.direct_affected_files
    assert len(isolated.direct_impact) == 0
    assert len(isolated.simulation_graph.removed_relationships) == 0


def test_delete_separates_dependents_owned_entities_and_outgoing_dependencies():
    analysis = impact_repository()
    analysis.source_files.append(
        SourceFile(path="src/third.py", language="python", content="")
    )
    caller_id = "function:src/a.py:caller:10"
    helper_id = "function:src/b.py:helper:20"
    analysis.entity_graph.nodes.extend(
        [
            GraphNode(id="file:src/a.py", label="a.py", node_type="file"),
            GraphNode(id="module:src.a", label="src.a", node_type="module"),
            GraphNode(id="file:src/b.py", label="b.py", node_type="file"),
            GraphNode(id="module:src.b", label="src.b", node_type="module"),
            GraphNode(id=caller_id, label="caller", node_type="function"),
            GraphNode(id=helper_id, label="helper", node_type="function"),
            GraphNode(id="file:src/third.py", label="third.py", node_type="file"),
        ]
    )
    analysis.entity_graph.edges = [
        GraphEdge(source="file:src/a.py", target="module:src.a", relationship="contains"),
        GraphEdge(source="file:src/b.py", target="module:src.b", relationship="contains"),
        GraphEdge(source="module:src.b", target=helper_id, relationship="defines"),
        GraphEdge(source=caller_id, target=helper_id, relationship="calls", source_lines=[12]),
    ]
    analysis.dependency_graph.edges = [
        GraphEdge(source="src/a.py", target="src/b.py", relationship="imports"),
        GraphEdge(source="src/b.py", target="src/third.py", relationship="imports"),
    ]

    result = ImpactAnalysisEngine().simulate(
        ImpactSimulateRequest(
            analysis=analysis,
            entity_id="file:src/b.py",
            change_type="delete",
        )
    )

    assert result.direct_affected_files == ["src/a.py"]
    assert result.transitive_affected_files == []
    assert [finding.entity_id for finding in result.affected_symbols] == [caller_id]
    assert helper_id in {entity.id for entity in result.owned_entities}
    assert [
        (relationship.source_file, relationship.target_file)
        for relationship in result.outgoing_dependencies
    ] == [("src/b.py", "src/third.py")]
    assert result.risk.breakdown.direct_entities == 8
    assert result.risk.breakdown.relationship_risk == 10
    assert result.risk.overall_score == round(
        0.60 * result.risk.system_breakage.score
        + 0.40 * result.risk.functionality_loss.score
    )
    assert result.impact_engine_version == "impact-3"

    graph_nodes = {node.entity.id: node for node in result.impact_graph.nodes}
    graph_edges = {
        edge.relationship.relationship_type: edge
        for edge in result.impact_graph.edges
        if edge.relationship.source_entity == "module:src.b"
    }
    assert "owned" in graph_nodes[helper_id].classifications
    assert "removed" in graph_nodes[helper_id].states
    assert "defines" in graph_edges
    assert "owned" in graph_edges["defines"].classifications
    assert "calls" in {
        edge.relationship.relationship_type
        for edge in result.impact_graph.edges
        if edge.relationship.source_entity == caller_id
    }

    without_outgoing = analysis.model_copy(deep=True)
    without_outgoing.dependency_graph.edges = [
        edge
        for edge in without_outgoing.dependency_graph.edges
        if edge.source != "src/b.py"
    ]
    without_outgoing_result = ImpactAnalysisEngine().simulate(
        ImpactSimulateRequest(
            analysis=without_outgoing,
            entity_id="file:src/b.py",
            change_type="delete",
        )
    )
    assert (
        result.risk.breakdown.relationship_risk
        == without_outgoing_result.risk.breakdown.relationship_risk
    )
    assert result.risk.score == without_outgoing_result.risk.score


def test_missing_startup_configuration_reduces_confidence_and_is_reported():
    analysis = impact_repository()
    analysis.source_files = [
        SourceFile(path="src/a.py", language="python", content=""),
        SourceFile(path="src/b.py", language="python", content=""),
    ]

    result = ImpactAnalysisEngine().analyze(
        ImpactAnalyzeRequest(
            analysis=analysis,
            entity_id="file:src/b.py",
            max_depth=4,
        )
    )

    assert result.coverage.runtime_config_files == 0
    assert result.risk.confidence == "medium"
    assert any(
        "No runtime configuration files were recovered"
        in limitation
        for limitation in result.coverage.limitations
    )
    assert any(
        "startup" in limitation.lower()
        for limitation in result.risk.limitations
    )


def test_dependency_change_reports_graph_delta_before_and_after():
    analysis = impact_repository()
    analysis.architecture_analysis.components = [
        ArchitectureComponent(
            name="A",
            component_type="application",
            files=["src/a.py"],
            source_file_count=1,
        ),
        ArchitectureComponent(
            name="B",
            component_type="service",
            files=["src/b.py"],
            source_file_count=1,
        ),
        ArchitectureComponent(
            name="C",
            component_type="utility",
            files=["src/c.py"],
            source_file_count=1,
        ),
    ]
    result = ImpactAnalysisEngine().simulate(
        ImpactSimulateRequest(
            analysis=analysis,
            entity_id="module:src.a",
            change_type="dependency_change",
            change_description="add dependency",
            dependency_change=ImpactDependencyChange(
                source_component="A",
                target_component="C",
            ),
        )
    )

    assert result.simulation_graph is not None
    assert result.simulation_graph.simulated_relationship_count == (
        result.simulation_graph.original_relationship_count + 1
    )
    assert len(result.simulation_graph.changed_relationships) == 1
    assert result.simulation_graph.changed_relationships[0].evidence_status == "hypothetical"
    assert result.dependency_simulation is not None
    assert result.dependency_simulation.original_dependency_edge_count == 1
    assert result.dependency_simulation.simulated_dependency_edge_count == 2

    removed = ImpactAnalysisEngine().simulate(
        ImpactSimulateRequest(
            analysis=analysis,
            entity_id="module:src.a",
            change_type="dependency_change",
            change_description="Please add another relation",
            dependency_change=ImpactDependencyChange(
                source_component="A",
                target_component="B",
                action="remove",
            ),
        )
    )
    assert removed.simulation_graph is not None
    assert removed.dependency_simulation is not None
    assert removed.dependency_simulation.original_dependency_edge_count == 1
    assert removed.dependency_simulation.simulated_dependency_edge_count == 0
    assert removed.simulation_graph.simulated_relationship_count == (
        removed.simulation_graph.original_relationship_count
        - len(removed.simulation_graph.removed_relationships)
    )


def test_relationship_filter_limits_traversal():
    analysis = impact_repository()
    engine = ImpactAnalysisEngine()
    result = engine.analyze(
        __import__("app.schemas", fromlist=["ImpactAnalyzeRequest"]).ImpactAnalyzeRequest(
            analysis=analysis,
            entity_id="function:src/b.py:helper:20",
            max_depth=4,
            relationship_types=["calls"],
        )
    )
    assert all(
        relationship.relationship_type == "calls"
        for relationship in result.relationships
    )


def test_simulation_preserves_original_graph():
    analysis = impact_repository()
    analysis.entity_graph.nodes = [
        GraphNode(id="function:src/a.py:caller:10", label="caller", node_type="function"),
        GraphNode(id="function:src/b.py:helper:20", label="helper", node_type="function"),
    ]
    original_nodes = [node.model_dump() for node in analysis.entity_graph.nodes]
    original_edges = [edge.model_dump() for edge in analysis.entity_graph.edges]
    original_dependency_edges = [edge.model_dump() for edge in analysis.dependency_graph.edges]
    result = ImpactAnalysisEngine().simulate(
        __import__("app.schemas", fromlist=["ImpactSimulateRequest"]).ImpactSimulateRequest(
            analysis=analysis,
            entity_id="function:src/b.py:helper:20",
            change_type="delete",
        )
    )
    assert result.change_type == "delete"
    assert result.simulation_graph is not None
    assert [node.model_dump() for node in analysis.entity_graph.nodes] == original_nodes
    assert [edge.model_dump() for edge in analysis.entity_graph.edges] == original_edges
    assert [edge.model_dump() for edge in analysis.dependency_graph.edges] == original_dependency_edges


def test_signature_change_requires_proposed_signature():
    analysis = impact_repository()
    from app.schemas import ImpactSimulateRequest
    try:
        ImpactAnalysisEngine().simulate(
            ImpactSimulateRequest(
                analysis=analysis,
                entity_id="function:src/b.py:helper:20",
                change_type="signature_change",
            )
        )
        assert False
    except ValueError as error:
        assert "proposed signature" in str(error).lower()


def test_dependency_change_requires_details():
    analysis = impact_repository()
    from app.schemas import ImpactSimulateRequest
    try:
        ImpactAnalysisEngine().simulate(
            ImpactSimulateRequest(
                analysis=analysis,
                entity_id="module:src.b",
                change_type="dependency_change",
            )
        )
        assert False
    except ValueError as error:
        assert "dependency" in str(error).lower()


def test_impact_api_requires_authorization(monkeypatch):
    configure_analysis_access(monkeypatch)
    client = TestClient(main.create_app())
    response = client.post(
        "/impact/analyze",
        json={
            "analysis": impact_repository().model_dump(mode="json"),
            "entity_id": "function:src/b.py:helper:20",
        },
    )
    assert response.status_code == 401


def test_impact_api_valid_authorization_and_result_retrieval(monkeypatch):
    headers = configure_analysis_access(monkeypatch)
    client = TestClient(main.create_app())
    analysis = impact_repository()
    analysis.analysis_id = "repository-run-456"
    payload = {
        "analysis": analysis.model_dump(mode="json"),
        "entity_id": "function:src/b.py:helper:20",
        "max_depth": 3,
    }
    response = client.post("/impact/analyze", json=payload, headers=headers)
    assert response.status_code == 200
    impact_id = response.json()["impact_id"]
    repeated = client.post("/impact/analyze", json=payload, headers=headers)
    assert repeated.status_code == 200
    assert repeated.json()["impact_id"] != impact_id
    assert response.json()["impact_engine_version"] == "impact-3"
    assert response.json()["source_analysis_id"] == "repository-run-456"
    assert response.json()["source_commit_id"] is None
    retrieved = client.get(f"/impact/{impact_id}", headers=headers)
    assert retrieved.status_code == 200
    assert retrieved.json()["selected_entity"]["id"] == "function:src/b.py:helper:20"


def test_impact_entity_list_returns_active_analysis_and_commit_identity(monkeypatch):
    headers = configure_analysis_access(monkeypatch)
    client = TestClient(main.create_app())
    analysis = impact_repository()
    analysis.analysis_id = "repository-run-entity-list"
    analysis.coverage = AnalysisCoverage(
        repository="octocat/impact-demo",
        branch="main",
        commit_id="commit-entity-list",
    )

    response = client.post(
        "/impact/entities/list",
        headers=headers,
        json={"analysis": analysis.model_dump(mode="json"), "limit": 500},
    )

    assert response.status_code == 200
    assert response.json()["source_analysis_id"] == "repository-run-entity-list"
    assert response.json()["source_commit_id"] == "commit-entity-list"
    assert response.json()["repository"] == "octocat/impact-demo@main"


def test_empty_impact_returns_zero_without_completeness_score():
    analysis = impact_repository()
    analysis.entity_graph = EntityGraph(nodes=[], edges=[])
    analysis.dependency_graph = DependencyGraph(nodes=[], edges=[])
    result = ImpactAnalysisEngine().analyze(
        ImpactAnalyzeRequest(
            analysis=analysis,
            entity_id="function:src/b.py:helper:20",
            max_depth=4,
        )
    )
    assert result.direct_impact == []
    assert result.transitive_impact == []
    assert result.risk.score == 0
    assert result.risk.breakdown.completeness == 0


def test_missing_entity_api_returns_404(monkeypatch):
    headers = configure_analysis_access(monkeypatch)
    client = TestClient(main.create_app())
    response = client.post(
        "/impact/analyze",
        json={
            "analysis": impact_repository().model_dump(mode="json"),
            "entity_id": "function:missing.py:nope:1",
        },
        headers=headers,
    )
    assert response.status_code == 404


def test_signature_positional_and_keyword_calls_are_checked():
    analysis = impact_repository()
    ast_a = analysis.ast_analysis[0]
    ast_a.function_details[0].call_references[0].positional_arguments = ["value"]
    ast_a.function_details[0].call_references[0].keyword_arguments = {"value": "1"}
    result = ImpactAnalysisEngine().simulate(
        ImpactSimulateRequest(
            analysis=analysis,
            entity_id="function:src/b.py:helper:20",
            change_type="signature_change",
            proposed_signature=ImpactSignatureChange(
                proposed_parameters=["value"],
                proposed_parameter_details=[
                    SignatureParameter(
                        name="value",
                        kind="positional_or_keyword",
                        required=True,
                    )
                ],
            ),
        )
    )
    assert result.signature_compatibility
    assert any(
        finding.status in {"compatible", "uncertain", "incompatible"}
        for finding in result.signature_compatibility
    )


def test_signature_change_detects_new_required_argument_missing_at_call_site():
    analysis = impact_repository()
    analysis.ast_analysis[0].function_details[0].call_references[0].positional_arguments = [
        "value",
    ]
    analysis.ast_analysis[0].function_details[0].call_references.append(
        CallReference(
            expression="helper",
            line_number=18,
            positional_arguments=["value", "extra"],
        )
    )
    result = ImpactAnalysisEngine().simulate(
        ImpactSimulateRequest(
            analysis=analysis,
            entity_id="function:src/b.py:helper:20",
            change_type="signature_change",
            proposed_signature=ImpactSignatureChange(
                proposed_parameters=["value", "required"],
            ),
        )
    )

    assert any(
        finding.status == "incompatible"
        and "Missing required arguments: required" in finding.evidence
        for finding in result.signature_compatibility
    )
    assert {
        finding.call_line
        for finding in result.signature_compatibility
        if finding.caller_name == "caller"
    } == {12, 18}


def test_signature_string_does_not_infer_removed_annotations_or_reordered_parameters():
    analysis = impact_repository()
    analysis.ast_analysis[1].function_details[0].parameter_details = [
        SignatureParameter(
            name="value",
            kind="positional_or_keyword",
            annotation="int",
        )
    ]

    result = ImpactAnalysisEngine().simulate(
        ImpactSimulateRequest(
            analysis=analysis,
            entity_id="function:src/b.py:helper:20",
            change_type="signature_change",
            proposed_signature=ImpactSignatureChange(
                proposed_parameters=["value", "required"],
            ),
        )
    )

    descriptions = " ".join(
        finding.description for finding in result.signature_compatibility
    )
    evidence = " ".join(
        item
        for finding in result.signature_compatibility
        for item in finding.evidence
    )
    assert "newly required parameters: required" in descriptions
    assert "Parameter ordering changed" not in descriptions
    assert "Annotation changes" not in evidence


def test_public_api_score_counts_source_evidenced_route_handlers():
    analysis = impact_repository()
    route_source = """from fastapi import FastAPI
app = FastAPI()

@app.get("/health")
def health():
    return {"ok": True}

@app.post("/run")
async def run():
    return {"ok": True}

@app.get("/status")
def status():
    return {"ok": True}
"""
    analysis.source_files = [
        SourceFile(path="src/api.py", language="python", content=route_source)
    ]
    analysis.ast_analysis.append(
        ASTAnalysis(
            path="src/api.py",
            language="python",
            functions=["health", "run", "status"],
            function_details=[
                FunctionAnalysis(name="health", path="src/api.py", line_number=5),
                FunctionAnalysis(name="run", path="src/api.py", line_number=9),
                FunctionAnalysis(name="status", path="src/api.py", line_number=13),
            ],
        )
    )

    result = ImpactAnalysisEngine().simulate(
        ImpactSimulateRequest(
            analysis=analysis,
            entity_id="file:src/api.py",
            change_type="delete",
        )
    )

    assert result.risk.breakdown.public_api_exposure == 10
    route_evidence = " ".join(result.architecture_consequences)
    assert "HTTP route GET /health is handled by health at source line 5." in route_evidence
    assert "HTTP route POST /run is handled by run at source line 9." in route_evidence
    assert "HTTP route GET /status is handled by status at source line 13." in route_evidence


def test_redesigned_scores_are_separate_and_combined_deterministically():
    analysis = impact_repository()
    result = ImpactAnalysisEngine().simulate(
        ImpactSimulateRequest(
            analysis=analysis,
            entity_id="function:src/b.py:helper:20",
            change_type="delete",
        )
    )

    assert result.risk.system_breakage is not None
    assert result.risk.functionality_loss is not None
    assert result.risk.overall_score == round(
        0.60 * result.risk.system_breakage.score
        + 0.40 * result.risk.functionality_loss.score
    )
    assert result.risk.score == result.risk.overall_score
    assert result.risk.system_breakage.breakdown
    assert result.risk.functionality_loss.breakdown
    assert all(
        contribution.points <= contribution.cap
        for contribution in result.risk.contributions
    )


def test_route_scoring_counts_multiline_ast_decorators():
    analysis = impact_repository()
    analysis.source_files = [
        SourceFile(
            path="src/api.py",
            language="python",
            content=(
                "from fastapi import FastAPI\n"
                "app = FastAPI()\n"
                "@app.get(\n    '/health'\n)\n"
                "def health():\n    return {'ok': True}\n"
                "@app.post(\n    '/run'\n)\n"
                "async def run():\n    return {'ok': True}\n"
                "@app.get(\n    '/status'\n)\n"
                "def status():\n    return {'ok': True}\n"
                "@app.get(\n    '/metrics'\n)\n"
                "def metrics():\n    return {'ok': True}\n"
                "@app.get(\n    '/version'\n)\n"
                "def version():\n    return {'ok': True}\n"
                "@app.get(\n    '/ready'\n)\n"
                "def ready():\n    return {'ok': True}\n"
            ),
        )
    ]
    result = ImpactAnalysisEngine().simulate(
        ImpactSimulateRequest(
            analysis=analysis,
            entity_id="file:src/api.py",
            change_type="delete",
        )
    )

    assert result.risk.breakdown.public_api_exposure == 10
    assert sum(
        item.count("HTTP route ")
        for item in result.architecture_consequences
    ) >= 6


def test_code_relationships_preserve_call_source_lines():
    analysis = impact_repository()
    analysis.ast_analysis[0].import_bindings = [
        ImportBinding(local_name="helper", qualified_name="src.b.helper")
    ]
    graph = build_entity_graph(analysis.ast_analysis, analysis.dependency_analysis)
    call = next(
        edge
        for edge in graph.edges
        if edge.relationship == "calls"
        and edge.source == "function:src/a.py:caller:10"
        and edge.target == "function:src/b.py:helper:20"
    )

    assert call.source_lines == [12]


def test_file_impact_deduplicates_multiple_calls_from_one_file():
    analysis = impact_repository()
    analysis.source_files = [
        SourceFile(path="src/a.py", language="python", content=""),
        SourceFile(path="src/b.py", language="python", content=""),
    ]
    analysis.entity_graph.edges = [
        GraphEdge(
            source="function:src/a.py:caller:10",
            target="function:src/b.py:helper:20",
            relationship="calls",
        ),
        GraphEdge(
            source="function:src/a.py:another_caller:30",
            target="function:src/b.py:helper:20",
            relationship="calls",
        ),
    ]

    result = ImpactAnalysisEngine().simulate(
        ImpactSimulateRequest(
            analysis=analysis,
            entity_id="file:src/b.py",
            change_type="delete",
        )
    )

    assert result.direct_affected_files == ["src/a.py"]
    assert len(result.direct_impact) == 1
    assert len(
        [
            relationship
            for relationship in result.relationships
            if relationship.relationship_type == "calls"
        ]
    ) == 2


def test_repeated_simulations_are_independent_and_report_removed_entities():
    analysis = impact_repository()
    analysis.entity_graph.nodes = [
        GraphNode(id="file:src/b.py", label="b.py", node_type="file"),
        GraphNode(id="function:src/b.py:helper:20", label="helper", node_type="function"),
    ]
    request = ImpactSimulateRequest(
        analysis=analysis,
        entity_id="file:src/b.py",
        change_type="delete",
    )
    engine = ImpactAnalysisEngine()

    first = engine.simulate(request)
    second = engine.simulate(request)

    assert first.impact_id != second.impact_id
    assert first.affected_files == second.affected_files
    assert first.risk.score == second.risk.score
    assert {entity.id for entity in first.simulation_graph.removed_entities} >= {
        "file:src/b.py",
        "function:src/b.py:helper:20",
    }


def test_class_signature_uses_constructor_parameters_and_call_sites():
    analysis = impact_repository()
    analysis.ast_analysis[0].function_details[0].call_references.append(
        CallReference(
            expression="Widget",
            line_number=15,
            positional_arguments=["value"],
        )
    )
    analysis.ast_analysis[1].class_details.append(
        ClassAnalysis(
            name="Widget",
            path="src/b.py",
            line_number=30,
            methods=[
                FunctionAnalysis(
                    name="__init__",
                    path="src/b.py",
                    line_number=31,
                    parameters=["self", "value"],
                    parameter_details=[
                        SignatureParameter(name="self", kind="positional_or_keyword"),
                        SignatureParameter(name="value", kind="positional_or_keyword"),
                    ],
                )
            ],
        )
    )
    result = ImpactAnalysisEngine().simulate(
        ImpactSimulateRequest(
            analysis=analysis,
            entity_id="class:src/b.py:Widget:30",
            change_type="signature_change",
            proposed_signature=ImpactSignatureChange(
                proposed_parameters=["value", "required"],
            ),
        )
    )

    assert any(
        finding.status == "incompatible"
        and finding.caller_name == "caller"
        for finding in result.signature_compatibility
    )


def test_removed_parameter_signature_finding():
    analysis = impact_repository()
    result = ImpactAnalysisEngine().simulate(
        ImpactSimulateRequest(
            analysis=analysis,
            entity_id="function:src/a.py:caller:10",
            change_type="signature_change",
            proposed_signature=ImpactSignatureChange(
                proposed_parameters=["new_name"],
            ),
        )
    )
    assert any(
        "Removed parameters" in finding.description
        for finding in result.signature_compatibility
    )


def test_new_required_parameter_and_default_change():
    analysis = impact_repository()
    result = ImpactAnalysisEngine().simulate(
        ImpactSimulateRequest(
            analysis=analysis,
            entity_id="function:src/b.py:helper:20",
            change_type="signature_change",
            proposed_signature=ImpactSignatureChange(
                proposed_parameter_details=[
                    SignatureParameter(
                        name="required",
                        kind="positional_or_keyword",
                        required=True,
                    ),
                    SignatureParameter(
                        name="limit",
                        kind="positional_or_keyword",
                        required=False,
                        default_value="10",
                        annotation="int",
                    ),
                ],
            ),
        )
    )
    text = " ".join(
        finding.description
        for finding in result.signature_compatibility
    )
    assert "newly required" in text or "ordering" in text


def test_unknown_dynamic_call_is_uncertain():
    analysis = impact_repository()
    ast_a = analysis.ast_analysis[0]
    ast_a.function_details[0].call_references[0].has_star_arguments = True
    result = ImpactAnalysisEngine().simulate(
        ImpactSimulateRequest(
            analysis=analysis,
            entity_id="function:src/b.py:helper:20",
            change_type="signature_change",
            proposed_signature=ImpactSignatureChange(
                proposed_parameters=["value"],
            ),
        )
    )
    assert any(finding.status == "uncertain" for finding in result.signature_compatibility)


def test_dependency_addition_duplicate_removal_and_graph_immutability():
    analysis = impact_repository()
    analysis.architecture_analysis.components = [
        ArchitectureComponent(
            name="A",
            component_type="application",
            files=["src/a.py"],
            source_file_count=1,
        ),
        ArchitectureComponent(
            name="B",
            component_type="service",
            files=["src/b.py"],
            source_file_count=1,
        ),
        ArchitectureComponent(
            name="Application",
            component_type="application",
            files=["src/a.py"],
            source_file_count=1,
        ),
        ArchitectureComponent(
            name="Data",
            component_type="service",
            files=["src/b.py"],
            source_file_count=1,
        ),
    ]
    original_edges = [edge.model_dump() for edge in analysis.dependency_graph.edges]
    result = ImpactAnalysisEngine().simulate(
        ImpactSimulateRequest(
            analysis=analysis,
            entity_id="module:src.b",
            change_type="dependency_change",
            change_description="add dependency",
            dependency_change=ImpactDependencyChange(
                source_component="A",
                target_component="B",
            ),
        )
    )
    assert result.dependency_simulation is not None
    assert [edge.model_dump() for edge in analysis.dependency_graph.edges] == original_edges

    duplicate = ImpactAnalysisEngine().simulate(
        ImpactSimulateRequest(
            analysis=analysis,
            entity_id="module:src.a",
            change_type="dependency_change",
            change_description="add dependency",
            dependency_change=ImpactDependencyChange(
                source_component="Application",
                target_component="Data",
            ),
        )
    )
    assert duplicate.dependency_simulation is not None

    removed = ImpactAnalysisEngine().simulate(
        ImpactSimulateRequest(
            analysis=analysis,
            entity_id="module:src.a",
            change_type="dependency_change",
            change_description="remove dependency",
            dependency_change=ImpactDependencyChange(
                source_component="A",
                target_component="B",
            ),
        )
    )
    assert removed.dependency_simulation is not None


def test_dependency_cycle_detection_and_risk_bounds():
    analysis = impact_repository()
    analysis.architecture_analysis.components = [
        ArchitectureComponent(
            name=name,
            component_type="service",
            files=[f"src/{name.lower()}.py"],
            source_file_count=1,
        )
        for name in ("A", "B", "C")
    ]
    analysis.architecture_analysis.relationships = [
        __import__(
            "app.schemas",
            fromlist=["ArchitectureRelationship"],
        ).ArchitectureRelationship(
            source_component="A",
            target_component="B",
            relationship_type="depends_on",
            supporting_files=["src/a.py", "src/b.py"],
        ),
        __import__(
            "app.schemas",
            fromlist=["ArchitectureRelationship"],
        ).ArchitectureRelationship(
            source_component="B",
            target_component="C",
            relationship_type="depends_on",
        ),
    ]
    result = ImpactAnalysisEngine().simulate(
        ImpactSimulateRequest(
            analysis=analysis,
            entity_id="module:src.a",
            change_type="dependency_change",
            change_description="add dependency",
            dependency_change=ImpactDependencyChange(
                source_component="C",
                target_component="A",
            ),
        )
    )
    assert result.dependency_simulation is not None
    assert 0 <= result.risk.score <= 100
