import hashlib
from collections import Counter, defaultdict
from copy import deepcopy
from typing import Iterable
from uuid import uuid4

from app.schemas import (
    ArchitectureAnalysis,
    ArchitectureBaseline,
    ArchitectureDriftCoverage,
    ArchitectureDriftFinding,
    ArchitectureDriftRule,
    ArchitectureDriftConfiguration,
    ArchitectureDriftResult,
    ArchitectureDriftScore,
    ArchitectureExpected,
    ArchitectureRelationship,
    RepositoryAnalysis,
)


SEVERITY_WEIGHTS = {
    "critical": 25,
    "high": 15,
    "medium": 8,
    "low": 3,
    "informational": 1,
}


class ArchitectureDriftAnalyzer:
    def __init__(self, configuration: ArchitectureDriftConfiguration | None = None) -> None:
        self.configuration = configuration or ArchitectureDriftConfiguration()

    def analyze(
        self,
        repository: RepositoryAnalysis,
        expected: ArchitectureExpected | None = None,
        baseline: ArchitectureBaseline | None = None,
        analysis_id: str | None = None,
    ) -> ArchitectureDriftResult:
        actual = repository.architecture_analysis
        expected = expected or (
            ArchitectureExpected(
                name=f"{repository.owner}/{repository.name} baseline",
                components=deepcopy(baseline.components),
                relationships=deepcopy(baseline.relationships),
                rules=deepcopy(baseline.rules),
                description="Confirmed architecture baseline",
            )
            if baseline
            else ArchitectureExpected(
                name="Recovered architecture",
                components=deepcopy(actual.components),
                relationships=deepcopy(actual.relationships),
                description="No expected architecture or baseline was supplied.",
            )
        )

        findings: list[ArchitectureDriftFinding] = []
        findings.extend(self._rule_findings(actual, expected.rules))
        findings.extend(self._circular_findings(actual))
        findings.extend(self._unexpected_coupling_findings(actual, expected.rules))
        findings.extend(self._missing_relationship_findings(actual, expected.rules))

        if baseline:
            findings.extend(self._baseline_findings(actual, baseline))

        unique: dict[str, ArchitectureDriftFinding] = {}
        for finding in findings:
            unique[finding.id] = finding
        findings = sorted(
            unique.values(),
            key=lambda item: (
                {"critical": 0, "high": 1, "medium": 2, "low": 3, "informational": 4}.get(item.severity, 5),
                item.category,
                item.source_component,
                item.target_component or "",
                item.id,
            ),
        )

        drift_score = self._score(findings)
        coverage = self._coverage(repository)
        recommendations = self._recommendations(findings)
        repository_id = f"{repository.owner}/{repository.name}@{repository.default_branch}"
        result_id = analysis_id or uuid4().hex

        return ArchitectureDriftResult(
            analysis_id=result_id,
            source_analysis_id=repository.analysis_id,
            source_commit_id=repository.coverage.commit_id if repository.coverage else None,
            repository=repository_id,
            drift_score=drift_score,
            violation_count=len(findings),
            findings=findings,
            actual_architecture=actual,
            expected_architecture=expected,
            coverage=coverage,
            recommendations=recommendations,
            baseline_id=baseline.baseline_id if baseline else None,
        )

    def suggest(self, repository: RepositoryAnalysis) -> ArchitectureExpected:
        actual = repository.architecture_analysis
        rules: list[ArchitectureDriftRule] = []
        for relationship in actual.relationships:
            rules.append(
                ArchitectureDriftRule(
                    source_component=relationship.source_component,
                    target_component=relationship.target_component,
                    relationship_type=relationship.relationship_type,
                    allowed=True,
                    required=False,
                    description="Evidence-backed relationship inferred from the repository.",
                )
            )
        return ArchitectureExpected(
            name=f"Suggested architecture for {repository.owner}/{repository.name}",
            description="AI-editable suggestion; deterministic component and relationship recovery is the evidence source.",
            components=deepcopy(actual.components),
            relationships=deepcopy(actual.relationships),
            rules=rules,
        )

    def _rule_findings(
        self,
        actual: ArchitectureAnalysis,
        rules: list[ArchitectureDriftRule],
    ) -> list[ArchitectureDriftFinding]:
        findings: list[ArchitectureDriftFinding] = []
        actual_edges = {
            (item.source_component, item.target_component, item.relationship_type)
            for item in actual.relationships
        }
        for rule in rules:
            if rule.allowed:
                continue
            matching = [
                item
                for item in actual.relationships
                if item.source_component == rule.source_component
                and item.target_component == rule.target_component
                and (
                    rule.relationship_type == "*"
                    or item.relationship_type == rule.relationship_type
                )
            ]
            for relationship in matching:
                evidence = [
                    f"{item.source_file} -> {item.target_module}"
                    for item in relationship.evidence
                ] or relationship.supporting_files
                findings.append(
                    self._finding(
                        "forbidden_dependency",
                        "high",
                        rule.source_component,
                        rule.target_component,
                        "A forbidden dependency is present.",
                        rule.description or "The expected architecture forbids this dependency direction.",
                        f"{rule.source_component} -> {rule.target_component}",
                        relationship.label,
                        evidence,
                        relationship.supporting_files,
                        "Remove or isolate the dependency and replace it with an allowed abstraction.",
                        relationship.confidence,
                        relationship.relationship_type,
                        relationship.supporting_files[0] if relationship.supporting_files else None,
                        None,
                        "available" if evidence or relationship.supporting_files else "unavailable",
                    )
                )
            if not matching and (rule.source_component, rule.target_component, rule.relationship_type) in actual_edges:
                continue
        return findings

    def _missing_relationship_findings(
        self,
        actual: ArchitectureAnalysis,
        rules: list[ArchitectureDriftRule],
    ) -> list[ArchitectureDriftFinding]:
        findings: list[ArchitectureDriftFinding] = []
        component_names = {item.name for item in actual.components}
        for rule in rules:
            if not rule.required:
                continue
            if rule.source_component not in component_names or rule.target_component not in component_names:
                continue
            exists = any(
                item.source_component == rule.source_component
                and item.target_component == rule.target_component
                and (
                    rule.relationship_type == "*"
                    or item.relationship_type == rule.relationship_type
                )
                for item in actual.relationships
            )
            if exists:
                continue
            findings.append(
                self._finding(
                    "missing_required_relationship",
                    "medium",
                    rule.source_component,
                    rule.target_component,
                    "A required architectural relationship is missing.",
                    "The expected architecture precisely requires this component relationship.",
                    f"{rule.source_component} -> {rule.target_component}",
                    "No evidence-backed relationship",
                    [rule.description] if rule.description else [],
                    [],
                    "Introduce or restore the required dependency through the intended interface.",
                    "medium",
                )
            )
        return findings

    def _circular_findings(self, actual: ArchitectureAnalysis) -> list[ArchitectureDriftFinding]:
        adjacency: dict[str, set[str]] = defaultdict(set)
        relationships_by_edge: dict[
            tuple[str, str], list[ArchitectureRelationship]
        ] = defaultdict(list)
        for relationship in actual.relationships:
            adjacency[relationship.source_component].add(relationship.target_component)
            relationships_by_edge[
                (relationship.source_component, relationship.target_component)
            ].append(relationship)

        findings: list[ArchitectureDriftFinding] = []
        seen_cycle_keys: set[tuple[tuple[str, str, tuple[str, ...]], ...]] = set()
        for cycle in self._component_cycles(adjacency):
            rendered = " -> ".join(cycle + [cycle[0]])
            directed_edges = [
                (cycle[index], cycle[(index + 1) % len(cycle)])
                for index in range(len(cycle))
            ]
            edge_details = [
                (
                    source,
                    target,
                    tuple(sorted({
                        relationship.relationship_type
                        for relationship in relationships_by_edge[(source, target)]
                    })),
                )
                for source, target in directed_edges
            ]
            cycle_key = tuple(edge_details)
            if cycle_key in seen_cycle_keys:
                continue
            seen_cycle_keys.add(cycle_key)
            affected = sorted({
                path
                for source, target in directed_edges
                for relationship in relationships_by_edge[(source, target)]
                for path in relationship.supporting_files
            })
            typed_path = "; ".join(
                f"{source} -[{', '.join(types) or 'relationship unavailable'}]-> {target}"
                for source, target, types in edge_details
            )
            edge_evidence = [
                f"{source} -> {target} ({', '.join(types) or 'relationship unavailable'})"
                for source, target, types in edge_details
            ]
            edge_evidence.extend(
                f"{path} supports {source} -> {target}"
                for source, target in directed_edges
                for relationship in relationships_by_edge[(source, target)]
                for path in relationship.supporting_files
            )
            complete_edge_evidence = all(
                any(
                    relationship.supporting_files
                    for relationship in relationships_by_edge[(source, target)]
                )
                for source, target in directed_edges
            )
            first_edge_files = sorted({
                path
                for relationship in relationships_by_edge[directed_edges[0]]
                for path in relationship.supporting_files
            })
            findings.append(
                self._finding(
                    "circular_dependency",
                    "high",
                    cycle[0],
                    cycle[1] if len(cycle) > 1 else None,
                    "A circular dependency exists between architectural components.",
                    f"Cyclic component path detected: {rendered}. Relationship evidence: {typed_path}.",
                    "No cyclic component path",
                    typed_path,
                    edge_evidence,
                    affected,
                    "Break the cycle by introducing an interface, event, or dependency-injection boundary.",
                    "high",
                    "cycle",
                    first_edge_files[0] if first_edge_files else None,
                    None,
                    "available" if complete_edge_evidence else "unavailable",
                )
            )
        return findings

    def _unexpected_coupling_findings(
        self,
        actual: ArchitectureAnalysis,
        rules: list[ArchitectureDriftRule],
    ) -> list[ArchitectureDriftFinding]:
        outgoing: Counter[str] = Counter()
        evidence: dict[str, list[str]] = defaultdict(list)
        relationship_evidence: dict[str, list[object]] = defaultdict(list)
        forbidden_pairs = {
            (rule.source_component, rule.target_component)
            for rule in rules
            if not rule.allowed
        }
        for relationship in actual.relationships:
            if (relationship.source_component, relationship.target_component) in forbidden_pairs:
                continue
            outgoing[relationship.source_component] += 1
            evidence[relationship.source_component].extend(relationship.supporting_files)
            relationship_evidence[relationship.source_component].append(relationship)

        findings: list[ArchitectureDriftFinding] = []
        for component, degree in outgoing.items():
            if degree < self.configuration.coupling_threshold:
                continue
            related = sorted(
                {
                    f"{item.target_component} ({item.relationship_type})"
                    for item in relationship_evidence[component]
                }
            )
            detail_evidence = sorted(set(evidence[component]))[:20]
            findings.append(
                self._finding(
                    "unexpected_coupling",
                    "medium",
                    component,
                    None,
                    f"{component} exceeds the configured outgoing dependency threshold.",
                    f"Heuristic warning: {degree} outgoing component relationships were recovered; the configured threshold is {self.configuration.coupling_threshold}. Targets: {', '.join(related)}.",
                    f"Fewer than {self.configuration.coupling_threshold} outgoing relationships",
                    f"{degree} outgoing component dependencies",
                    detail_evidence or ["No source file evidence was recovered"],
                    detail_evidence,
                    "Review whether the component can be split or depend on narrower interfaces.",
                    "medium",
                    "multiple recovered relationships",
                    detail_evidence[0] if detail_evidence else None,
                    None,
                    "available" if detail_evidence else "unavailable",
                )
            )
        return findings

    def _baseline_findings(
        self,
        actual: ArchitectureAnalysis,
        baseline: ArchitectureBaseline,
    ) -> list[ArchitectureDriftFinding]:
        findings: list[ArchitectureDriftFinding] = []
        baseline_names = {item.name for item in baseline.components}
        actual_names = {item.name for item in actual.components}

        for name in sorted(actual_names - baseline_names):
            actual_component = next(item for item in actual.components if item.name == name)
            findings.append(
                self._finding(
                    "unexpected_component",
                    "medium",
                    name,
                    None,
                    "A component is present in the current architecture but absent from the baseline.",
                    "The baseline does not represent this component.",
                    "Existing baseline component set",
                    "New component",
                    [f"{len(actual_component.files)} source file(s) classified as {name}"],
                    actual_component.files,
                    "Confirm whether the component belongs in the architecture, then update the expected baseline.",
                    actual_component.confidence,
                )
            )

        for name in sorted(baseline_names - actual_names):
            findings.append(
                self._finding(
                    "removed_component",
                    "medium",
                    name,
                    None,
                    "A component represented in the baseline is no longer recovered.",
                    "The baseline contains this component, but current source analysis does not.",
                    "Existing baseline component",
                    "Component absent",
                    ["Component is missing from current source recovery"],
                    [],
                    "Verify that the component was intentionally removed or restore the missing implementation.",
                    "medium",
                )
            )

        baseline_edges = {
            (item.source_component, item.target_component, item.relationship_type)
            for item in baseline.relationships
        }
        actual_edges = {
            (item.source_component, item.target_component, item.relationship_type)
            for item in actual.relationships
        }
        for source, target, relationship_type in sorted(actual_edges - baseline_edges):
            relationship = next(
                item
                for item in actual.relationships
                if item.source_component == source
                and item.target_component == target
                and item.relationship_type == relationship_type
            )
            findings.append(
                self._finding(
                    "unexpected_structural_change",
                    "high",
                    source,
                    target,
                    "A dependency relationship was added since the baseline.",
                    "This component relationship is not represented in the confirmed baseline.",
                    f"{source} -> {target}",
                    f"{relationship_type}: {source} -> {target}",
                    [
                        f"{item.source_file} -> {item.target_module}"
                        for item in relationship.evidence
                    ] or relationship.supporting_files,
                    relationship.supporting_files,
                    "Review the added relationship and either remove it or intentionally update the baseline.",
                    relationship.confidence,
                    relationship.relationship_type,
                    relationship.supporting_files[0] if relationship.supporting_files else None,
                    None,
                    "available" if relationship.supporting_files or relationship.evidence else "unavailable",
                )
            )

        for source, target, relationship_type in sorted(baseline_edges - actual_edges):
            findings.append(
                self._finding(
                    "removed_relationship",
                    "low",
                    source,
                    target,
                    "A dependency relationship represented in the baseline is no longer detected.",
                    "The relationship is absent from current source recovery.",
                    f"{relationship_type}: {source} -> {target}",
                    "No evidence-backed relationship",
                    ["Missing from current architecture relationships"],
                    [],
                    "Verify the relationship was intentionally removed or improve source coverage.",
                    "medium",
                )
            )
        return findings

    def _finding(
        self,
        category: str,
        severity: str,
        source: str,
        target: str | None,
        description: str,
        explanation: str,
        expected: str | None,
        actual: str | None,
        evidence: Iterable[str],
        affected_files: Iterable[str],
        correction: str,
        confidence: str,
        relationship_type: str | None = None,
        source_file: str | None = None,
        target_file: str | None = None,
        evidence_status: str = "unavailable",
    ) -> ArchitectureDriftFinding:
        evidence_list = sorted(set(filter(None, evidence)))
        affected_list = sorted(set(filter(None, affected_files)))
        fingerprint = "|".join(
            [
                category,
                severity,
                source,
                target or "",
                expected or "",
                actual or "",
            ]
        )
        finding_id = f"drift-{hashlib.sha256(fingerprint.encode()).hexdigest()[:12]}"
        return ArchitectureDriftFinding(
            id=finding_id,
            category=category,
            severity=severity,
            source_component=source,
            target_component=target,
            description=description,
            explanation=explanation,
            expected_relationship=expected,
            actual_relationship=actual,
            evidence=evidence_list,
            affected_files=affected_list,
            recommended_correction=correction,
            confidence=confidence,
            relationship_type=relationship_type,
            source_file_path=source_file,
            target_file_path=target_file,
            evidence_status=evidence_status,
        )

    def _component_cycles(self, adjacency: dict[str, set[str]]) -> list[list[str]]:
        cycles: list[tuple[str, ...]] = []
        seen: set[tuple[str, ...]] = set()

        def normalize(path: list[str]) -> tuple[str, ...]:
            unique = path[:-1] if path and path[-1] == path[0] else path
            if len(unique) < 2:
                return tuple(unique)
            rotations = [
                tuple(unique[index:] + unique[:index])
                for index in range(len(unique))
            ]
            return min(rotations)

        def visit(start: str, current: str, path: list[str]) -> None:
            for target in sorted(adjacency.get(current, set())):
                if target == start:
                    canonical = normalize(path + [start])
                    if canonical not in seen:
                        seen.add(canonical)
                        cycles.append(canonical)
                elif target not in path and len(path) <= len(adjacency):
                    visit(start, target, path + [target])

        for node in sorted(adjacency):
            visit(node, node, [node])
        return [list(cycle) for cycle in cycles]

    def _score(self, findings: list[ArchitectureDriftFinding]) -> ArchitectureDriftScore:
        counts = Counter(finding.severity for finding in findings)
        severity_score = sum(
            SEVERITY_WEIGHTS.get(severity, 0) * counts.get(severity, 0)
            for severity in ("critical", "high", "medium", "low", "informational")
        )
        critical_floor = counts.get("critical", 0) * 35
        high_floor = counts.get("high", 0) * 12
        relationship_impact = min(
            15,
            sum(
                3
                for finding in findings
                if finding.target_component
                and finding.evidence_status == "available"
            ),
        )
        affected_components = {
            component
            for finding in findings
            for component in (
                finding.source_component,
                finding.target_component,
            )
            if component
        }
        affected_component_impact = min(10, len(affected_components) * 2)
        score = min(
            100,
            severity_score
            + critical_floor
            + high_floor
            + relationship_impact
            + affected_component_impact,
        )
        status = "low" if score < 20 else "medium" if score < 45 else "high" if score < 75 else "critical"
        explanation = (
            f"{counts.get('critical', 0)} critical and {counts.get('high', 0)} high-severity "
            f"violations among {len(findings)} findings. "
            "Low-severity findings are included but cannot conceal the critical/high floor."
        )
        breakdown = {
            "severity_weight": severity_score,
            "critical_floor": critical_floor,
            "high_floor": high_floor,
            "relationship_importance": relationship_impact,
            "affected_components": affected_component_impact,
        }
        return ArchitectureDriftScore(
            score=score,
            status=status,
            formula="severity weight sum + critical/high severity floors + evidence-backed relationship impact + affected-component impact, capped at 100. Severity weights: critical=25, high=15, medium=8, low=3, informational=1.",
            severity_counts={severity: counts.get(severity, 0) for severity in ("critical", "high", "medium", "low", "informational")},
            explanation=explanation,
            weights=SEVERITY_WEIGHTS,
            breakdown=breakdown,
            critical_count=counts.get("critical", 0),
            high_count=counts.get("high", 0),
            limitations=[
                "This is an architecture-drift indicator, not an overall software quality score.",
                "The formula depends on graph coverage and recovered component relationships.",
                "Heuristic coupling findings contribute less authority than explicit forbidden rules.",
            ],
        )

    def _coverage(self, repository: RepositoryAnalysis) -> ArchitectureDriftCoverage:
        architecture = repository.architecture_analysis
        metrics = repository.metrics
        ast_percent = metrics.ast_coverage_percent if metrics else None
        limitations: list[str] = []
        if not repository.ast_analysis:
            limitations.append("No AST entities were available for analysis.")
        if not repository.dependency_analysis:
            limitations.append("No resolved dependency edges were available.")
        if repository.source_files_skipped:
            limitations.append(f"{repository.source_files_skipped} source file(s) were skipped.")
        if not architecture.components:
            limitations.append("No architecture components could be recovered.")
        return ArchitectureDriftCoverage(
            ast_coverage_percent=ast_percent,
            analyzed_source_files=len(repository.source_files),
            ast_analyzed_files=repository.ast_files_count or len(repository.ast_analysis),
            dependency_edges=len(repository.dependency_analysis),
            architecture_components=len(architecture.components),
            architecture_relationships=len(architecture.relationships),
            limitations=limitations,
        )

    def _recommendations(self, findings: list[ArchitectureDriftFinding]) -> list[str]:
        return sorted(
            {
                finding.recommended_correction
                for finding in findings
            }
        )

