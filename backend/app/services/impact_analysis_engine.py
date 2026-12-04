import ast
import hashlib
import re
from collections import defaultdict, deque
from copy import deepcopy
from pathlib import PurePosixPath
from uuid import uuid4

from app.schemas import (
    ArchitectureBaseline,
    ArchitectureRelationship,
    DependencySimulationResult,
    ImpactAnalyzeRequest,
    ImpactCoverage,
    ImpactEntity,
    ImpactFinding,
    ImpactGraphDelta,
    ImpactGraphEdge,
    ImpactGraphNode,
    ImpactDimensionRisk,
    ImpactRelationship,
    ImpactResult,
    ImpactRisk,
    ImpactRiskBreakdown,
    ImpactScoreContribution,
    ImpactSignatureChange,
    ImpactSimulateRequest,
    ImpactStartupImpact,
    ImpactSubgraph,
    RepositoryAnalysis,
    SignatureParameter,
    SignatureCompatibilityFinding,
)
from app.services.architecture_drift_analyzer import ArchitectureDriftAnalyzer


DEPENDENCY_RELATIONSHIP_TYPES = {
    "calls",
    "imports",
    "inherits",
    "depends_on",
    "references",
    "uses",
    "startup_target",
}
RELATIONSHIP_IMPORTANCE = {
    "calls": 3,
    "inherits": 3,
    "imports": 2,
    "depends_on": 2,
    "references": 2,
    "uses": 1,
}
IMPACT_SCORE_CAPS = {
    "direct_entities": 18,
    "transitive_entities": 12,
    "relationship_risk": 10,
    "entry_point_significance": 12,
    "public_api_exposure": 10,
    "shared_component_significance": 8,
    "test_impact": 8,
    "architecture_impact": 6,
    "unresolved_references": 8,
    "signature_incompatibility": 5,
    "circular_dependencies": 3,
}
IMPACT_SCORING_CONFIGURATION = {
    "breakage": {
        "unique_direct_dependents": 25,
        "unique_transitive_dependents": 15,
        "verified_startup_importance": 15,
        "public_api_interface_exposure": 10,
        "unresolved_references": 10,
        "mapped_test_impact": 10,
        "dependency_graph_centrality": 10,
        "architecture_criticality": 5,
    },
    "functionality": {
        "owned_functions_classes_methods": 20,
        "verified_commands_routes_entry_points": 25,
        "repository_capabilities_workflows": 20,
        "owning_architecture_component": 15,
        "exported_public_symbols": 10,
        "data_config_integration_responsibilities": 10,
    },
    "overall_breakage_weight": 0.60,
    "overall_functionality_weight": 0.40,
}
IMPACT_ENGINE_VERSION = "impact-3"


class ImpactEntityNotFoundError(Exception):
    pass


class ImpactAnalysisEngine:
    def _repository_id(self, analysis: RepositoryAnalysis) -> str:
        return f"{analysis.owner}/{analysis.name}@{analysis.default_branch}"

    def search_entities(
        self,
        analysis: RepositoryAnalysis,
        search: str = "",
        entity_type: str | None = None,
        file_path: str | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> tuple[list[ImpactEntity], int]:
        entities = self._build_entities(analysis)
        term = search.strip().lower()
        needle = file_path.strip().lower() if file_path else None
        filtered = [
            entity
            for entity in entities
            if (not term or term in entity.name.lower() or term in (entity.file_path or "").lower())
            and (not entity_type or entity.entity_type.lower() == entity_type.lower())
            and (not needle or needle in (entity.file_path or "").lower())
        ]
        return filtered[offset:offset + limit], len(filtered)

    def get_entity(self, analysis: RepositoryAnalysis, entity_id: str) -> ImpactEntity:
        for entity in self._build_entities(analysis):
            if entity.id == entity_id:
                return entity
        raise ImpactEntityNotFoundError(entity_id)

    def analyze(self, request: ImpactAnalyzeRequest) -> ImpactResult:
        selected = self.get_entity(request.analysis, request.entity_id)
        return self._analyze(
            request.analysis,
            selected,
            "modify",
            request.change_description if hasattr(request, "change_description") else None,
            request.max_depth,
            request.relationship_types,
        )

    def simulate(
        self,
        request: ImpactSimulateRequest,
        baseline: ArchitectureBaseline | None = None,
    ) -> ImpactResult:
        selected = self.get_entity(request.analysis, request.entity_id)
        if request.change_type == "signature_change" and not request.proposed_signature:
            raise ValueError("A proposed signature description is required for signature_change.")
        if request.change_type == "dependency_change" and not request.dependency_change:
            raise ValueError("Source and target dependency details are required for dependency_change.")
        if request.change_type == "rename" and not request.rename_to:
            raise ValueError("A repository-relative rename target is required for rename simulations.")
        if request.change_type == "dependency_change" and request.dependency_change:
            component_names = {
                component.name
                for component in request.analysis.architecture_analysis.components
            }
            missing_components = {
                name
                for name in (
                    request.dependency_change.source_component,
                    request.dependency_change.target_component,
                )
                if name and name not in component_names
            }
            if (
                not request.dependency_change.source_component
                or not request.dependency_change.target_component
                or missing_components
            ):
                raise ValueError(
                    "Dependency changes require source and target names from the recovered architecture."
                )
        return self._analyze(
            request.analysis,
            selected,
            request.change_type,
            request.change_description,
            request.max_depth,
            request.relationship_types,
            request,
            baseline,
        )

    def _build_entities(self, analysis: RepositoryAnalysis) -> list[ImpactEntity]:
        repository = self._repository_id(analysis)
        entities: list[ImpactEntity] = []
        seen: set[str] = set()

        for structure in analysis.structure:
            entity_type = "module" if structure.type == "tree" else "file"
            entity_id = f"{entity_type}:{structure.path}"
            if entity_id not in seen:
                seen.add(entity_id)
                entities.append(
                    ImpactEntity(
                        id=entity_id,
                        name=PurePosixPath(structure.path).name or structure.path,
                        entity_type=entity_type,
                        file_path=structure.path,
                        repository=repository,
                        relationship_count=0,
                        confidence="high" if structure.path else "low",
                    )
                )

        for source_file in analysis.source_files:
            entity_id = f"file:{source_file.path}"
            if entity_id in seen:
                continue
            seen.add(entity_id)
            entities.append(
                ImpactEntity(
                    id=entity_id,
                    name=PurePosixPath(source_file.path).name or source_file.path,
                    entity_type="file",
                    file_path=source_file.path,
                    repository=repository,
                    relationship_count=0,
                    confidence="high",
                )
            )

        for source_file in analysis.runtime_config_files:
            entity_id = f"file:{source_file.path}"
            if entity_id in seen:
                continue
            seen.add(entity_id)
            entities.append(
                ImpactEntity(
                    id=entity_id,
                    name=PurePosixPath(source_file.path).name or source_file.path,
                    entity_type="file",
                    file_path=source_file.path,
                    repository=repository,
                    relationship_count=0,
                    confidence="high",
                )
            )

        for ast_item in analysis.ast_analysis:
            module_name = ".".join(PurePosixPath(ast_item.path).with_suffix("").parts)
            module_id = f"module:{module_name}"
            if module_id not in seen:
                seen.add(module_id)
                entities.append(
                    ImpactEntity(
                        id=module_id,
                        name=module_name,
                        entity_type="module",
                        file_path=ast_item.path,
                        repository=repository,
                        relationship_count=0,
                        confidence="high",
                    )
                )
            for function in ast_item.function_details:
                entity_id = f"function:{function.path}:{function.name}:{function.line_number}"
                if entity_id in seen:
                    continue
                seen.add(entity_id)
                entities.append(
                    ImpactEntity(
                        id=entity_id,
                        name=function.name,
                        entity_type="function",
                        file_path=function.path,
                        line_start=function.line_number,
                        line_end=function.line_number,
                        parent_entity=module_id,
                        repository=repository,
                        relationship_count=0,
                        confidence="high",
                    )
                )
            for class_item in ast_item.class_details:
                class_id = f"class:{class_item.path}:{class_item.name}:{class_item.line_number}"
                if class_id in seen:
                    continue
                seen.add(class_id)
                entities.append(
                    ImpactEntity(
                        id=class_id,
                        name=class_item.name,
                        entity_type="class",
                        file_path=class_item.path,
                        line_start=class_item.line_number,
                        line_end=class_item.line_number,
                        parent_entity=module_id,
                        repository=repository,
                        relationship_count=0,
                        confidence="high",
                    )
                )
                for method in class_item.methods:
                    method_id = f"method:{method.path}:{class_item.name}.{method.name}:{method.line_number}"
                    if method_id in seen:
                        continue
                    seen.add(method_id)
                    entities.append(
                        ImpactEntity(
                            id=method_id,
                            name=f"{class_item.name}.{method.name}",
                            entity_type="method",
                            file_path=method.path,
                            line_start=method.line_number,
                            line_end=method.line_number,
                            parent_entity=class_id,
                            repository=repository,
                            relationship_count=0,
                        )
                    )

        # Include known graph-only entities, but do not invent source locations.
        for node in analysis.entity_graph.nodes:
            if node.id in seen:
                continue
            seen.add(node.id)
            entity_type = node.node_type
            entities.append(
                ImpactEntity(
                    id=node.id,
                    name=node.label,
                    entity_type=entity_type,
                    file_path=self._entity_file(analysis, node.id),
                    repository=repository,
                    relationship_count=0,
                    confidence="medium",
                )
            )

        relationships = self._relationships(analysis)
        counts: dict[str, int] = defaultdict(int)
        for relationship in relationships:
            counts[relationship.source_entity] += 1
            counts[relationship.target_entity] += 1
        for entity in entities:
            entity.relationship_count = counts[entity.id]
        return entities

    def _relationships(
        self,
        analysis: RepositoryAnalysis,
    ) -> list[ImpactRelationship]:
        relationships_by_key: dict[
            tuple[str, str, str],
            ImpactRelationship,
        ] = {}
        seen_file_imports: set[tuple[str, str, str]] = set()

        def add_relationship(relationship: ImpactRelationship) -> None:
            key = (
                relationship.source_entity,
                relationship.target_entity,
                relationship.relationship_type,
            )
            previous = relationships_by_key.get(key)
            if previous is not None:
                relationships_by_key[key] = previous.model_copy(
                    update={
                        "evidence": sorted(set(previous.evidence + relationship.evidence)),
                        "source_lines": sorted(
                            set(previous.source_lines + relationship.source_lines)
                        ),
                        "source_line": previous.source_line or relationship.source_line,
                    }
                )
                return
            relationships_by_key[key] = relationship

        for edge in analysis.entity_graph.edges:
            source_file = self._entity_file(analysis, edge.source)
            target_file = self._entity_file(analysis, edge.target)
            if source_file and target_file:
                seen_file_imports.add(
                    (source_file, target_file, edge.relationship)
                )
            evidence = [f"{edge.source} -> {edge.target} ({edge.relationship})"]
            if edge.source_lines:
                evidence.append(
                    "Extracted source lines: "
                    + ", ".join(str(line) for line in sorted(set(edge.source_lines)))
                )
            add_relationship(
                ImpactRelationship(
                    id=self._stable_id(f"graph:{edge.source}:{edge.target}:{edge.relationship}"),
                    source_entity=edge.source,
                    target_entity=edge.target,
                    relationship_type=edge.relationship,
                    direction="outgoing",
                    evidence_status="available",
                    evidence=evidence,
                    source_file=source_file,
                    target_file=target_file,
                    source_line=min(edge.source_lines) if edge.source_lines else None,
                    source_lines=sorted(set(edge.source_lines)),
                )
            )

        for edge in analysis.dependency_graph.edges:
            relationship_type = edge.relationship or "depends_on"
            seen_file_imports.add(
                (edge.source, edge.target, relationship_type)
            )
            add_relationship(
                ImpactRelationship(
                    id=self._stable_id(f"dependency:{edge.source}:{edge.target}:{relationship_type}"),
                    source_entity=f"file:{edge.source}",
                    target_entity=f"file:{edge.target}",
                    relationship_type=relationship_type,
                    direction="outgoing",
                    evidence_status="available",
                    evidence=[f"Resolved dependency: {edge.source} -> {edge.target}"],
                    source_file=edge.source,
                    target_file=edge.target,
                )
            )

        module_paths: dict[str, set[str]] = defaultdict(set)
        for ast_item in analysis.ast_analysis:
            parts = list(PurePosixPath(ast_item.path).with_suffix("").parts)
            if parts and parts[-1] == "__init__":
                parts.pop()
            for index in range(len(parts)):
                module_paths[".".join(parts[index:])].add(ast_item.path)
        for dependency in analysis.dependency_analysis:
            candidates = module_paths.get(dependency.target_module, set())
            if len(candidates) != 1:
                continue
            target_file = next(iter(candidates))
            file_key = (
                dependency.source_file,
                target_file,
                "imports",
            )
            if file_key in seen_file_imports:
                continue
            seen_file_imports.add(file_key)
            source_entity = f"file:{dependency.source_file}"
            target_entity = f"file:{target_file}"
            add_relationship(
                ImpactRelationship(
                    id=self._stable_id(
                        f"dependency-analysis:{dependency.source_file}:"
                        f"{target_file}:imports"
                    ),
                    source_entity=source_entity,
                    target_entity=target_entity,
                    relationship_type="imports",
                    direction="outgoing",
                    evidence_status="available",
                    evidence=[
                        f"Resolved import: {dependency.source_file} -> {dependency.target_module}"
                    ],
                    source_file=dependency.source_file,
                    target_file=target_file,
                )
            )

        source_paths = {
            source.path for source in analysis.source_files
        }
        module_paths: dict[str, set[str]] = defaultdict(set)
        for source_path in source_paths:
            module_paths[self._module_name_for_path(source_path)].add(source_path)

        def add_startup_target(
            source_path: str,
            target: str,
            line_number: int,
        ) -> None:
            match = re.fullmatch(
                r"([A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*):([A-Za-z_]\w*)",
                target.strip(),
            )
            if not match:
                return
            configured_module, configured_app = match.groups()
            target_paths = {
                path
                for module_name, paths in module_paths.items()
                if (
                    module_name == configured_module
                    or configured_module.endswith(f".{module_name}")
                    or module_name.endswith(f".{configured_module}")
                )
                for path in paths
            }
            if len(target_paths) != 1:
                return
            target_path = next(iter(target_paths))
            relationship_type = "startup_target"
            add_relationship(
                ImpactRelationship(
                    id=self._stable_id(
                        f"startup:{source_path}:{target_path}:{configured_app}"
                    ),
                    source_entity=f"file:{source_path}",
                    target_entity=f"file:{target_path}",
                    relationship_type=relationship_type,
                    direction="outgoing",
                    evidence_status="available",
                    evidence=[
                        f"Configured server startup target: "
                        f"{configured_module}:{configured_app}"
                    ],
                    source_file=source_path,
                    target_file=target_path,
                    source_line=line_number,
                    source_lines=[line_number],
                )
            )

        for candidate in [*analysis.source_files, *analysis.runtime_config_files]:
            if candidate.language.lower() in {"python", "py"}:
                try:
                    candidate_tree = ast.parse(candidate.content, filename=candidate.path)
                except SyntaxError:
                    candidate_tree = None
                if candidate_tree is not None:
                    for node in ast.walk(candidate_tree):
                        if not isinstance(node, ast.Call) or self._call_name(node.func) not in {
                            "uvicorn.run",
                            "gunicorn.run",
                        }:
                            continue
                        target = node.args[0] if node.args else next(
                            (
                                keyword.value
                                for keyword in node.keywords
                                if keyword.arg in {"app", "application"}
                            ),
                            None,
                        )
                        if isinstance(target, ast.Constant) and isinstance(target.value, str):
                            add_startup_target(
                                candidate.path,
                                target.value,
                                node.lineno,
                            )

            for line_number, line in enumerate(candidate.content.splitlines(), start=1):
                if line.lstrip().startswith("#"):
                    continue
                target_match = re.search(
                    r"\b(?:uvicorn|gunicorn)\b.*?"
                    r"([A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*):([A-Za-z_]\w*)",
                    line,
                    re.IGNORECASE,
                )
                if target_match:
                    add_startup_target(
                        candidate.path,
                        f"{target_match.group(1)}:{target_match.group(2)}",
                        line_number,
                    )
        return list(relationships_by_key.values())

    def _file_from_entity(self, entity_id: str) -> str | None:
        for prefix in ("file:", "function:", "class:", "method:", "module:"):
            if not entity_id.startswith(prefix):
                continue
            remainder = entity_id[len(prefix):]
            if prefix == "file:":
                return remainder
            parts = remainder.split(":")
            if parts:
                candidate = parts[0]
                if "/" in candidate or "." in candidate:
                    return candidate
        return None

    def _entity_file(
        self,
        analysis: RepositoryAnalysis,
        entity_id: str,
    ) -> str | None:
        if entity_id.startswith("module:"):
            module_name = entity_id.removeprefix("module:")
            normalized_module = module_name.replace("/", ".").replace("\\", ".")
            for ast_item in analysis.ast_analysis:
                parts = list(PurePosixPath(ast_item.path).with_suffix("").parts)
                if parts and parts[-1] == "__init__":
                    parts.pop()
                module_names = {
                    ".".join(parts[index:])
                    for index in range(len(parts))
                }
                if normalized_module in module_names:
                    return ast_item.path
        path = self._file_from_entity(entity_id)
        known_paths = {
            source_file.path
            for source_file in analysis.source_files
        } | {
            source_file.path
            for source_file in analysis.runtime_config_files
        } | {
            ast_item.path
            for ast_item in analysis.ast_analysis
        }
        if path in known_paths:
            return path
        return None

    def _analyze(
        self,
        analysis: RepositoryAnalysis,
        selected: ImpactEntity,
        change_type: str,
        change_description: str | None,
        max_depth: int,
        relationship_types: list[str],
        request: ImpactSimulateRequest | None = None,
        baseline: ArchitectureBaseline | None = None,
    ) -> ImpactResult:
        all_relationships = self._relationships(analysis)
        relationships = list(all_relationships)
        simulation_graph: ImpactGraphDelta | None = None
        relationships = [
            relationship
            for relationship in relationships
            if relationship.relationship_type in DEPENDENCY_RELATIONSHIP_TYPES
        ]
        if relationship_types:
            allowed = set(relationship_types)
            relationships = [
                relationship
                for relationship in relationships
                if relationship.relationship_type in allowed
            ]
        source_relationships = relationships

        signature_findings: list[SignatureCompatibilityFinding] = []
        dependency_simulation: DependencySimulationResult | None = None
        introduced_cycle_paths: list[list[str]] = []
        architecture_finding_count = 0

        if request and request.change_type == "signature_change":
            signature_findings = self._signature_compatibility(
                analysis,
                selected,
                request.proposed_signature,
            )

        if request and request.change_type == "dependency_change":
            dependency_simulation, introduced_cycle_paths = self._dependency_change_simulation(
                analysis,
                request,
            )

        if request and change_type in {
            "modify",
            "delete",
            "rename",
            "signature_change",
            "dependency_change",
        }:
            simulation_graph = self._simulation_graph(
                analysis,
                selected,
                change_type,
                request,
                signature_findings,
            )

        entity_by_id = {
            entity.id: entity for entity in self._build_entities(analysis)
        }
        owned_entities: list[ImpactEntity] = []
        if selected.file_path and selected.entity_type in {"file", "module"}:
            owned_entities = sorted(
                (
                    entity
                    for entity in entity_by_id.values()
                    if entity.file_path == selected.file_path
                    and entity.id != selected.id
                    and entity.entity_type != "file"
                ),
                key=lambda entity: (
                    entity.line_start or 0,
                    entity.entity_type,
                    entity.name,
                    entity.id,
                ),
            )
        elif selected.entity_type == "class":
            owned_ids = {
                relationship.target_entity
                for relationship in all_relationships
                if relationship.source_entity == selected.id
                and relationship.relationship_type in {"contains", "defines", "has_method"}
            }
            owned_entities = sorted(
                (
                    entity_by_id[entity_id]
                    for entity_id in owned_ids
                    if entity_id in entity_by_id
                ),
                key=lambda entity: (
                    entity.line_start or 0,
                    entity.name,
                    entity.id,
                ),
            )
        selected_aliases = {selected.id}
        is_file_selection = selected.entity_type in {"file", "module"}
        if is_file_selection and selected.file_path:
            selected_aliases.add(f"file:{selected.file_path}")
            file_level_relationships: dict[
                tuple[str, str, str],
                ImpactRelationship,
            ] = {}
            for relationship in relationships:
                source_entity = (
                    f"file:{relationship.source_file}"
                    if relationship.source_file
                    and f"file:{relationship.source_file}" in entity_by_id
                    else relationship.source_entity
                )
                target_entity = (
                    f"file:{relationship.target_file}"
                    if relationship.target_file
                    and f"file:{relationship.target_file}" in entity_by_id
                    else relationship.target_entity
                )
                if source_entity == target_entity:
                    continue
                key = (
                    source_entity,
                    target_entity,
                    relationship.relationship_type,
                )
                normalized = relationship.model_copy(
                    update={
                        "id": self._stable_id(
                            f"file-impact:{source_entity}:{target_entity}:"
                            f"{relationship.relationship_type}"
                        ),
                        "source_entity": source_entity,
                        "target_entity": target_entity,
                    }
                )
                prior = file_level_relationships.get(key)
                if prior:
                    file_level_relationships[key] = prior.model_copy(
                        update={
                            "evidence": sorted(
                                set(prior.evidence + normalized.evidence)
                            )
                        }
                    )
                else:
                    file_level_relationships[key] = normalized
            relationships = list(file_level_relationships.values())

        incoming: dict[str, list[ImpactRelationship]] = defaultdict(list)
        for relationship in relationships:
            incoming[relationship.target_entity].append(relationship)

        direct_by_id: dict[str, ImpactEntity] = {}
        direct_relationships_by_entity: dict[str, dict[str, ImpactRelationship]] = defaultdict(dict)
        for relationship in relationships:
            is_incoming = (
                relationship.target_entity in selected_aliases
                or (
                    is_file_selection
                    and selected.file_path is not None
                    and relationship.target_file == selected.file_path
                )
            )
            if not is_incoming:
                continue
            if (
                is_file_selection
                and selected.file_path
                and relationship.source_file == selected.file_path
            ):
                continue
            if relationship.source_entity in selected_aliases:
                continue
            entity = entity_by_id.get(relationship.source_entity)
            if entity is None and relationship.source_file:
                entity = entity_by_id.get(f"file:{relationship.source_file}")
            if entity is None or entity.id == selected.id:
                continue
            direct_by_id.setdefault(entity.id, entity)
            direct_relationships_by_entity[entity.id][relationship.id] = relationship

        direct_entities = list(direct_by_id.values())
        direct_relationships_by_id = {
            relationship.id: relationship
            for by_entity in direct_relationships_by_entity.values()
            for relationship in by_entity.values()
        }
        direct_relationships = list(direct_relationships_by_id.values())
        outgoing_by_key: dict[tuple[str, str, str], ImpactRelationship] = {}
        for relationship in relationships:
            is_outgoing = (
                relationship.source_file == selected.file_path
                and relationship.target_file != selected.file_path
                if is_file_selection and selected.file_path
                else relationship.source_entity == selected.id
                and relationship.target_entity != selected.id
            )
            if not is_outgoing:
                continue
            outgoing_by_key.setdefault(
                (
                    relationship.source_entity,
                    relationship.target_entity,
                    relationship.relationship_type,
                ),
                relationship,
            )
        outgoing_dependencies = list(outgoing_by_key.values())
        transitive_by_id: dict[str, ImpactEntity] = {}
        transitive_relationships_by_entity: dict[str, dict[str, ImpactRelationship]] = defaultdict(dict)
        paths: list[list[str]] = [
            [entity.id, selected.id]
            for entity in direct_entities
        ]
        if is_file_selection and selected.file_path:
            affected_symbol_entities: dict[str, ImpactEntity] = {}
            for relationship in source_relationships:
                if (
                    relationship.target_file != selected.file_path
                    or relationship.source_file == selected.file_path
                    or not relationship.source_entity.startswith(
                        ("function:", "class:", "method:")
                    )
                ):
                    continue
                entity = entity_by_id.get(relationship.source_entity)
                if entity:
                    affected_symbol_entities.setdefault(entity.id, entity)
            affected_symbols = [
                self._finding(
                    analysis,
                    entity,
                    "directly_affected_symbol",
                    "impact",
                    "medium",
                    "This source symbol has an extracted relationship to the selected file.",
                    [
                        relationship
                        for relationship in source_relationships
                        if relationship.source_entity == entity.id
                        and relationship.target_file == selected.file_path
                    ],
                    [entity.id, selected.id],
                )
                for entity in sorted(
                    affected_symbol_entities.values(),
                    key=lambda item: (item.file_path or "", item.line_start or 0, item.id),
                )
            ]
        else:
            affected_symbols = []
        queue: deque[tuple[str, list[str]]] = deque(
            (entity.id, [entity.id, selected.id]) for entity in direct_entities
        )
        visited_depth = {selected.id: 0}
        direct_ids = {entity.id for entity in direct_entities}
        while queue:
            current, path = queue.popleft()
            depth = len(path) - 1
            if depth >= max_depth:
                continue
            for relationship in incoming.get(current, []):
                parent = relationship.source_entity
                if parent in selected_aliases or parent in path:
                    continue
                if (
                    is_file_selection
                    and selected.file_path
                    and relationship.source_file == selected.file_path
                ):
                    continue
                next_path = [parent] + path
                if next_path not in paths:
                    paths.append(next_path)
                entity = entity_by_id.get(parent)
                if entity is None and relationship.source_file:
                    entity = entity_by_id.get(f"file:{relationship.source_file}")
                if entity and entity.id not in direct_ids:
                    if (
                        not is_file_selection
                        or entity.file_path != selected.file_path
                    ):
                        transitive_by_id.setdefault(entity.id, entity)
                        transitive_relationships_by_entity[entity.id][
                            relationship.id
                        ] = relationship
                if parent not in visited_depth or visited_depth[parent] > depth + 1:
                    visited_depth[parent] = depth + 1
                    queue.append((parent, next_path))
        transitive_entities = list(transitive_by_id.values())
        impact_relationships_by_id = {
            relationship.id: relationship
            for relationship in direct_relationships
        }
        for by_entity in transitive_relationships_by_entity.values():
            impact_relationships_by_id.update(by_entity)
        impact_relationships_by_id.update(
            {
                relationship.id: relationship
                for relationship in relationships
                if (
                    relationship.source_entity in selected_aliases
                    or relationship.target_entity in selected_aliases
                    or (
                        is_file_selection
                        and selected.file_path
                        and selected.file_path
                        in {relationship.source_file, relationship.target_file}
                    )
                )
            }
        )

        direct_findings = [
            self._finding(
                analysis,
                entity,
                "directly_affected",
                "impact",
                "high" if entity.entity_type in {"class", "module", "file"} else "medium",
                "Potential direct impact supported by an incoming graph relationship.",
                list(direct_relationships_by_entity[entity.id].values()),
                [entity.id, selected.id],
            )
            for entity in direct_entities
        ]
        transitive_findings = [
            self._finding(
                analysis,
                entity,
                "indirectly_affected",
                "impact",
                "medium",
                "Potential indirect impact through a transitive incoming dependency.",
                list(transitive_relationships_by_entity[entity.id].values()),
                next((path for path in paths if path[0] == entity.id), [entity.id, selected.id]),
            )
            for entity in transitive_entities
        ]

        test_paths = [
            entity.file_path
            for entity in direct_entities + transitive_entities
            if entity.file_path
            and (
                "test" in {part.lower() for part in PurePosixPath(entity.file_path).parts[:-1]}
                or PurePosixPath(entity.file_path).name.lower().startswith("test")
                or PurePosixPath(entity.file_path).name.lower().endswith("_test.py")
            )
        ]
        affected_tests = sorted(set(test_paths))
        direct_affected_files = sorted(
            {
                entity.file_path
                for entity in direct_entities
                if entity.file_path and entity.file_path != selected.file_path
            }
        )
        transitive_affected_files = sorted(
            {
                entity.file_path
                for entity in transitive_entities
                if entity.file_path and entity.file_path != selected.file_path
            }
        )
        affected_files = sorted(
            set(direct_affected_files) | set(transitive_affected_files)
        )
        architecture_consequences: list[str] = []
        affected_components = sorted(
            {
                component.name
                for component in analysis.architecture_analysis.components
                if any(
                    path in component.files
                    for path in (
                        [selected.file_path] if selected.file_path else []
                    ) + [
                        entity.file_path
                        for entity in direct_entities + transitive_entities
                    ]
                )
            }
        )
        startup_impact = self._entry_point_evidence(analysis, selected)
        public_api_evidence = self._public_api_evidence(
            analysis,
            selected,
            direct_relationships,
        )
        if startup_impact.evidence:
            architecture_consequences.append(
                f"Startup assessment ({startup_impact.role}, {startup_impact.status}): "
                + "; ".join(startup_impact.evidence)
                + "."
            )
        architecture_consequences.extend(startup_impact.limitations)
        if public_api_evidence:
            architecture_consequences.append(
                "Public API evidence: " + "; ".join(public_api_evidence) + "."
            )
        if (
            request
            and request.change_type == "delete"
            and simulation_graph
            and (
                simulation_graph.removed_relationships
                or simulation_graph.original_entity_count
                != simulation_graph.simulated_entity_count
            )
        ):
            removed_relationship_count = (
                len(simulation_graph.removed_relationships)
            )
            removed_entity_count = (
                simulation_graph.original_entity_count
                - simulation_graph.simulated_entity_count
            )
            entity_label = "entity" if removed_entity_count == 1 else "entities"
            relationship_label = (
                "relationship" if removed_relationship_count == 1 else "relationships"
            )
            architecture_consequences.append(
                f"DELETE simulation removes {removed_entity_count} graph {entity_label} and "
                f"{removed_relationship_count} {relationship_label} from a graph copy."
            )
        if request and request.change_type == "modify":
            architecture_consequences.append(
                "No source diff was supplied; changed symbols and signature compatibility cannot be verified from the change description alone."
            )
        if dependency_simulation:
            architecture_consequences.append(
                f"Temporary dependency {dependency_simulation.action}: "
                f"{dependency_simulation.source_component} -> {dependency_simulation.target_component} "
                f"({dependency_simulation.relationship_type})."
            )
            if dependency_simulation.already_exists:
                architecture_consequences.append("The proposed dependency already exists in the original graph.")
            if dependency_simulation.introduced_cycle:
                architecture_consequences.append(
                    "The proposed dependency introduced a potential component cycle."
                )
            if dependency_simulation.newly_affected_components:
                architecture_consequences.append(
                    "Newly affected components: "
                    + ", ".join(dependency_simulation.newly_affected_components)
                    + "."
                )
        if request and request.change_type == "dependency_change" and request.dependency_change:
            hypothetical = deepcopy(analysis)
            hypothetical_architecture = deepcopy(analysis.architecture_analysis)
            source = request.dependency_change.source_component
            target = request.dependency_change.target_component
            relationship_type = request.dependency_change.relationship_type
            action = request.dependency_change.action or (
                "remove"
                if request.change_description
                and "remove" in request.change_description.lower()
                else "add"
            )
            if action == "add" and source and target:
                if not any(
                    item.source_component == source
                    and item.target_component == target
                    and item.relationship_type == relationship_type
                    for item in hypothetical_architecture.relationships
                ):
                    hypothetical_architecture.relationships.append(
                        ArchitectureRelationship(
                            source_component=source,
                            target_component=target,
                            relationship_type=relationship_type,
                            label="Hypothetical dependency",
                            evidence_count=1,
                            confidence="low",
                            supporting_files=[],
                        )
                    )
            elif action == "remove" and source and target:
                hypothetical_architecture.relationships = [
                    item
                    for item in hypothetical_architecture.relationships
                    if not (
                        item.source_component == source
                        and item.target_component == target
                    )
                ]
            hypothetical.architecture_analysis = hypothetical_architecture
            drift = ArchitectureDriftAnalyzer().analyze(
                hypothetical,
                baseline=baseline,
                expected=None,
            )
            relevant = [
                finding
                for finding in drift.findings
                if finding.category in {
                    "forbidden_dependency",
                    "circular_dependency",
                    "unexpected_coupling",
                    "unexpected_structural_change",
                }
            ]
            architecture_finding_count = len(relevant)
            if relevant:
                architecture_consequences.append(
                    "Existing architecture drift findings that may intersect the change: "
                    + ", ".join(
                        f"{finding.category} ({finding.source_component}"
                        + (
                            f" -> {finding.target_component}"
                            if finding.target_component
                            else ""
                        )
                        + ")"
                        for finding in relevant[:8]
                    )
                    + "."
                )
        if baseline is None and request and request.change_type == "dependency_change":
            architecture_consequences.append(
                "No confirmed architecture baseline is available; baseline-only drift impact cannot be assessed."
            )
        if request and request.change_type == "dependency_change" and request.dependency_change:
            source = request.dependency_change.source_component
            target = request.dependency_change.target_component
            if source and target:
                architecture_consequences.extend(
                    f"Proposed dependency change: {source} -> {target} ({request.dependency_change.relationship_type})."
                )
        if not affected_components:
            architecture_consequences.append(
                "Affected components could not be mapped reliably to the recovered architecture."
            )

        risk = self._redesigned_risk(
            direct_findings,
            transitive_findings,
            analysis,
            affected_tests,
            len(affected_components),
            architecture_finding_count,
            signature_findings,
            dependency_simulation,
            selected,
            direct_relationships,
            simulation_graph,
            startup_impact,
            public_api_evidence,
        )
        if request and request.change_type == "modify":
            risk.limitations.append(
                "Modification impact reflects the current dependency neighborhood; no proposed source diff was available to identify exact changed symbols."
            )
        recommendations = self._recommendations(change_type, selected, affected_tests)
        impact_id = uuid4().hex
        if is_file_selection and selected.file_path:
            neighborhood_paths = set(affected_files) | {selected.file_path}
            result_relationships = [
                relationship
                for relationship in source_relationships
                if (
                    relationship.source_file in neighborhood_paths
                    and relationship.target_file in neighborhood_paths
                )
                or relationship.source_entity in selected_aliases
                or relationship.target_entity in selected_aliases
                or selected.file_path
                in {relationship.source_file, relationship.target_file}
            ]
        else:
            result_relationships = list(impact_relationships_by_id.values())
        impact_graph = self._impact_subgraph(
            analysis,
            selected,
            all_relationships,
            direct_entities,
            transitive_entities,
            paths,
            direct_affected_files,
            transitive_affected_files,
            affected_tests,
            affected_symbols,
            owned_entities,
            outgoing_dependencies,
            simulation_graph,
            relationship_types,
        )
        human_explanation = self._human_explanation(
            change_type,
            selected,
            direct_affected_files,
            transitive_affected_files,
            startup_impact,
            simulation_graph,
        )
        return ImpactResult(
            impact_id=impact_id,
            impact_engine_version=IMPACT_ENGINE_VERSION,
            source_analysis_id=analysis.analysis_id,
            source_commit_id=analysis.coverage.commit_id if analysis.coverage else None,
            repository=self._repository_id(analysis),
            selected_entity=selected,
            change_type=change_type,
            change_description=change_description,
            human_explanation=human_explanation,
            rename_to=request.rename_to if request else None,
            direct_impact=direct_findings,
            transitive_impact=transitive_findings,
            affected_symbols=affected_symbols,
            owned_entities=owned_entities,
            outgoing_dependencies=outgoing_dependencies,
            direct_affected_files=direct_affected_files,
            transitive_affected_files=transitive_affected_files,
            affected_files=affected_files,
            potentially_affected_tests=affected_tests,
            paths=paths,
            affected_components=affected_components,
            architecture_consequences=architecture_consequences,
            recommendations=recommendations,
            risk=risk,
            coverage=self._coverage(analysis),
            relationships=result_relationships,
            impact_graph=impact_graph,
            startup_impact=startup_impact,
            signature_compatibility=signature_findings,
            dependency_simulation=dependency_simulation,
            introduced_cycle_paths=introduced_cycle_paths,
            simulation_graph=simulation_graph,
        )

    def _impact_subgraph(
        self,
        analysis: RepositoryAnalysis,
        selected: ImpactEntity,
        relationships: list[ImpactRelationship],
        direct_entities: list[ImpactEntity],
        transitive_entities: list[ImpactEntity],
        paths: list[list[str]],
        direct_files: list[str],
        transitive_files: list[str],
        test_paths: list[str],
        affected_symbols: list[ImpactFinding],
        owned_entities: list[ImpactEntity],
        outgoing_dependencies: list[ImpactRelationship],
        simulation_graph: ImpactGraphDelta | None,
        relationship_types: list[str],
    ) -> ImpactSubgraph:
        relationship_map = {relationship.id: relationship for relationship in relationships}
        removed_relationships = (
            simulation_graph.removed_relationships if simulation_graph else []
        )
        changed_relationships = (
            simulation_graph.changed_relationships if simulation_graph else []
        )
        unresolved_relationships = (
            simulation_graph.newly_unresolved_references if simulation_graph else []
        )
        for relationship in removed_relationships + unresolved_relationships:
            relationship_map.setdefault(relationship.id, relationship)
        for relationship in changed_relationships:
            relationship_map[relationship.id] = relationship

        selected_path = selected.file_path
        path_pairs: set[tuple[str | None, str | None]] = set()
        for path in paths:
            for source_id, target_id in zip(path, path[1:]):
                path_pairs.add(
                    (
                        self._entity_file(analysis, source_id)
                        or self._file_from_entity(source_id),
                        self._entity_file(analysis, target_id)
                        or self._file_from_entity(target_id),
                    )
                )
        outgoing_paths = {
            relationship.target_file
            for relationship in outgoing_dependencies
            if relationship.target_file
        }
        direct_paths = set(direct_files)
        transitive_paths = set(transitive_files)
        test_path_set = set(test_paths)
        delta_relationship_ids = {
            relationship.id
            for relationship in (
                removed_relationships
                + changed_relationships
                + unresolved_relationships
            )
        }
        relevant_relationships: list[ImpactRelationship] = []
        allowed_types = set(relationship_types)
        for relationship in relationship_map.values():
            if (
                allowed_types
                and relationship.relationship_type in DEPENDENCY_RELATIONSHIP_TYPES
                and relationship.relationship_type not in allowed_types
            ):
                continue
            selected_incident = (
                relationship.source_entity == selected.id
                or relationship.target_entity == selected.id
                or (
                    selected_path
                    and selected.entity_type in {"file", "module"}
                    and selected_path
                    in {relationship.source_file, relationship.target_file}
                )
            )
            owned_structure = (
                selected_path
                and relationship.source_file == selected_path
                and relationship.target_file == selected_path
                and relationship.relationship_type
                not in DEPENDENCY_RELATIONSHIP_TYPES
            )
            path_relationship = (
                relationship.source_file,
                relationship.target_file,
            ) in path_pairs
            outgoing_relationship = (
                relationship.source_file == selected_path
                and relationship.target_file in outgoing_paths
            )
            startup_relationship = (
                relationship.relationship_type == "startup_target"
                and relationship.target_file == selected_path
            )
            if (
                selected_incident
                or owned_structure
                or path_relationship
                or outgoing_relationship
                or startup_relationship
                or relationship.id in delta_relationship_ids
            ):
                relevant_relationships.append(relationship)

        entity_by_id = {
            entity.id: entity for entity in self._build_entities(analysis)
        }
        component_by_id = {
            f"component:{component.name}": component
            for component in analysis.architecture_analysis.components
        }
        node_ids = {selected.id}
        node_ids.update(entity.id for entity in direct_entities)
        node_ids.update(entity.id for entity in transitive_entities)
        node_ids.update(finding.entity_id for finding in affected_symbols)
        node_ids.update(entity.id for entity in owned_entities)
        node_ids.update(
            entity.id
            for entity in (
                simulation_graph.removed_entities if simulation_graph else []
            )
        )
        for relationship in relevant_relationships:
            node_ids.update(
                (relationship.source_entity, relationship.target_entity)
            )

        unresolved_entity_ids = {
            relationship.source_entity
            for relationship in unresolved_relationships
        }
        removed_entity_ids = {
            entity.id
            for entity in (
                simulation_graph.removed_entities if simulation_graph else []
            )
        }
        direct_entity_ids = {
            entity.id for entity in direct_entities
        } | {finding.entity_id for finding in affected_symbols}
        transitive_entity_ids = {entity.id for entity in transitive_entities}
        owned_entity_ids = {entity.id for entity in owned_entities}
        startup_source_paths = {
            relationship.source_file
            for relationship in relationships
            if relationship.relationship_type == "startup_target"
            and relationship.target_file == selected_path
            and relationship.source_file
        }

        def entity_for(entity_id: str) -> ImpactEntity | None:
            entity = entity_by_id.get(entity_id)
            if entity:
                return entity
            component = component_by_id.get(entity_id)
            if component:
                return ImpactEntity(
                    id=entity_id,
                    name=component.name,
                    entity_type="component",
                    file_path=component.representative_path,
                    repository=self._repository_id(analysis),
                    relationship_count=0,
                    confidence=component.confidence,
                )
            return None

        node_by_id: dict[str, ImpactGraphNode] = {}
        for entity_id in node_ids:
            entity = entity_for(entity_id)
            if entity is None:
                continue
            classifications: list[str] = []
            if entity.id == selected.id:
                classifications.append("selected")
            elif entity.id in owned_entity_ids:
                classifications.append("owned")
            elif entity.file_path in direct_paths or entity.id in direct_entity_ids:
                classifications.append("direct")
            elif entity.file_path in transitive_paths or entity.id in transitive_entity_ids:
                classifications.append("transitive")
            elif entity.file_path in outgoing_paths:
                classifications.append("outgoing")
            if entity.file_path in startup_source_paths:
                classifications.append("startup")
            if entity.file_path in test_path_set:
                classifications.append("test")
            if not classifications:
                classifications.append("related")
            states: list[str] = []
            if entity.id in removed_entity_ids:
                states.append("removed")
            if entity.id in unresolved_entity_ids:
                states.append("unresolved")
            node_by_id[entity.id] = ImpactGraphNode(
                entity=entity,
                classifications=classifications,
                states=states or ["existing"],
            )

        removed_ids = {item.id for item in removed_relationships}
        changed_ids = {item.id for item in changed_relationships}
        unresolved_ids = {item.id for item in unresolved_relationships}
        edge_by_id: dict[str, ImpactGraphEdge] = {}
        for relationship in relevant_relationships:
            classifications: list[str] = []
            if relationship.relationship_type == "startup_target":
                classifications.append("startup")
            if (
                relationship.target_file == selected_path
                and relationship.source_file != selected_path
            ):
                classifications.append("direct")
            elif (
                relationship.source_file == selected_path
                and relationship.target_file != selected_path
            ):
                classifications.append("outgoing")
            elif (
                relationship.source_file == selected_path
                and relationship.target_file == selected_path
                and relationship.relationship_type
                not in DEPENDENCY_RELATIONSHIP_TYPES
            ):
                classifications.append("owned")
            elif (
                relationship.source_file,
                relationship.target_file,
            ) in path_pairs:
                classifications.append("transitive")
            if (
                relationship.source_file in test_path_set
                or relationship.target_file in test_path_set
            ):
                classifications.append("test")
            if relationship.id in changed_ids:
                classifications.append("hypothetical")
            if not classifications:
                classifications.append("related")
            states = []
            if relationship.id in removed_ids:
                states.append("removed")
            if relationship.id in unresolved_ids:
                states.append("unresolved")
            if (
                relationship.id in changed_ids
                or relationship.evidence_status == "hypothetical"
            ):
                states.append("hypothetical")
            edge_by_id[relationship.id] = ImpactGraphEdge(
                relationship=relationship,
                classifications=classifications,
                states=states or ["existing"],
            )

        return ImpactSubgraph(
            nodes=sorted(
                node_by_id.values(),
                key=lambda node: (
                    node.entity.file_path or "",
                    node.entity.line_start or 0,
                    node.entity.name,
                    node.entity.id,
                ),
            ),
            edges=sorted(
                edge_by_id.values(),
                key=lambda edge: (
                    edge.relationship.source_entity,
                    edge.relationship.target_entity,
                    edge.relationship.relationship_type,
                    edge.relationship.id,
                ),
            ),
        )

    def _human_explanation(
        self,
        change_type: str,
        selected: ImpactEntity,
        direct_files: list[str],
        transitive_files: list[str],
        startup_impact: ImpactStartupImpact,
        simulation_graph: ImpactGraphDelta | None,
    ) -> str:
        target = selected.file_path or selected.name
        explanation = (
            f"The proposed {change_type.replace('_', ' ')} concerns {target}. "
            f"The recovered dependency graph identifies {len(set(direct_files))} "
            f"directly dependent files and {len(set(transitive_files))} unique "
            "transitive dependent files."
        )
        if change_type == "delete" and selected.entity_type in {"file", "module"}:
            if startup_impact.status == "verified":
                if startup_impact.role == "benchmark":
                    explanation += (
                        " Source evidence verifies a benchmark command-line role; "
                        "it does not establish application startup."
                    )
                else:
                    explanation += (
                        f" Source evidence verifies a {startup_impact.role.replace('_', ' ')} "
                        "startup or command-line role."
                    )
            else:
                explanation += (
                    " The file's startup role could not be verified, and its filename "
                    "was not used as evidence."
                )
            if simulation_graph:
                removed_entities = (
                    simulation_graph.original_entity_count
                    - simulation_graph.simulated_entity_count
                )
                removed_relationships = len(
                    {item.id for item in simulation_graph.removed_relationships}
                )
                explanation += (
                    f" The graph-copy simulation removes {removed_entities} entities "
                    f"and {removed_relationships} relationships."
                )
            explanation += (
                " External consumers and runtime deployment behavior were not assessed."
            )
        elif change_type == "modify":
            explanation += (
                " No proposed source diff was supplied, so exact changed symbols "
                "and signature compatibility could not be verified."
            )
        return explanation

    def _impact_entity_ids(
        self,
        analysis: RepositoryAnalysis,
        entities: list[ImpactEntity] | None = None,
        relationships: list[ImpactRelationship] | None = None,
    ) -> set[str]:
        if entities is None:
            entities = self._build_entities(analysis)
        if relationships is None:
            relationships = self._relationships(analysis)
        entity_ids = {
            entity.id for entity in entities
        }
        entity_ids.update(
            f"file:{node.id}" for node in analysis.dependency_graph.nodes
        )
        for relationship in relationships:
            entity_ids.add(relationship.source_entity)
            entity_ids.add(relationship.target_entity)
        return entity_ids

    def _simulation_graph(
        self,
        analysis: RepositoryAnalysis,
        selected: ImpactEntity,
        change_type: str,
        request: ImpactSimulateRequest | None = None,
        signature_findings: list[SignatureCompatibilityFinding] | None = None,
    ) -> ImpactGraphDelta:
        original_relationships = self._relationships(analysis)
        entity_by_id = {
            entity.id: entity
            for entity in self._build_entities(analysis)
        }
        entity_ids = self._impact_entity_ids(
            analysis,
            list(entity_by_id.values()),
            original_relationships,
        )
        entity_ids.add(selected.id)
        if selected.entity_type in {"file", "module"} and selected.file_path:
            entity_ids.update(
                entity.id
                for entity in entity_by_id.values()
                if entity.file_path == selected.file_path
            )

        def is_selected_entity(entity_id: str, file_path: str | None = None) -> bool:
            if entity_id == selected.id:
                return True
            if selected.entity_type not in {"file", "module"} or not selected.file_path:
                return False
            return (
                file_path == selected.file_path
                or self._entity_file(analysis, entity_id) == selected.file_path
            )

        removed_relationships = [
            relationship
            for relationship in original_relationships
            if change_type == "delete"
            and (
                is_selected_entity(
                    relationship.source_entity,
                    relationship.source_file,
                )
                or is_selected_entity(
                    relationship.target_entity,
                    relationship.target_file,
                )
            )
        ]
        unresolved_references = [
            relationship
            for relationship in removed_relationships
            if is_selected_entity(
                relationship.target_entity,
                relationship.target_file,
            )
            and not is_selected_entity(
                relationship.source_entity,
                relationship.source_file,
            )
            and relationship.relationship_type in DEPENDENCY_RELATIONSHIP_TYPES
        ]
        removed_node_ids = {
            entity_id
            for entity_id in entity_ids
            if change_type == "delete" and is_selected_entity(entity_id)
        }
        removed_entities = []
        for entity_id in sorted(removed_node_ids):
            entity = entity_by_id.get(entity_id)
            if entity is None:
                file_path = self._entity_file(analysis, entity_id) or self._file_from_entity(entity_id)
                entity_type = entity_id.split(":", 1)[0]
                entity = ImpactEntity(
                    id=entity_id,
                    name=PurePosixPath(file_path).name if file_path else entity_id,
                    entity_type=entity_type,
                    file_path=file_path,
                    repository=self._repository_id(analysis),
                    relationship_count=0,
                    confidence="low",
                )
            removed_entities.append(entity)
        changed_relationships: list[ImpactRelationship] = []
        added_relationship_count = 0
        if change_type == "rename" and request and request.rename_to:
            is_file_rename = selected.entity_type in {"file", "module"}
            rename_target = request.rename_to

            def renamed_entity_id(entity_id: str) -> str:
                if is_file_rename and selected.file_path:
                    prefix, separator, remainder = entity_id.partition(":")
                    if not separator:
                        return entity_id
                    if prefix in {"file", "function", "class", "method"}:
                        entity_path, suffix_separator, suffix = remainder.partition(":")
                        if entity_path == selected.file_path:
                            return f"{prefix}:{rename_target}{suffix_separator}{suffix}"
                    if prefix == "module" and self._entity_file(analysis, entity_id) == selected.file_path:
                        return f"module:{self._module_name_for_path(rename_target)}"
                    if entity_id == selected.id:
                        return f"file:{rename_target}"
                    return entity_id
                if entity_id != selected.id:
                    return entity_id
                entity_kind = selected.entity_type
                line = selected.line_start or 0
                if entity_kind == "method" and "." in selected.name:
                    class_name = selected.name.rsplit(".", 1)[0]
                    return f"method:{selected.file_path}:{class_name}.{rename_target}:{line}"
                if entity_kind in {"function", "class", "method"}:
                    return f"{entity_kind}:{selected.file_path}:{rename_target}:{line}"
                return entity_id

            renamed_source_relationships = [
                relationship
                for relationship in original_relationships
                if is_selected_entity(
                    relationship.source_entity,
                    relationship.source_file,
                )
            ]
            incoming_references = [
                relationship
                for relationship in original_relationships
                if is_selected_entity(
                    relationship.target_entity,
                    relationship.target_file,
                )
                and not is_selected_entity(
                    relationship.source_entity,
                    relationship.source_file,
                )
                and relationship.relationship_type in DEPENDENCY_RELATIONSHIP_TYPES
            ]
            renamed_relationships = [
                relationship.model_copy(
                    update={
                        "id": self._stable_id(
                            f"renamed:{relationship.id}:{rename_target}"
                        ),
                        "source_entity": renamed_entity_id(relationship.source_entity),
                        "target_entity": renamed_entity_id(relationship.target_entity),
                        "source_file": (
                            rename_target
                            if is_file_rename
                            and relationship.source_file == selected.file_path
                            else relationship.source_file
                        ),
                        "target_file": (
                            rename_target
                            if is_file_rename
                            and relationship.target_file == selected.file_path
                            else relationship.target_file
                        ),
                        "evidence_status": "hypothetical",
                        "evidence": relationship.evidence + [
                            f"Hypothetical rename from {selected.file_path or selected.name} "
                            f"to {rename_target}."
                        ],
                    }
                )
                for relationship in renamed_source_relationships
            ]
            removed_relationships.extend(
                renamed_source_relationships + incoming_references
            )
            unresolved_references.extend(incoming_references)
            changed_relationships.extend(renamed_relationships)
            added_relationship_count += len(renamed_relationships)

        if change_type == "signature_change" and signature_findings:
            incompatible_callers = {
                (finding.caller_entity_id, finding.call_line): finding
                for finding in signature_findings
                if finding.status == "incompatible"
            }
            for relationship in original_relationships:
                if (
                    relationship.target_entity != selected.id
                    or relationship.relationship_type not in {"calls", "references"}
                ):
                    continue
                finding = next(
                    (
                        finding
                        for (caller_id, call_line), finding in incompatible_callers.items()
                        if caller_id == relationship.source_entity
                        and (
                            call_line is None
                            or call_line in relationship.source_lines
                            or call_line == relationship.source_line
                        )
                    ),
                    None,
                )
                if finding:
                    changed_relationships.append(
                        relationship.model_copy(
                            update={
                                "evidence_status": "hypothetical",
                                "evidence": relationship.evidence + [
                                    f"Proposed signature is incompatible at call line {finding.call_line}."
                                ],
                            }
                        )
                    )
        if change_type == "dependency_change" and request and request.dependency_change:
            dependency = request.dependency_change
            source_component = dependency.source_component or ""
            target_component = dependency.target_component or ""
            component_files = {
                component.name: component.files
                for component in analysis.architecture_analysis.components
            }
            source_files = component_files.get(source_component, [])
            target_files = component_files.get(target_component, [])
            action = dependency.action or (
                "remove"
                if request.change_description
                and "remove" in request.change_description.lower()
                else "add"
            )
            matching_types = (
                {"imports", "depends_on"}
                if dependency.relationship_type in {"*", "depends_on"}
                else {dependency.relationship_type}
            )
            matching_relationships = [
                relationship
                for relationship in original_relationships
                if relationship.source_file in source_files
                and relationship.target_file in target_files
                and relationship.relationship_type in matching_types
            ]
            if action == "remove":
                removed_relationships.extend(matching_relationships)
            elif not matching_relationships:
                changed_relationships.append(
                    ImpactRelationship(
                        id=self._stable_id(
                            f"hypothetical:component:{source_component}:"
                            f"component:{target_component}:"
                            f"{dependency.relationship_type}"
                        ),
                        source_entity=f"component:{source_component}",
                        target_entity=f"component:{target_component}",
                        relationship_type=dependency.relationship_type,
                        direction="outgoing",
                        evidence_status="hypothetical",
                        evidence=[
                            f"Proposed component dependency: {source_component} -> {target_component}"
                        ],
                    )
                )
                added_relationship_count = 1

        removed_relationship_ids = {
            relationship.id for relationship in removed_relationships
        }
        original_entity_count = len(entity_ids)
        original_relationship_count = len(original_relationships)

        return ImpactGraphDelta(
            original_entity_count=original_entity_count,
            original_relationship_count=original_relationship_count,
            simulated_entity_count=original_entity_count - len(removed_node_ids),
            simulated_relationship_count=(
                original_relationship_count
                - len(removed_relationship_ids)
                + added_relationship_count
            ),
            removed_entities=removed_entities,
            removed_relationships=removed_relationships,
            changed_relationships=changed_relationships,
            newly_unresolved_references=unresolved_references,
        )

    def _find_entity(self, analysis: RepositoryAnalysis, entity_id: str) -> ImpactEntity | None:
        for entity in self._build_entities(analysis):
            if entity.id == entity_id:
                return entity
        return None

    def _signature_compatibility(
        self,
        analysis: RepositoryAnalysis,
        selected: ImpactEntity,
        proposed: ImpactSignatureChange | None,
    ) -> list[SignatureCompatibilityFinding]:
        if proposed is None:
            return []

        existing: tuple[list[SignatureParameter], str | None] | None = None
        caller_entities: list[tuple[str, str, str, int]] = []
        seen_call_sites: set[tuple[str, str, int]] = set()
        selected_call_name = selected.name.rsplit(".", 1)[-1]
        graph_caller_ids = {
            edge.source
            for edge in analysis.entity_graph.edges
            if edge.target == selected.id
            and edge.relationship in {"calls", "references"}
        }

        def matches_selected_call(expression: str) -> bool:
            return (
                expression == selected.name
                or expression == selected_call_name
                or expression.endswith(f".{selected_call_name}")
            )

        for ast_item in analysis.ast_analysis:
            for function in ast_item.function_details:
                function_id = f"function:{function.path}:{function.name}:{function.line_number}"
                if function_id == selected.id:
                    existing = (function.parameter_details or [
                        SignatureParameter(
                            name=name,
                            kind="positional_or_keyword",
                        )
                        for name in function.parameters
                    ], function.return_annotation)
                for call in function.call_references:
                    if (
                        matches_selected_call(call.expression)
                        and (
                            not graph_caller_ids
                            or function_id in graph_caller_ids
                        )
                    ):
                        call_site = (function_id, call.expression, call.line_number)
                        if call_site not in seen_call_sites:
                            seen_call_sites.add(call_site)
                            caller_entities.append(
                                (function_id, ast_item.path, call.expression, call.line_number)
                            )
            for class_item in ast_item.class_details:
                class_id = f"class:{class_item.path}:{class_item.name}:{class_item.line_number}"
                for method in class_item.methods:
                    method_id = f"method:{method.path}:{class_item.name}.{method.name}:{method.line_number}"
                    if method_id == selected.id:
                        existing = (method.parameter_details or [
                            SignatureParameter(
                                name=name,
                                kind="positional_or_keyword",
                            )
                            for name in method.parameters
                        ], method.return_annotation)
                        existing = (
                            [
                                parameter
                                for parameter in existing[0]
                                if parameter.name not in {"self", "cls"}
                            ],
                            existing[1],
                        )
                    for call in method.call_references:
                        if (
                            matches_selected_call(call.expression)
                            and (
                                not graph_caller_ids
                                or method_id in graph_caller_ids
                            )
                        ):
                            call_site = (method_id, call.expression, call.line_number)
                            if call_site not in seen_call_sites:
                                seen_call_sites.add(call_site)
                                caller_entities.append(
                                    (method_id, method.path, call.expression, call.line_number)
                                )
                if class_id == selected.id:
                    constructor = next(
                        (
                            method
                            for method in class_item.methods
                            if method.name == "__init__"
                        ),
                        None,
                    )
                    constructor_parameters = (
                        constructor.parameter_details
                        or [
                            SignatureParameter(
                                name=name,
                                kind="positional_or_keyword",
                            )
                            for name in constructor.parameters
                        ]
                        if constructor
                        else []
                    )
                    existing = (
                        [
                            parameter
                            for parameter in constructor_parameters
                            if parameter.name not in {"self", "cls"}
                        ],
                        constructor.return_annotation if constructor else None,
                    )

        if existing is None:
            return [SignatureCompatibilityFinding(
                id=f"signature-{self._stable_id(selected.id)[:12]}",
                caller_entity_id=selected.id,
                caller_name=selected.name,
                caller_file=selected.file_path,
                status="uncertain",
                severity="medium",
                confidence="low",
                description="Existing signature details are unavailable.",
                evidence=["No function or method parameter metadata was found for the selected entity."],
                recommended_action="Inspect the source signature and caller calls manually.",
            )]

        old_parameters, _ = existing
        proposed_parameters = proposed.proposed_parameter_details or [
            SignatureParameter(
                name=name.split("=", 1)[0].split(":", 1)[0].strip(),
                kind="positional_or_keyword",
                required="=" not in name,
                default_value=(
                    name.split("=", 1)[1].strip()
                    if "=" in name
                    else None
                ),
                annotation=(
                    name.split(":", 1)[1].split("=", 1)[0].strip()
                    if ":" in name
                    else None
                ),
            )
            for name in proposed.proposed_parameters
        ]
        if selected.entity_type in {"method", "class"}:
            old_parameters = [
                parameter
                for parameter in old_parameters
                if parameter.name not in {"self", "cls"}
            ]
            proposed_parameters = [
                parameter
                for parameter in proposed_parameters
                if parameter.name not in {"self", "cls"}
            ]
        old_by_name = {parameter.name: parameter for parameter in old_parameters}
        proposed_by_name = {parameter.name: parameter for parameter in proposed_parameters}
        removed = [name for name in old_by_name if name not in proposed_by_name]
        added_required = [
            parameter.name
            for parameter in proposed_parameters
            if parameter.name not in old_by_name and parameter.required
        ]
        renamed_candidates = removed and added_required

        findings: list[SignatureCompatibilityFinding] = []
        if removed or added_required or renamed_candidates:
            findings.append(SignatureCompatibilityFinding(
                id=f"signature-{self._stable_id(selected.id + ':signature')[:12]}",
                caller_entity_id=selected.id,
                caller_name=selected.name,
                caller_file=selected.file_path,
                status="incompatible" if removed or added_required else "uncertain",
                severity="high" if removed or added_required else "medium",
                confidence="high" if proposed.proposed_parameter_details or proposed.proposed_parameters else "medium",
                description=(
                    f"Removed parameters: {', '.join(removed) or 'none'}; "
                    f"newly required parameters: {', '.join(added_required) or 'none'}."
                ),
                evidence=[
                    f"Existing parameters: {', '.join(old_by_name) or 'none'}",
                    f"Proposed parameters: {', '.join(proposed_by_name) or 'none'}",
                ],
                recommended_action="Update compatible callers and add required arguments or defaults before adopting the signature.",
            ))

        old_names = [parameter.name for parameter in old_parameters]
        new_names = [parameter.name for parameter in proposed_parameters]
        if set(old_names) == set(new_names) and old_names != new_names:
            findings.append(SignatureCompatibilityFinding(
                id=f"signature-{self._stable_id(selected.id + ':ordering')[:12]}",
                caller_entity_id=selected.id,
                caller_name=selected.name,
                caller_file=selected.file_path,
                status="uncertain",
                severity="medium",
                confidence="high",
                description=f"Parameter ordering changed from [{', '.join(old_names)}] to [{', '.join(new_names)}].",
                evidence=[f"Existing line: {selected.line_start}", f"Proposed order: {', '.join(new_names)}"],
                recommended_action="Prefer keyword arguments and verify positional callers against the proposed order.",
            ))

        changed_defaults = []
        changed_annotations = []
        annotations_provided = bool(proposed.proposed_parameter_details) or any(
            ":" in parameter.split("=", 1)[0]
            for parameter in proposed.proposed_parameters
        )
        for name in sorted(set(old_by_name) & set(proposed_by_name)):
            old_parameter = old_by_name[name]
            new_parameter = proposed_by_name[name]
            if old_parameter.default_value != new_parameter.default_value:
                changed_defaults.append(
                    f"{name}: {old_parameter.default_value or 'required'} -> "
                    f"{new_parameter.default_value or 'required'}"
                )
            if (
                annotations_provided
                and old_parameter.annotation != new_parameter.annotation
            ):
                changed_annotations.append(
                    f"{name}: {old_parameter.annotation or 'untyped'} -> "
                    f"{new_parameter.annotation or 'untyped'}"
                )
        if changed_defaults or changed_annotations:
            findings.append(SignatureCompatibilityFinding(
                id=f"signature-{self._stable_id(selected.id + ':defaults-types')[:12]}",
                caller_entity_id=selected.id,
                caller_name=selected.name,
                caller_file=selected.file_path,
                status="uncertain",
                severity="medium",
                confidence="medium",
                description="Defaults or supported type annotations changed.",
                evidence=(
                    [f"Default changes: {'; '.join(changed_defaults)}"]
                    if changed_defaults
                    else []
                ) + (
                    [f"Annotation changes: {'; '.join(changed_annotations)}"]
                    if changed_annotations
                    else []
                ),
                recommended_action="Review callers for changed default semantics and type compatibility.",
            ))

        for caller_id, caller_file, _, call_line in caller_entities:
            caller_name = caller_id.rsplit(":", 2)[-2] if ":" in caller_id else caller_id
            ast_call: object | None = None
            for ast_item in analysis.ast_analysis:
                for function in ast_item.function_details:
                    if caller_id == f"function:{ast_item.path}:{function.name}:{function.line_number}":
                        ast_call = next(
                            (
                                call
                                for call in function.call_references
                                if matches_selected_call(call.expression)
                                and call.line_number == call_line
                            ),
                            None,
                        )
                for class_item in ast_item.class_details:
                    for method in class_item.methods:
                        if caller_id == f"method:{method.path}:{class_item.name}.{method.name}:{method.line_number}":
                            ast_call = next(
                                (
                                    call
                                    for call in method.call_references
                                    if matches_selected_call(call.expression)
                                    and call.line_number == call_line
                                ),
                                None,
                            )
            if ast_call is None:
                continue
            if getattr(ast_call, "has_star_arguments", False) or getattr(ast_call, "has_keyword_unpacking", False):
                findings.append(SignatureCompatibilityFinding(
                    id=f"signature-{self._stable_id(caller_id + f':dynamic:{call_line}')[:12]}",
                    caller_entity_id=caller_id,
                    caller_name=caller_name,
                    caller_file=caller_file,
                    call_line=call_line,
                    status="uncertain",
                    severity="medium",
                    confidence="low",
                    description="The call uses *args or **kwargs, preventing exact compatibility validation.",
                    evidence=[f"Call expression: {ast_call.expression}", f"Call line: {call_line}"],
                    recommended_action="Inspect dynamic argument construction and validate the caller at runtime.",
                ))
                continue
            positional_count = len(getattr(ast_call, "positional_arguments", []))
            keywords = set(getattr(ast_call, "keyword_arguments", {}).keys())
            positional_names = [
                parameter.name
                for parameter in proposed_parameters
                if parameter.kind in {"positional_only", "positional_or_keyword"}
            ]
            accepts_extra_positional = any(
                parameter.kind == "var_positional"
                for parameter in proposed_parameters
            )
            accepts_extra_keywords = any(
                parameter.kind == "var_keyword"
                for parameter in proposed_parameters
            )
            incompatible = (
                positional_count > len(positional_names)
                and not accepts_extra_positional
            )
            incompatible_keywords = sorted(
                keywords - set(new_names)
                if not accepts_extra_keywords
                else set()
            )
            supplied = set(positional_names[:positional_count]) | keywords
            missing_required = sorted(
                parameter.name
                for parameter in proposed_parameters
                if parameter.required
                and parameter.kind not in {"var_positional", "var_keyword"}
                and parameter.name not in supplied
            )
            if incompatible or incompatible_keywords or missing_required:
                findings.append(SignatureCompatibilityFinding(
                    id=f"signature-{self._stable_id(caller_id + f':incompatible:{call_line}')[:12]}",
                    caller_entity_id=caller_id,
                    caller_name=caller_name,
                    caller_file=caller_file,
                    call_line=call_line,
                    status="incompatible",
                    severity="high",
                    confidence="high",
                    description="Positional or keyword arguments are incompatible with the proposed signature.",
                    evidence=[
                        f"Call line: {call_line}",
                        f"Positional argument count: {positional_count}",
                        f"Keyword arguments: {', '.join(sorted(keywords)) or 'none'}",
                        f"Missing required arguments: {', '.join(missing_required) or 'none'}",
                    ],
                    recommended_action="Update the call arguments to match the proposed parameter names and ordering.",
                ))
            else:
                findings.append(SignatureCompatibilityFinding(
                    id=f"signature-{self._stable_id(caller_id + f':compatible:{call_line}')[:12]}",
                    caller_entity_id=caller_id,
                    caller_name=caller_name,
                    caller_file=caller_file,
                    call_line=call_line,
                    status="compatible",
                    severity="low",
                    confidence="high",
                    description="The call arguments match the proposed signature based on available AST evidence.",
                    evidence=[
                        f"Call line: {call_line}",
                        f"Positional argument count: {positional_count}",
                        f"Keyword arguments: {', '.join(sorted(keywords)) or 'none'}",
                    ],
                    recommended_action="No signature-specific caller update is indicated.",
                ))

        return findings

    def _dependency_change_simulation(
        self,
        analysis: RepositoryAnalysis,
        request: ImpactSimulateRequest,
    ) -> tuple[DependencySimulationResult, list[list[str]]]:
        dependency = request.dependency_change
        source_component = dependency.source_component if dependency and dependency.source_component else ""
        target_component = dependency.target_component if dependency and dependency.target_component else ""
        source_component_files = next(
            (
                component.files
                for component in analysis.architecture_analysis.components
                if component.name == source_component
            ),
            [],
        )
        target_component_files = next(
            (
                component.files
                for component in analysis.architecture_analysis.components
                if component.name == target_component
            ),
            [],
        )
        source_file = source_component_files[0] if source_component_files else None
        target_file = target_component_files[0] if target_component_files else None
        action = dependency.action or (
            "remove"
            if request.change_description
            and "remove" in request.change_description.lower()
            else "add"
        )
        relationship_type = dependency.relationship_type if dependency else "depends_on"

        original_edges = [
            {
                "source": edge.source,
                "target": edge.target,
                "relationship": edge.relationship or "depends_on",
            }
            for edge in analysis.dependency_graph.edges
        ]
        temp_edges = deepcopy(original_edges)
        matching_edges = [
            edge
            for edge in original_edges
            if edge["source"] in source_component_files
            and edge["target"] in target_component_files
            and (
                relationship_type == "*"
                or edge["relationship"] == relationship_type
                or (
                    relationship_type == "depends_on"
                    and edge["relationship"] == "imports"
                )
            )
        ]
        matching_architecture_relationships = [
            item
            for item in analysis.architecture_analysis.relationships
            if item.source_component == source_component
            and item.target_component == target_component
            and (
                relationship_type == "*"
                or item.relationship_type == relationship_type
            )
        ]
        already_exists = bool(
            matching_edges or matching_architecture_relationships
        )
        if action == "add" and source_file and target_file and not already_exists:
            temp_edges.append({
                "source": source_file,
                "target": target_file,
                "relationship": relationship_type,
            })
        elif action == "remove" and already_exists:
            temp_edges = [
                edge for edge in temp_edges
                if not (
                    edge["source"] in source_component_files
                    and edge["target"] in target_component_files
                )
            ]

        temp_architecture = deepcopy(analysis.architecture_analysis)
        if action == "add" and source_component and target_component:
            exists = any(
                item.source_component == source_component
                and item.target_component == target_component
                and item.relationship_type == relationship_type
                for item in temp_architecture.relationships
            )
            if not exists:
                temp_architecture.relationships.append(
                    ArchitectureRelationship(
                        source_component=source_component,
                        target_component=target_component,
                        relationship_type=relationship_type,
                        label="Hypothetical dependency",
                        evidence_count=1,
                        evidence=[],
                        confidence="low",
                        supporting_files=[
                            path for path in (source_file, target_file) if path
                        ],
                    )
                )
        elif action == "remove" and source_component and target_component:
            temp_architecture.relationships = [
                item for item in temp_architecture.relationships
                if not (
                    item.source_component == source_component
                    and item.target_component == target_component
                    and (
                        relationship_type == "*"
                        or item.relationship_type == relationship_type
                        or (
                            relationship_type == "depends_on"
                            and item.relationship_type == "imports"
                        )
                    )
                )
            ]

        def component_adjacency(
            relationships,
        ) -> dict[str, set[str]]:
            adjacency: dict[str, set[str]] = defaultdict(set)
            for item in relationships:
                adjacency[item.source_component].add(item.target_component)
            return adjacency

        def cycle_paths(adjacency: dict[str, set[str]]) -> list[list[str]]:
            paths: list[list[str]] = []
            for start in sorted(adjacency):
                stack: list[tuple[str, list[str]]] = [(start, [start])]
                while stack:
                    current, path = stack.pop()
                    for target in sorted(adjacency.get(current, set()), reverse=True):
                        if target == start and len(path) > 1:
                            cycle = path + [start]
                            canonical = tuple(sorted(set(cycle[:-1])))
                            if canonical:
                                rendered = tuple(cycle)
                                if rendered not in {
                                    tuple(existing)
                                    for existing in paths
                                }:
                                    paths.append(list(rendered))
                        elif target not in path and len(path) <= len(adjacency):
                            stack.append((target, path + [target]))
            return paths

        original_cycles = cycle_paths(
            component_adjacency(analysis.architecture_analysis.relationships)
        )
        temp_cycles = cycle_paths(component_adjacency(temp_architecture.relationships))
        original_cycle_keys = {
            tuple(sorted(set(path[:-1]))) for path in original_cycles
        }
        introduced = [
            path for path in temp_cycles
            if tuple(sorted(set(path[:-1]))) not in original_cycle_keys
        ]

        original_outgoing = sum(
            1
            for item in analysis.architecture_analysis.relationships
            if item.source_component == source_component
        )
        temp_outgoing = sum(
            1
            for item in temp_architecture.relationships
            if item.source_component == source_component
        )

        newly_affected = sorted(set(
            [target_component]
            if action == "add" and not already_exists and target_component
            else []
        ))
        result = DependencySimulationResult(
            action=action,
            source_component=source_component,
            target_component=target_component,
            source_file=source_file,
            target_file=target_file,
            relationship_type=relationship_type,
            original_dependency_edge_count=len(original_edges),
            simulated_dependency_edge_count=len(temp_edges),
            already_exists=already_exists,
            dependency_added=(
                action == "add"
                and not already_exists
            ),
            dependency_removed=(
                action == "remove"
                and bool(
                    matching_edges or matching_architecture_relationships
                )
            ),
            introduced_cycle=bool(introduced),
            cycle_paths=introduced,
            newly_affected_components=newly_affected,
            coupling_change=temp_outgoing - original_outgoing,
        )
        return result, introduced

    def _finding(
        self,
        analysis: RepositoryAnalysis,
        entity: ImpactEntity,
        classification: str,
        impact_type: str,
        severity: str,
        explanation: str,
        relationships: list[ImpactRelationship],
        path: list[str],
    ) -> ImpactFinding:
        relevant = [
            relationship
            for relationship in relationships
            if entity.id in {relationship.source_entity, relationship.target_entity}
            or (entity.file_path and entity.file_path in {relationship.source_file, relationship.target_file})
        ]
        evidence = sorted(
            {
                item
                for relationship in relevant
                for item in relationship.evidence
            }
        ) or ["Unavailable: no extracted graph evidence linked this entity"]
        return ImpactFinding(
            id=f"impact-{self._stable_id(f'{classification}:{entity.id}:{analysis.owner}:{analysis.name}')[:12]}",
            entity_id=entity.id,
            entity_name=entity.name,
            entity_type=entity.entity_type,
            classification=classification,
            impact_type=impact_type,
            severity=severity,
            confidence=entity.confidence,
            description=f"{entity.name} may be affected by the proposed change.",
            explanation=explanation,
            evidence=evidence,
            source_file=relevant[0].source_file if relevant else entity.file_path,
            target_file=relevant[0].target_file if relevant else None,
            path=path,
            relationship_types=sorted({relationship.relationship_type for relationship in relevant}),
            recommended_action="Inspect this entity and its referenced graph relationships before changing it.",
        )

    def _redesigned_risk(
        self,
        direct: list[ImpactFinding],
        transitive: list[ImpactFinding],
        analysis: RepositoryAnalysis,
        affected_tests: list[str],
        affected_component_count: int,
        architecture_finding_count: int,
        signature_findings: list[SignatureCompatibilityFinding],
        dependency_simulation: DependencySimulationResult | None,
        selected: ImpactEntity,
        relationships: list[ImpactRelationship],
        simulation_graph: ImpactGraphDelta | None,
        startup_impact: ImpactStartupImpact,
        public_api_evidence: list[str],
    ) -> ImpactRisk:
        caps = IMPACT_SCORING_CONFIGURATION
        breakage_caps = caps["breakage"]
        functionality_caps = caps["functionality"]

        direct_ids = {
            finding.entity_id
            for finding in direct
            if finding.entity_id != selected.id
        }
        transitive_ids = {
            finding.entity_id
            for finding in transitive
            if finding.entity_id != selected.id
        } - direct_ids

        direct_count = len(direct_ids)
        transitive_count = len(transitive_ids)
        direct_points = (
            breakage_caps["unique_direct_dependents"]
            if direct_count >= 4
            else 20 if direct_count == 3
            else 14 if direct_count == 2
            else 8 if direct_count == 1
            else 0
        )
        transitive_points = (
            breakage_caps["unique_transitive_dependents"]
            if transitive_count >= 4
            else 12 if transitive_count == 3
            else 9 if transitive_count == 2
            else 5 if transitive_count == 1
            else 0
        )

        startup_points = 0
        if startup_impact.status == "verified":
            if startup_impact.role == "web_application":
                startup_points = breakage_caps["verified_startup_importance"]
            elif startup_impact.role == "cli":
                startup_points = 6
            elif startup_impact.role == "benchmark":
                startup_points = 3
            elif startup_impact.role == "test_runner":
                startup_points = 2
        elif startup_impact.status == "ambiguous" and startup_impact.role == "web_application":
            startup_points = 4

        route_evidence = [
            evidence
            for evidence in public_api_evidence
            if evidence.lower().startswith("http route")
        ]
        public_points = min(
            breakage_caps["public_api_interface_exposure"],
            len(route_evidence) * 5 + (5 if public_api_evidence and not route_evidence else 0),
        )

        unresolved = (
            simulation_graph.newly_unresolved_references
            if simulation_graph
            else []
        )
        unresolved_ids = {item.id for item in unresolved}
        unresolved_points = min(
            breakage_caps["unresolved_references"],
            len(unresolved_ids) * 2,
        )
        test_points = min(
            breakage_caps["mapped_test_impact"],
            len(set(affected_tests)) * 2,
        )

        incoming_counts: dict[str, int] = defaultdict(int)
        inbound_relationship_evidence: dict[str, list[str]] = defaultdict(list)
        for relationship in self._relationships(analysis):
            if relationship.relationship_type in {"calls", "imports", "inherits", "depends_on", "references", "uses", "startup_target"}:
                incoming_counts[relationship.target_entity] += 1
                inbound_relationship_evidence[relationship.target_entity].extend(relationship.evidence)
        selected_in_degree = incoming_counts.get(selected.id, 0)
        max_in_degree = max(incoming_counts.values(), default=0)
        centrality_points = (
            min(
                breakage_caps["dependency_graph_centrality"],
                round(
                    breakage_caps["dependency_graph_centrality"]
                    * selected_in_degree
                    / max_in_degree
                ),
            )
            if selected_in_degree and max_in_degree
            else 0
        )
        architecture_points = min(
            breakage_caps["architecture_criticality"],
            affected_component_count,
        )

        breakage_breakdown = {
            "unique_direct_dependents": direct_points,
            "unique_transitive_dependents": transitive_points,
            "verified_startup_importance": startup_points,
            "public_api_interface_exposure": public_points,
            "unresolved_references": unresolved_points,
            "mapped_test_impact": test_points,
            "dependency_graph_centrality": centrality_points,
            "architecture_criticality": architecture_points,
        }
        system_breakage_score = min(100, sum(breakage_breakdown.values()))

        entity_by_id = {entity.id: entity for entity in self._build_entities(analysis)}
        owned_symbols = [
            entity
            for entity in entity_by_id.values()
            if entity.file_path == selected.file_path
            and entity.id != selected.id
            and entity.entity_type in {"function", "class", "method"}
        ] if selected.file_path else []
        owned_symbol_points = min(
            functionality_caps["owned_functions_classes_methods"],
            len({entity.id for entity in owned_symbols}) * 4,
        )

        command_route_points = 0
        if startup_impact.status == "verified" and startup_impact.role in {"web_application", "cli", "benchmark"}:
            command_route_points = (
                functionality_caps["verified_commands_routes_entry_points"]
                if startup_impact.role == "web_application"
                else 15 if startup_impact.role == "cli"
                else 8
            )
        command_route_points = min(
            functionality_caps["verified_commands_routes_entry_points"],
            command_route_points + min(10, len(route_evidence) * 5),
        )

        outgoing_dependencies = [
            relationship
            for relationship in self._relationships(analysis)
            if relationship.source_entity == selected.id
            or relationship.source_file == selected.file_path
        ]
        capability_evidence: list[str] = []
        if route_evidence:
            capability_evidence.extend(route_evidence)
        if owned_symbols:
            capability_evidence.append(
                f"{len(set(entity.id for entity in owned_symbols))} owned function/class/method definition(s) provide repository capabilities."
            )
        if outgoing_dependencies:
            capability_evidence.append(
                f"{len(set(item.id for item in outgoing_dependencies))} extracted outgoing relationship(s) describe use or integration."
            )
        workflow_points = (
            20
            if len(route_evidence) >= 2 or (
                len(set(entity.id for entity in owned_symbols)) >= 3
                and len(set(item.id for item in outgoing_dependencies)) >= 2
            )
            else 10
            if route_evidence or (
                owned_symbols and outgoing_dependencies
            )
            else 0
        )
        workflow_points = min(
            functionality_caps["repository_capabilities_workflows"],
            workflow_points,
        )

        component_evidence: list[str] = []
        owning_component_points = 0
        if selected.file_path:
            owning_components = [
                component
                for component in analysis.architecture_analysis.components
                if selected.file_path in component.files
            ]
            for component in owning_components:
                component_evidence.append(
                    f"{component.name}: {component.source_file_count} source file(s), {', '.join(sorted(component.files[:5]))}"
                )
                if component.source_file_count >= 5:
                    owning_component_points = max(
                        owning_component_points,
                        functionality_caps["owning_architecture_component"],
                    )
                elif component.source_file_count >= 2:
                    owning_component_points = max(
                        owning_component_points,
                        8,
                    )

        exported_points = min(
            functionality_caps["exported_public_symbols"],
            len(public_api_evidence) * 5,
        )

        integration_points = 0
        integration_evidence: list[str] = []
        source_file = next(
            (item for item in analysis.source_files if item.path == selected.file_path),
            None,
        )
        if source_file:
            lower = source_file.content.lower()
            integration_markers = [
                marker
                for marker in (
                    "sqlalchemy", "database", "redis", "requests.", "httpclient",
                    "boto3", "openai", "gemini", "groq", "fastapi", "flask",
                    "configuration", "config.yaml", "dotenv",
                )
                if marker in lower
            ]
            if integration_markers:
                integration_points = min(
                    functionality_caps["data_config_integration_responsibilities"],
                    5 + min(5, len(integration_markers) * 2),
                )
                integration_evidence.append(
                    f"{selected.file_path} contains confirmed integration/configuration markers: "
                    + ", ".join(sorted(set(integration_markers)))
                )

        functionality_breakdown = {
            "owned_functions_classes_methods": owned_symbol_points,
            "verified_commands_routes_entry_points": command_route_points,
            "repository_capabilities_workflows": workflow_points,
            "owning_architecture_component": owning_component_points,
            "exported_public_symbols": exported_points,
            "data_config_integration_responsibilities": integration_points,
        }
        functionality_loss_score = min(100, sum(functionality_breakdown.values()))

        overall_score = round(
            caps["overall_breakage_weight"] * system_breakage_score
            + caps["overall_functionality_weight"] * functionality_loss_score
        )
        overall_score = min(100, max(0, overall_score))

        def level(score: int) -> str:
            return (
                "low"
                if score < 25
                else "medium"
                if score < 50
                else "high"
                if score < 75
                else "critical"
            )

        breakage_contributions = [
            ImpactScoreContribution(
                factor="unique_direct_dependents",
                points=direct_points,
                cap=breakage_caps["unique_direct_dependents"],
                rationale="Unique files or symbols that have incoming relationships to the selected entity.",
                evidence=sorted({item for finding in direct for item in finding.evidence}),
            ),
            ImpactScoreContribution(
                factor="unique_transitive_dependents",
                points=transitive_points,
                cap=breakage_caps["unique_transitive_dependents"],
                rationale="Unique upstream dependents reached through deduplicated incoming paths.",
                evidence=sorted({item for finding in transitive for item in finding.evidence}),
            ),
            ImpactScoreContribution(
                factor="verified_startup_importance",
                points=startup_points,
                cap=breakage_caps["verified_startup_importance"],
                rationale="Verified application startup, command, route or CLI role.",
                evidence=startup_impact.evidence,
            ),
            ImpactScoreContribution(
                factor="public_api_interface_exposure",
                points=public_points,
                cap=breakage_caps["public_api_interface_exposure"],
                rationale="Verified routes or public interface evidence.",
                evidence=public_api_evidence,
            ),
            ImpactScoreContribution(
                factor="unresolved_references",
                points=unresolved_points,
                cap=breakage_caps["unresolved_references"],
                rationale="Unique unresolved references introduced by the simulated change.",
                evidence=[
                    item
                    for reference in unresolved
                    for item in reference.evidence
                ],
            ),
            ImpactScoreContribution(
                factor="mapped_test_impact",
                points=test_points,
                cap=breakage_caps["mapped_test_impact"],
                rationale="Mapped test files identified in the affected dependency neighborhood.",
                evidence=sorted(set(affected_tests)),
            ),
            ImpactScoreContribution(
                factor="dependency_graph_centrality",
                points=centrality_points,
                cap=breakage_caps["dependency_graph_centrality"],
                rationale="Normalized incoming-relationship centrality, with structural ownership excluded.",
                evidence=sorted(inbound_relationship_evidence.get(selected.id, [])),
            ),
            ImpactScoreContribution(
                factor="architecture_criticality",
                points=architecture_points,
                cap=breakage_caps["architecture_criticality"],
                rationale="Recovered architecture components affected by the selected file or dependent neighborhood.",
                evidence=[
                    f"{count} affected architecture component(s)."
                    for count in [affected_component_count]
                    if count
                ] + (
                    [f"{architecture_finding_count} architecture finding(s) intersect the change."]
                    if architecture_finding_count
                    else []
                ),
            ),
        ]
        functionality_contributions = [
            ImpactScoreContribution(
                factor="owned_functions_classes_methods",
                points=owned_symbol_points,
                cap=functionality_caps["owned_functions_classes_methods"],
                rationale="Meaningful function, class or method definitions owned by the selected file or class.",
                evidence=[
                    f"{entity.entity_type}: {entity.name} ({entity.file_path or 'path unavailable'})"
                    for entity in owned_symbols
                ],
            ),
            ImpactScoreContribution(
                factor="verified_commands_routes_entry_points",
                points=command_route_points,
                cap=functionality_caps["verified_commands_routes_entry_points"],
                rationale="Verified commands, route handlers or startup entry points removed or degraded.",
                evidence=startup_impact.evidence + route_evidence,
            ),
            ImpactScoreContribution(
                factor="repository_capabilities_workflows",
                points=workflow_points,
                cap=functionality_caps["repository_capabilities_workflows"],
                rationale="Confirmed repository capabilities supported by routes, owned definitions or extracted integrations.",
                evidence=capability_evidence,
            ),
            ImpactScoreContribution(
                factor="owning_architecture_component",
                points=owning_component_points,
                cap=functionality_caps["owning_architecture_component"],
                rationale="Importance of the recovered architecture component that owns the selected file.",
                evidence=component_evidence,
            ),
            ImpactScoreContribution(
                factor="exported_public_symbols",
                points=exported_points,
                cap=functionality_caps["exported_public_symbols"],
                rationale="Confirmed public symbols or interface evidence.",
                evidence=public_api_evidence,
            ),
            ImpactScoreContribution(
                factor="data_config_integration_responsibilities",
                points=integration_points,
                cap=functionality_caps["data_config_integration_responsibilities"],
                rationale="Source-confirmed data, configuration or integration responsibilities.",
                evidence=integration_evidence,
            ),
        ]

        breakage_formula = (
            "System Breakage Risk = normalized evidence points: unique direct dependents "
            "(25); transitive dependents (15); verified startup (15); public API (10); "
            "unresolved references (10); mapped tests (10); normalized graph centrality "
            "(10); architecture criticality (5)."
        )
        functionality_formula = (
            "Functionality Loss Impact = normalized evidence points: owned functions/classes/"
            "methods (20); commands/routes/entry points (25); capabilities/workflows (20); "
            "owning architecture component (15); public/exported symbols (10); "
            "data/config/integration responsibilities (10)."
        )
        overall_formula = (
            "Overall Change Impact = round(0.60 * System Breakage Risk "
            "+ 0.40 * Functionality Loss Impact), bounded to 0-100."
        )
        coverage = self._coverage(analysis)
        coverage_values = (
            coverage.ast_coverage_percent,
            coverage.graph_coverage_percent,
        )
        if any(value is None for value in coverage_values):
            confidence = "low"
        else:
            coverage_ratio = min(value for value in coverage_values if value is not None) / 100
            confidence = (
                "high"
                if coverage_ratio >= 0.8
                else "medium"
                if coverage_ratio >= 0.4
                else "low"
            )
        if selected.entity_type in {"file", "module"} and startup_impact.status != "verified":
            confidence = "medium" if confidence == "high" else "low" if confidence == "medium" else confidence

        breakage_explanation = (
            f"{direct_count} direct and {transitive_count} transitive dependents; "
            f"{len(unresolved_ids)} newly unresolved references; "
            f"{len(set(affected_tests))} mapped test areas."
        )
        functionality_explanation = (
            f"{len(set(entity.id for entity in owned_symbols))} owned functions/classes/methods; "
            f"{len(route_evidence)} verified route(s); "
            f"{len(outgoing_dependencies)} extracted outgoing relationship(s)."
        )
        limitations = [
            "Impact uses a relative 0-100 scale, not a probability of production failure.",
            "Confidence describes evidence coverage and is separate from the risk scores.",
            "Missing evidence is represented as unavailable or unknown, not as confident zero risk.",
            "External consumers and runtime deployment behavior were not assessed.",
        ]
        limitations.extend(coverage.limitations)
        limitations.extend(startup_impact.limitations)

        combined_contributions = breakage_contributions + functionality_contributions
        return ImpactRisk(
            score=overall_score,
            level=level(overall_score),
            confidence=confidence,
            formula=overall_formula,
            breakdown=ImpactRiskBreakdown(
                direct_entities=direct_points,
                transitive_entities=transitive_points,
                relationship_risk=centrality_points,
                entry_point_significance=startup_points,
                public_api_exposure=public_points,
                shared_component_significance=owning_component_points,
                architecture_impact=architecture_points,
                test_impact=test_points,
                unresolved_references=unresolved_points,
                completeness=0,
            ),
            contributions=combined_contributions,
            explanation=(
                f"System breakage risk {system_breakage_score}/100; "
                f"functionality loss impact {functionality_loss_score}/100; "
                f"overall change impact {overall_score}/100."
            ),
            limitations=list(dict.fromkeys(limitations)),
            system_breakage=ImpactDimensionRisk(
                score=system_breakage_score,
                level=level(system_breakage_score),
                formula=breakage_formula,
                breakdown=breakage_breakdown,
                contributions=breakage_contributions,
                explanation=breakage_explanation,
            ),
            functionality_loss=ImpactDimensionRisk(
                score=functionality_loss_score,
                level=level(functionality_loss_score),
                formula=functionality_formula,
                breakdown=functionality_breakdown,
                contributions=functionality_contributions,
                explanation=functionality_explanation,
            ),
            overall_score=overall_score,
        )

    def _legacy_risk(
        self,
        direct: list[ImpactFinding],
        transitive: list[ImpactFinding],
        analysis: RepositoryAnalysis,
        affected_tests: list[str],
        affected_component_count: int,
        architecture_finding_count: int,
        signature_findings: list[SignatureCompatibilityFinding],
        dependency_simulation: DependencySimulationResult | None,
        selected: ImpactEntity,
        relationships: list[ImpactRelationship],
        simulation_graph: ImpactGraphDelta | None,
        startup_impact: ImpactStartupImpact,
        public_api_evidence: list[str],
    ) -> ImpactRisk:
        unique_direct = {finding.entity_id for finding in direct}
        unique_transitive = {finding.entity_id for finding in transitive} - unique_direct
        direct_score = min(
            IMPACT_SCORE_CAPS["direct_entities"],
            len(unique_direct) * 3,
        )
        transitive_score = min(
            IMPACT_SCORE_CAPS["transitive_entities"],
            len(unique_transitive) * 2,
        )

        selected_relationships = {
            relationship.id: relationship for relationship in relationships
        }
        relationship_score = min(
            IMPACT_SCORE_CAPS["relationship_risk"],
            sum(
                RELATIONSHIP_IMPORTANCE.get(
                    relationship.relationship_type,
                    0,
                )
                for relationship in selected_relationships.values()
            ),
        )
        entry_point_score = min(
            IMPACT_SCORE_CAPS["entry_point_significance"],
            startup_impact.significance_points,
        )
        public_api_score = min(
            IMPACT_SCORE_CAPS["public_api_exposure"],
            len(public_api_evidence) * 2,
        )

        shared_components = [
            component
            for component in analysis.architecture_analysis.components
            if selected.file_path
            and selected.file_path in component.files
            and component.source_file_count > 1
        ]
        shared_component_score = min(
            IMPACT_SCORE_CAPS["shared_component_significance"],
            sum(component.source_file_count - 1 for component in shared_components),
        )
        test_score = min(
            IMPACT_SCORE_CAPS["test_impact"],
            len(set(affected_tests)) * 2,
        )
        architecture_violation_score = min(
            IMPACT_SCORE_CAPS["architecture_impact"],
            architecture_finding_count * 2,
        )
        architecture_component_score = min(
            IMPACT_SCORE_CAPS["architecture_impact"],
            affected_component_count,
        )
        architecture_score = min(
            IMPACT_SCORE_CAPS["architecture_impact"],
            architecture_violation_score + architecture_component_score,
        )
        unresolved_ids = {
            relationship.id
            for relationship in (
                simulation_graph.newly_unresolved_references
                if simulation_graph
                else []
            )
        }
        unresolved_score = min(
            IMPACT_SCORE_CAPS["unresolved_references"],
            len(unresolved_ids) * 2,
        )
        signature_findings_considered = [
            finding
            for finding in signature_findings
            if finding.status in {"incompatible", "uncertain"}
        ]
        signature_score = min(
            IMPACT_SCORE_CAPS["signature_incompatibility"],
            sum(
                3 if finding.status == "incompatible" else 1
                for finding in signature_findings_considered
            ),
        )
        cycle_score = (
            IMPACT_SCORE_CAPS["circular_dependencies"]
            if dependency_simulation and dependency_simulation.introduced_cycle
            else 0
        )
        factor_scores = {
            "direct_entities": direct_score,
            "transitive_entities": transitive_score,
            "relationship_risk": relationship_score,
            "entry_point_significance": entry_point_score,
            "public_api_exposure": public_api_score,
            "shared_component_significance": shared_component_score,
            "test_impact": test_score,
            "architecture_impact": architecture_score,
            "unresolved_references": unresolved_score,
            "signature_incompatibility": signature_score,
            "circular_dependencies": cycle_score,
        }
        score = min(100, sum(factor_scores.values()))
        level = (
            "low"
            if score < 25
            else "medium"
            if score < 50
            else "high"
            if score < 75
            else "critical"
        )
        coverage = self._coverage(analysis)
        coverage_values = (
            coverage.ast_coverage_percent,
            coverage.graph_coverage_percent,
        )
        if any(value is None for value in coverage_values):
            confidence = "low"
        else:
            coverage_ratio = min(value for value in coverage_values if value is not None) / 100
            confidence = (
                "high"
                if coverage_ratio >= 0.8
                else "medium"
                if coverage_ratio >= 0.4
                else "low"
            )
        if (
            selected.entity_type in {"file", "module"}
            and startup_impact.status != "verified"
        ):
            confidence = (
                "medium"
                if confidence == "high"
                else "low"
                if confidence == "medium"
                else confidence
            )
        breakdown = ImpactRiskBreakdown(
            direct_entities=direct_score,
            transitive_entities=transitive_score,
            relationship_risk=relationship_score,
            entry_point_significance=entry_point_score,
            public_api_exposure=public_api_score,
            shared_component_significance=shared_component_score,
            architecture_impact=architecture_score,
            architecture_violations=0,
            test_impact=test_score,
            completeness=0,
            unresolved_references=unresolved_score,
            signature_incompatibility=signature_score,
            simulated_architecture=0,
            circular_dependencies=cycle_score,
        )
        formula = (
            "Sum of evidence-backed factors, capped at 100: unique direct dependents "
            "(3 each, max 18); unique transitive dependents (2 each, max 12); "
            "incoming dependency-edge importance only (calls/inherits 3, imports/depends_on/"
            "references 2, uses 1, max 10); startup significance (verified configured "
            "application target 12, verified CLI 4, benchmark command 2, max 12); public "
            "API evidence (2 each, max 10); shared-component files beyond the first "
            "(1 each, max 8); affected tests (2 each, max 8); affected components "
            "and architecture findings (max 6); unresolved external references "
            "(2 each, max 8); incompatible/uncertain signature findings (3/1 each, "
            "max 5); introduced cycle (max 3)."
        )
        contribution_evidence: dict[str, list[str]] = {
            "direct_entities": sorted(
                {
                    item
                    for finding in direct
                    for item in finding.evidence
                }
            ),
            "transitive_entities": sorted(
                {
                    item
                    for finding in transitive
                    for item in finding.evidence
                }
            ),
            "relationship_risk": sorted(
                {
                    item
                    for relationship in selected_relationships.values()
                    for item in relationship.evidence
                }
            ),
            "entry_point_significance": startup_impact.evidence,
            "public_api_exposure": public_api_evidence,
            "shared_component_significance": [
                f"{component.name}: {', '.join(sorted(component.files))}"
                for component in shared_components
            ],
            "test_impact": sorted(set(affected_tests)),
            "architecture_impact": (
                [
                    f"{component.name}: {', '.join(sorted(matched_files))}"
                    for component in analysis.architecture_analysis.components
                    if (
                        matched_files := sorted(
                            set(component.files)
                            & {
                                path
                                for path in (
                                    [selected.file_path]
                                    + [finding.source_file for finding in direct + transitive]
                                )
                                if path
                            }
                        )
                    )
                ]
                + (
                    [
                        f"{architecture_finding_count} recovered architecture finding(s) intersect the simulated dependency change."
                    ]
                    if architecture_finding_count
                    else []
                )
            ),
            "unresolved_references": sorted(
                {
                    item
                    for relationship in (
                        simulation_graph.newly_unresolved_references
                        if simulation_graph
                        else []
                    )
                    for item in relationship.evidence
                }
            ),
            "signature_incompatibility": [
                f"{finding.caller_name}: {finding.description} ({finding.status})"
                for finding in signature_findings_considered
            ],
            "circular_dependencies": (
                [
                    "Proposed dependency change introduces a component cycle."
                ]
                if cycle_score
                else []
            ),
        }
        contribution_rationales = {
            "direct_entities": "Unique incoming dependents; outgoing dependencies are excluded.",
            "transitive_entities": "Unique upstream dependents reached through incoming dependency edges.",
            "relationship_risk": "Importance of unique incoming relationships to the selected entity.",
            "entry_point_significance": "Verified startup or command-line evidence; filename alone contributes no points.",
            "public_api_exposure": "Extracted public-interface evidence; inferred exposure is identified as such.",
            "shared_component_significance": "Additional source files in a shared architecture component.",
            "test_impact": "Mapped test files in the affected dependency neighborhood.",
            "architecture_impact": "Mapped affected components and relevant architecture findings.",
            "unresolved_references": "External dependency references left unresolved by the simulated change.",
            "signature_incompatibility": "Call sites with incompatible or uncertain proposed signatures.",
            "circular_dependencies": "A simulated dependency edge that introduces a component cycle.",
        }
        contributions = [
            ImpactScoreContribution(
                factor=name,
                points=points,
                cap=IMPACT_SCORE_CAPS[name],
                rationale=contribution_rationales[name],
                evidence=contribution_evidence[name],
            )
            for name, points in factor_scores.items()
        ]
        explanation = (
            "Evidence points: "
            + "; ".join(
                f"{name.replace('_', ' ')} {points}/{IMPACT_SCORE_CAPS[name]}"
                for name, points in factor_scores.items()
            )
            + f". Recovered {len(unique_direct)} unique direct and "
            f"{len(unique_transitive)} unique transitive dependents. "
            f"Startup role: {startup_impact.role} ({startup_impact.status})."
        )
        limitations = [
            "This is a relative impact indicator, not a probability of production failure or a measure of overall software quality.",
            "Confidence describes analysis coverage and is separate from the risk score.",
            "Potentially affected tests are inferred from graph paths and are not executed by this simulation.",
            "External consumers and runtime deployment behavior were not assessed.",
        ]
        limitations.extend(coverage.limitations)
        limitations.extend(startup_impact.limitations)
        return ImpactRisk(
            score=score,
            level=level,
            confidence=confidence,
            formula=formula,
            breakdown=breakdown,
            contributions=contributions,
            explanation=explanation,
            limitations=list(dict.fromkeys(limitations)),
        )

    @staticmethod
    def _call_name(node: ast.expr) -> str:
        if isinstance(node, ast.Name):
            return node.id
        if isinstance(node, ast.Attribute):
            parent = ImpactAnalysisEngine._call_name(node.value)
            return f"{parent}.{node.attr}" if parent else node.attr
        return ""

    @classmethod
    def _route_handlers(cls, content: str) -> list[tuple[str, str, str | None, int]]:
        try:
            tree = ast.parse(content)
        except SyntaxError:
            return []
        methods = {
            "get",
            "post",
            "put",
            "patch",
            "delete",
            "options",
            "head",
            "route",
            "api_route",
            "websocket",
        }
        handlers: list[tuple[str, str, str | None, int]] = []
        for node in ast.walk(tree):
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            for decorator in node.decorator_list:
                call = decorator if isinstance(decorator, ast.Call) else None
                function = call.func if call else decorator
                if not isinstance(function, ast.Attribute) or function.attr.lower() not in methods:
                    continue
                route_path = None
                if call and call.args:
                    try:
                        candidate = ast.literal_eval(call.args[0])
                    except (ValueError, TypeError):
                        candidate = None
                    if isinstance(candidate, str):
                        route_path = candidate
                handlers.append(
                    (node.name, function.attr.upper(), route_path, node.lineno)
                )
                break
        return sorted(set(handlers))

    @staticmethod
    def _module_name_for_path(path: str) -> str:
        parts = list(PurePosixPath(path).with_suffix("").parts)
        if parts and parts[-1] == "__init__":
            parts.pop()
        return ".".join(parts)

    def _entry_point_evidence(
        self,
        analysis: RepositoryAnalysis,
        selected: ImpactEntity,
    ) -> ImpactStartupImpact:
        if not selected.file_path:
            return ImpactStartupImpact(
                limitations=["The selected entity has no source file for startup assessment."]
            )
        source_file = next(
            (
                source
                for source in analysis.source_files
                if source.path == selected.file_path
            ),
            None,
        )
        if source_file is None:
            return ImpactStartupImpact(
                limitations=["Source content for this entity was unavailable for startup assessment."]
            )
        if source_file.language.lower() not in {"python", "py"}:
            return ImpactStartupImpact(
                status="ambiguous",
                limitations=[
                    f"Startup evidence for {source_file.language} was not resolved by the Python startup analyzer."
                ],
            )

        content = source_file.content
        try:
            tree = ast.parse(content, filename=source_file.path)
        except SyntaxError:
            return ImpactStartupImpact(
                status="ambiguous",
                limitations=["The selected Python source could not be parsed to verify startup behavior."],
            )

        parsed_sources: dict[str, ast.Module] = {source_file.path: tree}
        app_objects_by_path: dict[str, set[str]] = defaultdict(set)
        route_files: dict[str, list[tuple[str, str, str | None, int]]] = {}
        for candidate in analysis.source_files:
            if candidate.language.lower() not in {"python", "py"}:
                continue
            candidate_tree = parsed_sources.get(candidate.path)
            if candidate_tree is None:
                try:
                    candidate_tree = ast.parse(candidate.content, filename=candidate.path)
                except SyntaxError:
                    continue
                parsed_sources[candidate.path] = candidate_tree
            for node in ast.walk(candidate_tree):
                if isinstance(node, ast.Assign):
                    targets = node.targets
                    value = node.value
                elif isinstance(node, ast.AnnAssign):
                    targets = [node.target]
                    value = node.value
                else:
                    continue
                if not isinstance(value, ast.Call):
                    continue
                call_name = self._call_name(value.func).rsplit(".", 1)[-1]
                if call_name not in {"FastAPI", "Flask", "get_asgi_application"}:
                    continue
                app_objects_by_path[candidate.path].update(
                    target.id for target in targets if isinstance(target, ast.Name)
                )
            routes = self._route_handlers(candidate.content)
            if routes:
                route_files[candidate.path] = routes

        app_objects = app_objects_by_path.get(source_file.path, set())
        routes = self._route_handlers(content)
        selected_is_file = selected.entity_type in {"file", "module"}
        configured_commands: list[str] = []
        module_name = self._module_name_for_path(selected.file_path)
        module_parts = module_name.split(".") if module_name else []

        def matches_selected_application(configured_module: str, configured_app: str) -> bool:
            configured_parts = configured_module.split(".")
            module_matches = (
                module_parts == configured_parts
                or module_parts[-len(configured_parts):] == configured_parts
                or configured_parts[-len(module_parts):] == module_parts
            )
            return module_matches and configured_app in app_objects

        for candidate in [*analysis.source_files, *analysis.runtime_config_files]:
            for line_number, line in enumerate(candidate.content.splitlines(), start=1):
                if line.lstrip().startswith("#"):
                    continue
                if re.search(r"\b(?:uvicorn|gunicorn)\b", line, re.IGNORECASE):
                    match = re.search(
                        r"\b(?:uvicorn|gunicorn)\b.*?"
                        r"([A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*):([A-Za-z_]\w*)",
                        line,
                        re.IGNORECASE,
                    )
                    if not match:
                        continue
                    configured_module, configured_app = match.groups()
                    if matches_selected_application(configured_module, configured_app):
                        configured_commands.append(
                            f"{candidate.path}:{line_number} configures "
                            f"{configured_module}:{configured_app}"
                        )

        for candidate in analysis.source_files:
            if candidate.language.lower() not in {"python", "py"}:
                continue
            candidate_tree = parsed_sources.get(candidate.path)
            if candidate_tree is None:
                try:
                    candidate_tree = ast.parse(candidate.content, filename=candidate.path)
                except SyntaxError:
                    continue
                parsed_sources[candidate.path] = candidate_tree
            for node in ast.walk(candidate_tree):
                if not isinstance(node, ast.Call) or self._call_name(node.func) not in {
                    "uvicorn.run",
                    "gunicorn.run",
                }:
                    continue
                target = node.args[0] if node.args else next(
                    (
                        keyword.value
                        for keyword in node.keywords
                        if keyword.arg in {"app", "application"}
                    ),
                    None,
                )
                if not isinstance(target, ast.Constant) or not isinstance(target.value, str):
                    continue
                match = re.fullmatch(
                    r"([A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*):([A-Za-z_]\w*)",
                    target.value.strip(),
                )
                if not match:
                    continue
                configured_module, configured_app = match.groups()
                if matches_selected_application(configured_module, configured_app):
                    configured_commands.append(
                        f"{candidate.path}:{node.lineno} configures "
                        f"{configured_module}:{configured_app}"
                    )

        local_server_calls: list[str] = []
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            call_name = self._call_name(node.func)
            if call_name in {"uvicorn.run", "gunicorn.run"}:
                local_server_calls.append(f"{call_name}() at line {node.lineno}")
            elif (
                isinstance(node.func, ast.Attribute)
                and node.func.attr == "run"
                and isinstance(node.func.value, ast.Name)
                and node.func.value.id in app_objects
            ):
                local_server_calls.append(
                    f"{node.func.value.id}.run() at line {node.lineno}"
                )

        if selected_is_file and (configured_commands or local_server_calls):
            evidence = configured_commands + local_server_calls
            return ImpactStartupImpact(
                role="web_application",
                status="verified",
                confidence="high",
                significance_points=12,
                evidence=evidence,
                limitations=[
                    "A verified startup command identifies the configured target; runtime deployment state was not executed."
                ],
            )

        if selected_is_file and app_objects:
            candidates = sorted(
                path
                for path, names in app_objects_by_path.items()
                if names and route_files.get(path)
            )
            if routes:
                evidence = [
                    f"Source defines web application object(s) {', '.join(sorted(app_objects))} "
                    f"and registers {len(routes)} route handler(s)."
                ]
            else:
                evidence = [
                    f"Source defines web application object(s) {', '.join(sorted(app_objects))}."
                ]
            if len(candidates) > 1:
                evidence.append(
                    "Multiple source files define web applications: "
                    + ", ".join(candidates)
                    + "; no analyzed startup command selects one."
                )
            else:
                evidence.append(
                    "No analyzed startup command confirms this module as the deployed application target."
                )
            return ImpactStartupImpact(
                role="web_application",
                status="ambiguous",
                confidence="medium" if len(candidates) == 1 else "low",
                significance_points=4 if routes and len(candidates) == 1 else 2 if routes else 0,
                evidence=evidence,
                limitations=[
                    "Application construction and route registration do not prove which module is deployed."
                ],
            )

        main_guards = [
            node
            for node in ast.walk(tree)
            if isinstance(node, ast.If)
            and isinstance(node.test, ast.Compare)
            and isinstance(node.test.left, ast.Name)
            and node.test.left.id == "__name__"
            and any(
                isinstance(comparator, ast.Constant)
                and comparator.value == "__main__"
                for comparator in node.test.comparators
            )
        ]
        guard_calls = [
            self._call_name(node.func)
            for guard in main_guards
            for statement in guard.body
            for node in ast.walk(statement)
            if isinstance(node, ast.Call)
        ]
        lower_source = f"{selected.file_path}\n{content}".lower()
        if main_guards and any(
            name.endswith(("unittest.main", "pytest.main"))
            for name in guard_calls
        ) and (
            selected_is_file
            or selected.name.rsplit(".", 1)[-1] in guard_calls
        ):
            return ImpactStartupImpact(
                role="test_runner",
                status="verified",
                confidence="high",
                significance_points=1,
                evidence=["A Python __main__ guard invokes a test runner."],
            )
        if main_guards and (
            re.search(r"\bbenchmark\b|\brun_benchmark\b|\btimeit\b", lower_source)
            or any("benchmark" in name.lower() for name in guard_calls)
        ) and (
            selected_is_file
            or selected.name.rsplit(".", 1)[-1] in guard_calls
        ):
            return ImpactStartupImpact(
                role="benchmark",
                status="verified",
                confidence="high",
                significance_points=2,
                evidence=[
                    "A Python __main__ guard invokes benchmark-related code; this is a benchmark command, not verified application startup."
                ],
            )
        if main_guards and guard_calls and (
            selected_is_file
            or selected.name.rsplit(".", 1)[-1] in guard_calls
        ):
            return ImpactStartupImpact(
                role="cli",
                status="verified",
                confidence="medium",
                significance_points=4,
                evidence=[
                    "A Python __main__ guard invokes standalone code; no configured web-application startup target was found."
                ],
                limitations=[
                    "A main guard establishes standalone execution, not application deployment role."
                ],
            )

        if (
            selected_is_file
            and selected.file_path == analysis.architecture_analysis.entry_point
        ):
            return ImpactStartupImpact(
                role="unknown",
                status="ambiguous",
                confidence="low",
                evidence=[
                    "Architecture metadata points to this path by filename convention, but no source or startup configuration verifies its role."
                ],
                limitations=["The configured application startup target could not be determined from analyzed evidence."],
            )
        return ImpactStartupImpact(
            limitations=[
                "No configured startup command or source-level application invocation was recovered for this file."
            ]
        )

    def _public_api_evidence(
        self,
        analysis: RepositoryAnalysis,
        selected: ImpactEntity,
        relationships: list[ImpactRelationship],
    ) -> list[str]:
        if not selected.file_path:
            return []
        source_file = next(
            (
                source
                for source in analysis.source_files
                if source.path == selected.file_path
            ),
            None,
        )
        ast_item = next(
            (
                item
                for item in analysis.ast_analysis
                if item.path == selected.file_path
            ),
            None,
        )
        if source_file is None:
            return []
        public_names = (
            {
                item.name
                for item in ast_item.function_details + ast_item.class_details
                if not item.name.startswith("_")
            }
            if ast_item
            else set()
        )
        explicit_exports: set[str] = set()
        exports = re.search(
            r"(?ms)^\s*__all__\s*=\s*\[([^\]]*)\]",
            source_file.content,
        )
        if exports:
            explicit_exports = set(
                re.findall(r"""['"]([A-Za-z_]\w*)['"]""", exports.group(1))
            )

        route_handlers = self._route_handlers(source_file.content)
        if selected.entity_type in {"function", "method"}:
            route_handlers = [
                route for route in route_handlers if route[0] == selected.name.rsplit(".", 1)[-1]
            ]
        if route_handlers:
            return [
                f"HTTP route {method} {route_path or '(path unavailable)'} is handled by {name} at source line {line}."
                for name, method, route_path, line in route_handlers
            ]

        if selected.entity_type in {"function", "method", "class"}:
            if selected.name.startswith("_"):
                return []
            has_external_reference = any(
                relationship.target_entity == selected.id
                and relationship.source_file != selected.file_path
                for relationship in relationships
            )
            if selected.name in explicit_exports or has_external_reference:
                reason = (
                    "is explicitly listed in __all__"
                    if selected.name in explicit_exports
                    else "has an extracted incoming reference from another source file"
                )
                return [f"Public symbol {selected.name} {reason}."]
            return []

        if explicit_exports:
            exported = sorted(explicit_exports & public_names)
            return [
                f"Public symbol {name} is explicitly listed in __all__."
                for name in exported[:5]
            ]

        external_import = any(
            relationship.target_file == selected.file_path
            and relationship.source_file != selected.file_path
            and relationship.relationship_type in {"imports", "depends_on"}
            for relationship in relationships
        )
        if external_import and public_names:
            return [
                f"Module is imported by another source file and declares public symbol {name}; exposure is inferred by naming convention."
                for name in sorted(public_names)[:5]
            ]
        return []

    def _coverage(self, analysis: RepositoryAnalysis) -> ImpactCoverage:
        entities = self._build_entities(analysis)
        relationships = self._relationships(analysis)
        impact_entity_ids = self._impact_entity_ids(
            analysis,
            entities,
            relationships,
        )
        unsupported = sorted(
            {
                source.language
                for source in analysis.source_files
                if source.language.lower() not in {"python", "py"}
            }
        )
        source_paths = {
            source.path
            for source in analysis.source_files
        }
        denominator = (
            analysis.coverage.eligible_source_files
            or analysis.source_files_count
            or len(source_paths)
        )
        ast_paths = {item.path for item in analysis.ast_analysis}
        ast_coverage = (
            analysis.coverage.ast_coverage_percent
            if analysis.coverage
            and analysis.coverage.ast_coverage_percent is not None
            else (len(ast_paths) / denominator * 100 if denominator else None)
        )
        graph_paths = {
            path
            for relationship in relationships
            for path in (relationship.source_file, relationship.target_file)
            if path
        }
        dependency_graph_paths = {
            node.id for node in analysis.dependency_graph.nodes
        }
        graph_paths.update(dependency_graph_paths)
        graph_coverage = (
            analysis.coverage.graph_coverage_percent
            if analysis.coverage
            and analysis.coverage.graph_coverage_percent is not None
            else (len(graph_paths & source_paths) / denominator * 100 if denominator else None)
        )
        limitations: list[str] = []
        if not ast_paths:
            limitations.append("No AST entities were available.")
        if not analysis.entity_graph.edges:
            limitations.append("No knowledge-graph relationships were available.")
        if not analysis.dependency_graph.edges:
            limitations.append("No resolved file dependency edges were available.")
        if not analysis.runtime_config_files:
            limitations.append(
                "No runtime configuration files were recovered; configured startup evidence may be incomplete."
            )
        if unsupported:
            limitations.append("Meaningful call and inheritance analysis is limited to Python.")
        if graph_coverage is not None and graph_coverage < 100:
            limitations.append(
                "The dependency graph covers only part of the analyzed source set; the impact estimate may be incomplete."
            )
        return ImpactCoverage(
            analyzed_source_files=len(source_paths),
            ast_analyzed_files=(
                analysis.ast_files_count or len(ast_paths)
            ),
            ast_coverage_percent=ast_coverage,
            graph_coverage_percent=graph_coverage,
            runtime_config_files=len(analysis.runtime_config_files),
            impact_entity_count=len(impact_entity_ids),
            impact_relationship_count=len(relationships),
            dependency_edges=len(analysis.dependency_graph.edges),
            entity_nodes=len(analysis.entity_graph.nodes),
            entity_relationships=len(analysis.entity_graph.edges),
            unsupported_languages=unsupported,
            limitations=limitations,
        )

    def _recommendations(
        self,
        change_type: str,
        selected: ImpactEntity,
        affected_tests: list[str],
    ) -> list[str]:
        recommendations = [
            f"Inspect {selected.name} and incoming dependents before applying the {change_type} change.",
        ]
        if affected_tests:
            recommendations.append(
                "Review potentially related test areas: " + ", ".join(affected_tests) + "."
            )
        else:
            recommendations.append(
                "No reliably mapped test entity was found; add or review test coverage manually."
            )
        if change_type == "rename":
            recommendations.append("Update imports and call references associated with the old qualified name.")
        if change_type == "signature_change":
            recommendations.append("Compare caller arguments and parameter lists before changing the signature.")
        if change_type == "delete":
            recommendations.append("Remove or replace every direct caller before deleting the selected entity.")
        return recommendations

    @staticmethod
    def _stable_id(value: str) -> str:
        return hashlib.sha256(value.encode("utf-8")).hexdigest()[:32]
