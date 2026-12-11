import re
from datetime import datetime, timezone

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


GITHUB_REPOSITORY_URL = re.compile(
    r"^https://github\.com/[A-Za-z0-9-]+/[A-Za-z0-9_.-]+$"
)


class AnalyzeRequest(BaseModel):
    repository_url: str = Field(
        ...,
        max_length=200,
        examples=["https://github.com/fastapi/fastapi"],
    )

    @field_validator("repository_url")
    @classmethod
    def validate_repository_url(cls, value: str) -> str:
        if not GITHUB_REPOSITORY_URL.fullmatch(value):
            raise ValueError(
                "repository_url must match https://github.com/<owner>/<repository>"
            )
        return value


class RepositoryStructureItem(BaseModel):
    path: str
    type: str
    size: int | None = None


class SourceFile(BaseModel):
    path: str
    language: str
    content: str


class ImportBinding(BaseModel):
    local_name: str
    qualified_name: str


class SignatureParameter(BaseModel):
    name: str
    kind: str
    required: bool = True
    default_value: str | None = None
    annotation: str | None = None


class CallReference(BaseModel):
    expression: str
    line_number: int
    positional_arguments: list[str] = Field(default_factory=list)
    keyword_arguments: dict[str, str] = Field(default_factory=dict)
    has_star_arguments: bool = False
    has_keyword_unpacking: bool = False


class BaseReference(BaseModel):
    expression: str
    line_number: int


class FunctionAnalysis(BaseModel):
    name: str
    path: str
    line_number: int
    parameters: list[str] = Field(default_factory=list)
    parameter_details: list[SignatureParameter] = Field(default_factory=list)
    return_annotation: str | None = None
    call_references: list[CallReference] = Field(default_factory=list)


class ClassAnalysis(BaseModel):
    name: str
    path: str
    line_number: int
    methods: list[FunctionAnalysis] = Field(default_factory=list)
    base_references: list[BaseReference] = Field(
        default_factory=list,
        exclude=True,
    )


class ASTAnalysis(BaseModel):
    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "path": "app/services/users.py",
                "language": "python",
                "imports": ["app.models.user"],
                "classes": ["UserService"],
                "functions": ["build_user"],
                "function_details": [
                    {
                        "name": "build_user",
                        "path": "app/services/users.py",
                        "line_number": 8,
                        "parameters": ["name"],
                    }
                ],
                "class_details": [
                    {
                        "name": "UserService",
                        "path": "app/services/users.py",
                        "line_number": 12,
                        "methods": [
                            {
                                "name": "get_user",
                                "path": "app/services/users.py",
                                "line_number": 13,
                                "parameters": ["self", "user_id"],
                            }
                        ],
                    }
                ],
            }
        }
    )

    path: str
    language: str
    imports: list[str] = Field(default_factory=list)
    classes: list[str] = Field(default_factory=list)
    functions: list[str] = Field(default_factory=list)
    function_details: list[FunctionAnalysis] = Field(default_factory=list)
    class_details: list[ClassAnalysis] = Field(default_factory=list)
    import_bindings: list[ImportBinding] = Field(default_factory=list)
    syntax_error: bool = Field(default=False, exclude=True)


class DependencyAnalysis(BaseModel):
    source_file: str
    target_module: str


class GraphNode(BaseModel):
    id: str
    label: str
    node_type: str


class GraphEdge(BaseModel):
    source: str
    target: str
    relationship: str = "depends_on"
    source_lines: list[int] = Field(default_factory=list)


class DependencyGraph(BaseModel):
    nodes: list[GraphNode] = Field(default_factory=list)
    edges: list[GraphEdge] = Field(default_factory=list)


class EntityGraph(BaseModel):
    nodes: list[GraphNode] = Field(default_factory=list)
    edges: list[GraphEdge] = Field(default_factory=list)


class ArchitectureComponent(BaseModel):
    id: str | None = None
    name: str
    component_type: str
    files: list[str] = Field(default_factory=list)
    source_file_count: int = 0
    representative_path: str | None = None
    confidence: str = "medium"
    evidence: list[str] = Field(default_factory=list)


class ArchitectureRelationship(BaseModel):
    source: str | None = None
    target: str | None = None
    source_component: str
    target_component: str
    relationship_type: str = "imports"
    label: str = "Imports"
    evidence_count: int = 0
    evidence: list[DependencyAnalysis] = Field(default_factory=list)
    confidence: str = "medium"
    supporting_files: list[str] = Field(default_factory=list)


class ArchitectureAnalysis(BaseModel):
    components: list[ArchitectureComponent] = Field(default_factory=list)
    relationships: list[ArchitectureRelationship] = Field(default_factory=list)
    architecture_pattern: str = "Repository structure"
    confidence: str = "low"
    entry_point: str | None = None
    primary_language: str | None = None
    description: str = "Architecture inferred from the analyzed repository evidence."
    evidence: list[str] = Field(default_factory=list)
    architecture_basis: str = "Source-recovered architecture"
    documentation_available: bool = False


class SecurityFinding(BaseModel):
    id: str
    rule: str
    severity: str
    category: str
    title: str
    file: str
    line: int | None = None
    line_end: int | None = None
    column: int | None = None
    evidence: str
    evidence_status: str = "extracted"
    description: str
    impact: str | None = None
    recommendation: str
    confidence: str
    rule_id: str | None = None
    cwe: str | None = None
    owasp: str | None = None
    detection_method: str = "heuristic"
    false_positive_cases: list[str] = Field(default_factory=list)
    rule_name: str | None = None
    rule_description: str | None = None
    rule_version: str | None = None
    asvs: str | None = None
    cwe_description: str | None = None
    owasp_name: str | None = None
    status_label: str = "potential"
    untrusted_source: str | None = None
    vulnerable_sink: str | None = None
    vulnerability_path: list[str] = Field(default_factory=list)
    severity_rationale: str | None = None
    confidence_score: int = Field(default=50, ge=0, le=100)
    confidence_rationale: str | None = None
    repo_risk_score: float = Field(default=0.0, ge=0, le=10)
    repo_risk_factors: dict[str, float] = Field(default_factory=dict)
    corrected_code: str | None = None
    references: list[str] = Field(default_factory=list)
    cvss: dict[str, object] | None = None
    advisory: dict[str, object] | None = None
    fingerprint: str | None = None
    finding_group_id: str | None = None


class SecurityAnalysis(BaseModel):
    status: str = "completed"
    summary: str = "Static analysis"
    findings: list[SecurityFinding] = Field(default_factory=list)
    total_findings: int = 0
    critical_count: int = 0
    high_count: int = 0
    medium_count: int = 0
    low_count: int = 0
    informational_count: int = 0
    files_scanned: int = 0
    files_parse_failed: int = 0
    rules_applied: list[str] = Field(default_factory=list)
    rules_triggered: list[str] = Field(default_factory=list)
    files_skipped: int = 0
    skipped_reasons: dict[str, int] = Field(default_factory=dict)
    limitations: list[str] = Field(default_factory=list)
    rule_catalog_version: str = "repomind-security-rules-2025.1"
    security_risk_score: float | None = Field(default=None, ge=0, le=10)
    security_risk_formula: str = (
        "Repository posture = 10 - (severity-weighted evidence * reachability "
        "* confidence), normalized to a 0-10 scale"
    )
    security_risk_factors: dict[str, float] = Field(default_factory=dict)
    scan_duration_seconds: float | None = None
    unique_finding_count: int = 0
    assessment_coverage: float | None = None
    consolidated_recommendations: list[dict[str, object]] = Field(default_factory=list)


class MetricsAnalysis(BaseModel):
    total_repository_items: int
    source_files: int
    ast_analyzed_files: int
    dependency_edges: int
    entity_nodes: int
    entity_relationships: int
    architecture_components: int
    architecture_relationships: int
    language_file_counts: dict[str, int] = Field(default_factory=dict)
    file_type_counts: dict[str, int] = Field(default_factory=dict)
    directory_count: int
    total_functions: int
    total_classes: int
    total_methods: int
    total_imports: int
    ast_coverage_percent: float | None = None
    dependency_density: float | None = None
    average_entity_degree: float | None = None
    architecture_connectivity: float | None = None
    stars: int
    forks: int
    repository_size: int
    default_branch: str
    owner: str
    name: str


class DocumentationSection(BaseModel):
    total: int
    documented: int
    coverage: float | None = None


class ReadmeAnalysis(BaseModel):
    exists: bool
    lines: int | None = None
    word_count: int | None = None


class DocumentationAnalysis(BaseModel):
    source_files: int
    ast_files: int
    ast_coverage_percent: float | None = None
    readme: ReadmeAnalysis
    documentation_files: int
    functions: DocumentationSection
    classes: DocumentationSection
    methods: DocumentationSection
    todo_count: int
    fixme_count: int
    source_comment_lines: int


class BugRiskFactor(BaseModel):
    name: str
    contribution: int
    signal: str
    value: object | None = None
    available: bool = True


class BugRiskFinding(BaseModel):
    path: str
    score: int
    level: str
    factors: list[str] = Field(default_factory=list)
    explanation: str
    confidence: str
    evidence: dict[str, object] = Field(default_factory=dict)
    line: int | None = None
    symbol: str | None = None


class BugRiskSummary(BaseModel):
    status: str = "completed"
    total_files_analyzed: int = 0
    files_analyzed: int = 0
    signals_used: list[str] = Field(default_factory=list)
    high_risk_count: int = 0
    medium_risk_count: int = 0
    low_risk_count: int = 0
    critical_count: int = 0
    findings: list[BugRiskFinding] = Field(default_factory=list)
    methodology: str = "Deterministic static heuristics over AST, dependency, documentation, and security evidence."
    formula: str = "Sum of documented complexity, coupling, security, documentation, and maintainability contributions, capped at 100."


class AnalysisCoverage(BaseModel):
    status: str = "incomplete"
    repository: str | None = None
    branch: str | None = None
    commit_id: str | None = None
    analyzed_at: str | None = None
    files_discovered: int = 0
    eligible_source_files: int = 0
    files_retrieved: int = 0
    files_analyzed: int = 0
    files_processed: int = 0
    files_ast_parsed: int = 0
    files_ast_parse_failed: int = 0
    files_security_scanned: int = 0
    files_bug_risk_analyzed: int = 0
    files_dependency_graph_included: int = 0
    files_failed: int = 0
    files_skipped: int = 0
    files_excluded: int = 0
    files_retrieval_failed: int = 0
    files_parse_failed: int = 0
    ast_coverage_percent: float | None = None
    graph_coverage_percent: float | None = None
    languages_supported: list[str] = Field(default_factory=list)
    languages_detected: list[str] = Field(default_factory=list)
    methods_used: list[str] = Field(default_factory=list)
    rules_version: str = "1.0"
    limitations: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class RepositoryAnalysis(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    analysis_id: str | None = None
    normalized_repository_url: str | None = None
    name: str
    owner: str
    description: str | None
    default_branch: str
    stars: int
    forks: int
    repository_size: int
    languages: dict[str, int]
    structure: list[RepositoryStructureItem] = Field(default_factory=list)
    source_files: list[SourceFile] = Field(default_factory=list)
    runtime_config_files: list[SourceFile] = Field(default_factory=list)
    database_artifact_files: list[SourceFile] = Field(default_factory=list, exclude=True)
    ast_analysis: list[ASTAnalysis] = Field(default_factory=list)
    dependency_analysis: list[DependencyAnalysis] = Field(default_factory=list)
    dependency_graph: DependencyGraph = Field(default_factory=DependencyGraph)
    entity_graph: EntityGraph = Field(default_factory=EntityGraph)
    architecture_analysis: ArchitectureAnalysis = Field(
        default_factory=ArchitectureAnalysis
    )
    security_analysis: SecurityAnalysis = Field(default_factory=SecurityAnalysis)
    metrics: MetricsAnalysis | None = None
    documentation_analysis: DocumentationAnalysis | None = None
    bug_risk_analysis: BugRiskSummary = Field(default_factory=BugRiskSummary)
    tree_item_count: int = 0
    source_files_count: int = 0
    ast_files_count: int = 0
    source_files_skipped: int = 0
    source_skip_reasons: dict[str, int] = Field(default_factory=dict)
    analysis_warnings: list[str] = Field(default_factory=list)
    coverage: AnalysisCoverage = Field(default_factory=AnalysisCoverage)


class ArchitectureDriftRule(BaseModel):
    source_component: str
    target_component: str
    relationship_type: str = "depends_on"
    allowed: bool = True
    required: bool = False
    description: str | None = None


class ArchitectureExpected(BaseModel):
    name: str = "Expected architecture"
    description: str | None = None
    components: list[ArchitectureComponent] = Field(default_factory=list)
    relationships: list[ArchitectureRelationship] = Field(default_factory=list)
    rules: list[ArchitectureDriftRule] = Field(default_factory=list)


class ArchitectureBaseline(ArchitectureExpected):
    baseline_id: str
    repository: str
    branch: str | None = None
    commit_id: str | None = None
    created_at: str
    version: int = 1
    confirmed: bool


class ArchitectureDriftFinding(BaseModel):
    id: str
    category: str
    severity: str
    source_component: str
    target_component: str | None = None
    description: str
    explanation: str
    expected_relationship: str | None = None
    actual_relationship: str | None = None
    evidence: list[str] = Field(default_factory=list)
    affected_files: list[str] = Field(default_factory=list)
    recommended_correction: str
    confidence: str = "medium"
    relationship_type: str | None = None
    source_file_path: str | None = None
    target_file_path: str | None = None
    evidence_status: str = "unavailable"


class ArchitectureDriftCoverage(BaseModel):
    ast_coverage_percent: float | None = None
    analyzed_source_files: int = 0
    ast_analyzed_files: int = 0
    dependency_edges: int = 0
    architecture_components: int = 0
    architecture_relationships: int = 0
    limitations: list[str] = Field(default_factory=list)


class ArchitectureDriftConfiguration(BaseModel):
    coupling_threshold: int = Field(default=6, ge=3, le=100)


class ArchitectureDriftScore(BaseModel):
    score: int
    status: str
    formula: str
    severity_counts: dict[str, int] = Field(default_factory=dict)
    explanation: str
    weights: dict[str, int] = Field(default_factory=dict)
    breakdown: dict[str, int] = Field(default_factory=dict)
    critical_count: int = 0
    high_count: int = 0
    limitations: list[str] = Field(default_factory=list)


class ArchitectureDriftResult(BaseModel):
    analysis_id: str
    source_analysis_id: str | None = None
    source_commit_id: str | None = None
    repository: str
    drift_score: ArchitectureDriftScore
    violation_count: int
    findings: list[ArchitectureDriftFinding] = Field(default_factory=list)
    actual_architecture: ArchitectureAnalysis
    expected_architecture: ArchitectureExpected
    coverage: ArchitectureDriftCoverage
    recommendations: list[str] = Field(default_factory=list)
    baseline_id: str | None = None


class ArchitectureDriftAnalysisReference(BaseModel):
    analysis_id: str | None = None
    repository: str | None = None
    branch: str | None = None
    commit_id: str | None = None


class ArchitectureDriftAnalyzeRequest(ArchitectureDriftAnalysisReference):
    analysis: RepositoryAnalysis | None = None
    expected_architecture: ArchitectureExpected | None = None
    baseline_id: str | None = None
    configuration: ArchitectureDriftConfiguration = Field(default_factory=ArchitectureDriftConfiguration)


class ArchitectureDriftSuggestion(BaseModel):
    suggested_architecture: ArchitectureExpected
    confirmed: bool = False
    ai_assisted: bool = False
    ai_status: str = "deterministic"
    evidence: list[str] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)


class ArchitectureBaselineCreateRequest(ArchitectureDriftAnalysisReference):
    name: str = "Architecture baseline"
    analysis: RepositoryAnalysis | None = None
    confirmed: bool = False


class ArchitectureBaselineCreateResponse(BaseModel):
    baseline: ArchitectureBaseline


class ArchitectureDriftCompareRequest(ArchitectureDriftAnalysisReference):
    analysis: RepositoryAnalysis | None = None
    baseline_id: str
    configuration: ArchitectureDriftConfiguration = Field(default_factory=ArchitectureDriftConfiguration)


class ImpactEntity(BaseModel):
    id: str
    name: str
    entity_type: str
    file_path: str | None = None
    line_start: int | None = None
    line_end: int | None = None
    parent_entity: str | None = None
    repository: str
    relationship_count: int = 0
    confidence: str = "medium"


class ImpactRelationship(BaseModel):
    id: str
    source_entity: str
    target_entity: str
    relationship_type: str
    direction: str
    evidence_status: str = "available"
    evidence: list[str] = Field(default_factory=list)
    source_file: str | None = None
    target_file: str | None = None
    source_line: int | None = None
    target_line: int | None = None
    source_lines: list[int] = Field(default_factory=list)


class ImpactScoreContribution(BaseModel):
    factor: str
    points: int = Field(ge=0)
    cap: int = Field(ge=0)
    rationale: str
    evidence: list[str] = Field(default_factory=list)


class ImpactGraphNode(BaseModel):
    entity: ImpactEntity
    classifications: list[str] = Field(default_factory=list)
    states: list[str] = Field(default_factory=list)


class ImpactGraphEdge(BaseModel):
    relationship: ImpactRelationship
    classifications: list[str] = Field(default_factory=list)
    states: list[str] = Field(default_factory=list)


class ImpactSubgraph(BaseModel):
    nodes: list[ImpactGraphNode] = Field(default_factory=list)
    edges: list[ImpactGraphEdge] = Field(default_factory=list)


class ImpactStartupImpact(BaseModel):
    role: str = "unknown"
    status: str = "not_established"
    confidence: str = "low"
    significance_points: int = Field(default=0, ge=0, le=12)
    evidence: list[str] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)


class ImpactGraphDelta(BaseModel):
    original_entity_count: int
    original_relationship_count: int
    simulated_entity_count: int
    simulated_relationship_count: int
    removed_entities: list[ImpactEntity] = Field(default_factory=list)
    removed_relationships: list[ImpactRelationship] = Field(default_factory=list)
    changed_relationships: list[ImpactRelationship] = Field(default_factory=list)
    newly_unresolved_references: list[ImpactRelationship] = Field(default_factory=list)


class ImpactFinding(BaseModel):
    id: str
    entity_id: str
    entity_name: str
    entity_type: str
    classification: str
    impact_type: str
    severity: str
    confidence: str
    description: str
    explanation: str
    evidence: list[str] = Field(default_factory=list)
    source_file: str | None = None
    target_file: str | None = None
    path: list[str] = Field(default_factory=list)
    relationship_types: list[str] = Field(default_factory=list)
    recommended_action: str


class SignatureCompatibilityFinding(BaseModel):
    id: str
    caller_entity_id: str
    caller_name: str
    caller_file: str | None = None
    call_line: int | None = None
    status: str
    severity: str
    confidence: str
    description: str
    evidence: list[str] = Field(default_factory=list)
    recommended_action: str


class DependencySimulationResult(BaseModel):
    action: str
    source_component: str
    target_component: str
    source_file: str | None = None
    target_file: str | None = None
    relationship_type: str
    original_dependency_edge_count: int = 0
    simulated_dependency_edge_count: int = 0
    already_exists: bool = False
    dependency_added: bool = False
    dependency_removed: bool = False
    introduced_cycle: bool = False
    cycle_paths: list[list[str]] = Field(default_factory=list)
    newly_affected_components: list[str] = Field(default_factory=list)
    coupling_change: int = 0


class ImpactCoverage(BaseModel):
    analyzed_source_files: int = 0
    ast_analyzed_files: int = 0
    ast_coverage_percent: float | None = None
    graph_coverage_percent: float | None = None
    runtime_config_files: int = 0
    impact_entity_count: int = 0
    impact_relationship_count: int = 0
    dependency_edges: int = 0
    entity_nodes: int = 0
    entity_relationships: int = 0
    unsupported_languages: list[str] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)


class ImpactRiskBreakdown(BaseModel):
    direct_entities: int = 0
    transitive_entities: int = 0
    relationship_risk: int = 0
    entry_point_significance: int = 0
    public_api_exposure: int = 0
    shared_component_significance: int = 0
    architecture_violations: int = 0
    architecture_impact: int = 0
    test_impact: int = 0
    completeness: int = 0
    unresolved_references: int = 0
    signature_incompatibility: int = 0
    simulated_architecture: int = 0
    circular_dependencies: int = 0


class ImpactDimensionRisk(BaseModel):
    score: int = Field(ge=0, le=100)
    level: str
    formula: str
    breakdown: dict[str, int] = Field(default_factory=dict)
    contributions: list[ImpactScoreContribution] = Field(default_factory=list)
    explanation: str


class ImpactRisk(BaseModel):
    score: int
    level: str
    confidence: str
    formula: str
    breakdown: ImpactRiskBreakdown
    contributions: list[ImpactScoreContribution] = Field(default_factory=list)
    explanation: str
    limitations: list[str] = Field(default_factory=list)
    system_breakage: ImpactDimensionRisk | None = None
    functionality_loss: ImpactDimensionRisk | None = None
    overall_score: int | None = None


class ImpactResult(BaseModel):
    impact_id: str
    impact_engine_version: str = "impact-3"
    created_at: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    source_analysis_id: str | None = None
    source_commit_id: str | None = None
    repository: str
    selected_entity: ImpactEntity
    change_type: str
    change_description: str | None = None
    human_explanation: str = ""
    rename_to: str | None = None
    direct_impact: list[ImpactFinding] = Field(default_factory=list)
    transitive_impact: list[ImpactFinding] = Field(default_factory=list)
    affected_symbols: list[ImpactFinding] = Field(default_factory=list)
    owned_entities: list[ImpactEntity] = Field(default_factory=list)
    outgoing_dependencies: list[ImpactRelationship] = Field(default_factory=list)
    direct_affected_files: list[str] = Field(default_factory=list)
    transitive_affected_files: list[str] = Field(default_factory=list)
    affected_files: list[str] = Field(default_factory=list)
    potentially_affected_tests: list[str] = Field(default_factory=list)
    paths: list[list[str]] = Field(default_factory=list)
    affected_components: list[str] = Field(default_factory=list)
    architecture_consequences: list[str] = Field(default_factory=list)
    recommendations: list[str] = Field(default_factory=list)
    risk: ImpactRisk
    coverage: ImpactCoverage
    relationships: list[ImpactRelationship] = Field(default_factory=list)
    impact_graph: ImpactSubgraph = Field(default_factory=ImpactSubgraph)
    startup_impact: ImpactStartupImpact = Field(default_factory=ImpactStartupImpact)
    ai_summary: str | None = None
    signature_compatibility: list[SignatureCompatibilityFinding] = Field(default_factory=list)
    dependency_simulation: DependencySimulationResult | None = None
    introduced_cycle_paths: list[list[str]] = Field(default_factory=list)
    simulation_graph: ImpactGraphDelta | None = None


class ImpactEntitySearchResponse(BaseModel):
    entities: list[ImpactEntity] = Field(default_factory=list)
    total: int = 0
    source_analysis_id: str | None = None
    source_commit_id: str | None = None
    repository: str | None = None


class ImpactAnalyzeRequest(BaseModel):
    analysis: RepositoryAnalysis
    entity_id: str = Field(min_length=1, max_length=300)
    max_depth: int = Field(default=4, ge=1, le=10)
    relationship_types: list[str] = Field(default_factory=list, max_length=20)


class ImpactSignatureChange(BaseModel):
    proposed_parameters: list[str] = Field(default_factory=list)
    proposed_parameter_details: list[SignatureParameter] = Field(default_factory=list)
    description: str | None = Field(default=None, max_length=500)


class ImpactDependencyChange(BaseModel):
    source_component: str | None = Field(default=None, max_length=200)
    target_component: str | None = Field(default=None, max_length=200)
    relationship_type: str = "depends_on"
    action: str | None = Field(default=None, pattern="^(add|remove)$")


class ImpactSimulateRequest(BaseModel):
    analysis: RepositoryAnalysis
    entity_id: str = Field(min_length=1, max_length=300)
    change_type: str = Field(pattern="^(delete|modify|rename|signature_change|dependency_change)$")
    change_description: str | None = Field(default=None, max_length=1000)
    rename_to: str | None = Field(default=None, max_length=500)
    proposed_signature: ImpactSignatureChange | None = None
    dependency_change: ImpactDependencyChange | None = None
    max_depth: int = Field(default=4, ge=1, le=10)
    relationship_types: list[str] = Field(default_factory=list, max_length=20)
    baseline_id: str | None = None

    @field_validator("rename_to")
    @classmethod
    def validate_rename_target(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = value.strip().replace("\\", "/")
        if not normalized:
            return None
        if (
            normalized.startswith("/")
            or re.match(r"^[A-Za-z]:", normalized)
            or ".." in normalized.split("/")
        ):
            raise ValueError("rename_to must be a repository-relative path or symbol name.")
        return normalized

    @model_validator(mode="after")
    def require_change_details(self) -> "ImpactSimulateRequest":
        if self.change_type == "rename" and not self.rename_to:
            raise ValueError("rename_to is required for rename simulations.")
        return self


class DatabaseEvidence(BaseModel):
    evidence_type: str
    detection_method: str
    source_file: str
    line_start: int | None = None
    line_end: int | None = None
    excerpt: str | None = None
    declared: bool = True
    confidence: str = "medium"


class DatabaseNode(BaseModel):
    id: str
    label: str
    node_type: str
    technology: str
    database_name: str | None = None
    instance_name: str | None = None
    schema_name: str | None = None
    properties: dict[str, object] = Field(default_factory=dict)
    data_type: str | None = None
    required: bool | None = None
    is_primary_key: bool = False
    is_partition_key: bool = False
    is_clustering_key: bool = False
    is_unique: bool = False
    evidence_status: str = "declared"
    evidence: list[DatabaseEvidence] = Field(default_factory=list)


class DatabaseEdge(BaseModel):
    id: str
    source: str
    target: str
    relationship_type: str
    technology: str
    cardinality: str | None = None
    properties: dict[str, object] = Field(default_factory=dict)
    evidence_status: str = "declared"
    evidence: list[DatabaseEvidence] = Field(default_factory=list)


class DatabaseConflict(BaseModel):
    kind: str
    name: str
    description: str
    source_files: list[str] = Field(default_factory=list)
    confidence: str = "medium"


class DatabaseUnresolvedReference(BaseModel):
    kind: str
    name: str
    source_file: str
    line_start: int | None = None
    reason: str
    confidence: str = "low"


class DatabaseCapability(BaseModel):
    technology: str
    category: str
    support_level: str
    supported_artifacts: list[str] = Field(default_factory=list)
    extracted: list[str] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)


class DatabaseCoverage(BaseModel):
    status: str = "completed"
    files_discovered: int = 0
    artifacts_analyzed: int = 0
    artifacts_parse_failed: int = 0
    technologies_detected: list[str] = Field(default_factory=list)
    per_technology: dict[str, dict[str, object]] = Field(default_factory=dict)
    languages_detected: list[str] = Field(default_factory=list)
    detectors_applied: list[str] = Field(default_factory=list)
    unsupported_patterns: list[str] = Field(default_factory=list)
    unresolved_references: int = 0
    conflicts: int = 0
    limitations: list[str] = Field(default_factory=list)


class DatabaseGraph(BaseModel):
    nodes: list[DatabaseNode] = Field(default_factory=list)
    edges: list[DatabaseEdge] = Field(default_factory=list)


class DatabaseGraphResult(BaseModel):
    database_graph_version: str = "database-graph-1"
    source_analysis_id: str | None = None
    source_commit_id: str | None = None
    repository: str
    branch: str
    graph: DatabaseGraph = Field(default_factory=DatabaseGraph)
    capabilities: list[DatabaseCapability] = Field(default_factory=list)
    conflicts: list[DatabaseConflict] = Field(default_factory=list)
    unresolved_references: list[DatabaseUnresolvedReference] = Field(default_factory=list)
    coverage: DatabaseCoverage = Field(default_factory=DatabaseCoverage)


class DatabaseGraphAnalyzeRequest(BaseModel):
    analysis_id: str = Field(min_length=1, max_length=200)
    repository: str = Field(min_length=3, max_length=300)
    branch: str = Field(min_length=1, max_length=255)
    commit_sha: str | None = Field(default=None, min_length=1, max_length=100)

    @field_validator("analysis_id", "repository", "branch", "commit_sha")
    @classmethod
    def reject_blank_database_graph_identity(cls, value: str | None) -> str | None:
        if value is not None and not value.strip():
            raise ValueError("Database Graph identity values must not be blank.")
        return value

    @field_validator("repository")
    @classmethod
    def validate_database_graph_repository(cls, value: str) -> str:
        normalized = value.strip()
        if normalized.count("/") != 1 or any(not part for part in normalized.split("/")):
            raise ValueError("repository must use the owner/repository format.")
        return normalized


class DatabaseGraphApiResponse(BaseModel):
    database_graph_id: str
    result: DatabaseGraphResult