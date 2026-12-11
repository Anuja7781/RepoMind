import ast
import json
import re
import unicodedata
from datetime import datetime, timezone
from html import escape
from io import BytesIO

import logging
import time
from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy.orm import Session
from sqlalchemy.exc import SQLAlchemyError
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import (
    PageBreak,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

from app.schemas import AnalyzeRequest, RepositoryAnalysis
from app.services.ai.reasoning_agent import ReasoningAgent
from app.services.ai.schemas import AIAnalysisOutput, AIReasonRequest, AIUnavailableError
from app.services.analysis_access import require_analysis_access
from app.services.analysis_transfer_store import AnalysisTransferStoreFullError
from app.services.config import ConfigurationError
from app.db import SessionLocal
from app.services.persistence import persist_successful_analysis
from app.services.security_analyzer import normalize_security_presentation
from app.models import User
from app.services.auth import get_authenticated_user, require_csrf
from app.services.github_service import (
    GitHubAPIError,
    GitHubService,
    RepositoryLimitError,
    RepositoryNotFoundError,
)
router = APIRouter(dependencies=[Depends(require_analysis_access)])
logger = logging.getLogger(__name__)


NOT_AVAILABLE = "Not available from current repository analysis."


def _pdf_text(value, fallback=NOT_AVAILABLE) -> str:
    if value is None or value == "":
        text = fallback
    elif isinstance(value, (str, int, float, bool)):
        text = str(value)
    else:
        text = fallback

    replacements = {
        "\u00a0": " ",
        "\u2010": "-",
        "\u2011": "-",
        "\u2012": "-",
        "\u2013": "-",
        "\u2014": "-",
        "\u2018": "'",
        "\u2019": "'",
        "\u201c": '"',
        "\u201d": '"',
        "\u2022": "-",
        "\u2026": "...",
    }
    for source, replacement in replacements.items():
        text = text.replace(source, replacement)
    return unicodedata.normalize("NFKD", text).encode("ascii", "replace").decode("ascii")


def _paragraph(value, style, fallback=NOT_AVAILABLE):
    text = escape(_pdf_text(value, fallback)).replace("\n", "<br/>")
    return Paragraph(text, style)


def _ai_text(value) -> str | None:
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip()
    try:
        json.loads(text)
    except (json.JSONDecodeError, TypeError):
        return text
    return None


def _string_items(value) -> list[str]:
    if not isinstance(value, list):
        return []
    return [item.strip() for item in value if isinstance(item, str) and item.strip()]


def _unique(values: list[str]) -> list[str]:
    return list(dict.fromkeys(value for value in values if value))


def _percentage(value) -> str:
    if not isinstance(value, (int, float)):
        return NOT_AVAILABLE
    return f"{value:.1f}%"


def _python_source_facts(source):
    try:
        module = ast.parse(source.content)
    except (SyntaxError, ValueError):
        return False, None, False

    has_main_guard = any(
        isinstance(statement, ast.If)
        and isinstance(statement.test, ast.Compare)
        and isinstance(statement.test.left, ast.Name)
        and statement.test.left.id == "__name__"
        and len(statement.test.ops) == 1
        and isinstance(statement.test.ops[0], ast.Eq)
        and len(statement.test.comparators) == 1
        and isinstance(statement.test.comparators[0], ast.Constant)
        and statement.test.comparators[0].value == "__main__"
        for statement in module.body
    )

    framework_names = {}
    framework_modules = {}
    for node in ast.walk(module):
        if isinstance(node, ast.ImportFrom) and node.module in {"fastapi", "flask"}:
            for imported in node.names:
                if imported.name in {"FastAPI", "Flask"}:
                    framework_names[imported.asname or imported.name] = imported.name
        elif isinstance(node, ast.Import):
            for imported in node.names:
                module_name = imported.name.split(".", 1)[0]
                if module_name in {"fastapi", "flask"}:
                    framework_modules[imported.asname or module_name] = module_name

    framework = None
    for statement in module.body:
        if isinstance(statement, ast.Assign):
            targets = statement.targets
            value = statement.value
        elif isinstance(statement, ast.AnnAssign):
            targets = [statement.target]
            value = statement.value
        else:
            continue
        assigns_app = any(
            isinstance(target, ast.Name) and target.id == "app"
            for target in targets
        )
        if not assigns_app or not isinstance(value, ast.Call):
            continue
        function = value.func
        if isinstance(function, ast.Name):
            framework = framework_names.get(function.id)
        elif isinstance(function, ast.Attribute):
            module_name = framework_modules.get(
                function.value.id if isinstance(function.value, ast.Name) else ""
            )
            if (module_name, function.attr) in {
                ("fastapi", "FastAPI"),
                ("flask", "Flask"),
            }:
                framework = function.attr
        if framework:
            break

    identifiers = {
        node.id.casefold()
        for node in ast.walk(module)
        if isinstance(node, ast.Name)
    }
    identifiers.update(
        node.name.casefold()
        for node in ast.walk(module)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
    )
    is_test_file = any(
        part.casefold().startswith("test_") or part.casefold() == "tests"
        for part in source.path.split("/")
    )
    has_benchmark_code = any("benchmark" in identifier for identifier in identifiers)
    return has_main_guard, framework, has_benchmark_code and not is_test_file


def _entry_point_evidence(analysis: RepositoryAnalysis) -> list[str]:
    evidence = []
    unclassified_guards = 0
    for source in analysis.source_files:
        has_main_guard, framework, is_benchmark = _python_source_facts(source)
        if framework:
            evidence.append(
                f"{source.path} defines a {framework} web application object from an imported framework."
            )
        if has_main_guard and is_benchmark:
            evidence.append(
                f"{source.path} supports direct execution as a benchmark script: source contains a __main__ guard and benchmark code."
            )
        elif has_main_guard and not framework:
            unclassified_guards += 1

    if unclassified_guards:
        guard_noun = "file has" if unclassified_guards == 1 else "files have"
        evidence.append(
            f"{unclassified_guards} additional source {guard_noun} a __main__ guard; "
            "a guard alone does not establish an application or CLI role."
        )

    declared_path = analysis.architecture_analysis.entry_point
    if declared_path and not any(
        statement.startswith(f"{declared_path} ") for statement in evidence
    ):
        evidence.append(
            f"Architecture metadata identifies {declared_path}, but the retrieved source does not verify its runtime role."
        )
    if not evidence:
        evidence.append("No application entry point could be verified from retrieved source.")
    return _unique(evidence)


def _impact_role(analysis: RepositoryAnalysis, file_path: str | None) -> str:
    source = next(
        (item for item in analysis.source_files if item.path == file_path),
        None,
    )
    if source is None:
        return "Its runtime responsibility could not be verified from retrieved source."
    has_main_guard, framework, is_benchmark = _python_source_facts(source)
    if framework and has_main_guard:
        return (
            f"The retrieved source defines a {framework} web application object and has a __main__ guard; "
            "the guard alone does not establish a CLI role."
        )
    if framework:
        return f"The retrieved source defines a {framework} web application object."
    if has_main_guard and is_benchmark:
        return (
            "The retrieved source contains a __main__ guard and benchmark code, "
            "so it supports direct execution as a benchmark script."
        )
    if has_main_guard:
        return (
            "The retrieved source contains a __main__ guard and supports direct script execution, "
            "but its application or CLI role is not established."
        )
    return (
        "The retrieved source was available, but it does not establish a more specific runtime role."
    )


def _bug_risk_recommendation(finding) -> str:
    factors = " ".join(finding.factors).casefold()
    if "security" in factors:
        return "Review the related security evidence and add a focused regression test."
    if "documentation" in factors:
        return "Document the reported public behavior and add a focused test."
    if "coupling" in factors:
        return "Review the reported dependencies and add tests for the affected behavior."
    if "complexity" in factors or "source size" in factors:
        return "Review the complex code path and add tests for its boundary cases."
    return "Review the reported factors and add a focused regression test."


def build_pdf_report(
    analysis: RepositoryAnalysis,
    ai_result: dict | None = None,
    architecture_drift: dict | None = None,
    change_impact: dict | None = None,
) -> bytes:
    ai = ai_result if isinstance(ai_result, dict) else {}
    buffer = BytesIO()
    document = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        rightMargin=16 * mm,
        leftMargin=16 * mm,
        topMargin=19 * mm,
        bottomMargin=16 * mm,
        title="RepoMind AI Analysis Report",
        author="RepoMind AI",
        subject=f"Repository analysis for {analysis.owner}/{analysis.name}",
    )
    styles = getSampleStyleSheet()
    title = ParagraphStyle(
        "ReportTitle",
        parent=styles["Title"],
        fontName="Helvetica-Bold",
        fontSize=28,
        leading=32,
        textColor=colors.HexColor("#312e81"),
        spaceAfter=10,
    )
    subtitle = ParagraphStyle(
        "ReportSubtitle",
        parent=styles["Normal"],
        fontSize=12,
        leading=16,
        textColor=colors.HexColor("#475569"),
        spaceAfter=24,
    )
    heading = ParagraphStyle(
        "ReportHeading",
        parent=styles["Heading1"],
        fontName="Helvetica-Bold",
        fontSize=15,
        leading=19,
        textColor=colors.HexColor("#1e1b4b"),
        spaceBefore=4,
        spaceAfter=9,
        keepWithNext=True,
    )
    subheading = ParagraphStyle(
        "ReportSubheading",
        parent=styles["Heading2"],
        fontName="Helvetica-Bold",
        fontSize=10,
        leading=13,
        textColor=colors.HexColor("#3730a3"),
        spaceBefore=8,
        spaceAfter=4,
        keepWithNext=True,
    )
    body = ParagraphStyle(
        "ReportBody",
        parent=styles["BodyText"],
        fontSize=9,
        leading=12,
        textColor=colors.HexColor("#1f2937"),
        spaceAfter=6,
        splitLongWords=True,
    )
    small = ParagraphStyle(
        "ReportSmall",
        parent=body,
        fontSize=7.5,
        leading=9.5,
        spaceAfter=3,
    )
    table_header = ParagraphStyle(
        "ReportTableHeader",
        parent=small,
        fontName="Helvetica-Bold",
        textColor=colors.HexColor("#1e1b4b"),
    )
    story = []
    coverage = analysis.coverage
    repository_id = f"{analysis.owner}/{analysis.name}"
    branch = coverage.branch or "Not available"
    commit_id = coverage.commit_id or "Not available"

    def section(name):
        story.append(Paragraph(escape(_pdf_text(name)), heading))

    def subsection(name):
        story.append(Paragraph(escape(_pdf_text(name)), subheading))

    def add_table(headers, rows, widths, compact=False):
        if not rows:
            story.append(_paragraph("No records are available for this section.", small))
            return
        prepared = [
            [_paragraph(cell, table_header) for cell in headers],
            *[[_paragraph(cell, small) for cell in row] for row in rows],
        ]
        item = Table(
            prepared,
            colWidths=widths,
            repeatRows=1,
            splitByRow=1,
            hAlign="LEFT",
        )
        item.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e0e7ff")),
            ("GRID", (0, 0), (-1, -1), 0.35, colors.HexColor("#cbd5e1")),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [
                colors.white,
                colors.HexColor("#f8fafc"),
            ]),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("LEFTPADDING", (0, 0), (-1, -1), 5),
            ("RIGHTPADDING", (0, 0), (-1, -1), 5),
            ("TOPPADDING", (0, 0), (-1, -1), 2 if compact else 4),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 2 if compact else 4),
        ]))
        story.append(item)
        story.append(Spacer(1, 5))

    def add_bullets(items):
        values = _unique(items)
        if not values:
            story.append(_paragraph("No evidence-backed items are available.", body))
            return
        for value in values:
            story.append(_paragraph(f"- {value}", body))

    def on_page(canvas, doc):
        canvas.saveState()
        canvas.setFillColor(colors.HexColor("#64748b"))
        canvas.setFont("Helvetica", 7.5)
        if doc.page > 1:
            canvas.drawString(
                16 * mm,
                A4[1] - 11 * mm,
                f"RepoMind AI | {repository_id} | Analysis Report",
            )
            canvas.setStrokeColor(colors.HexColor("#e2e8f0"))
            canvas.line(16 * mm, A4[1] - 13 * mm, A4[0] - 16 * mm, A4[1] - 13 * mm)
        canvas.drawString(16 * mm, 8 * mm, "RepoMind AI - Static analysis snapshot")
        canvas.drawRightString(A4[0] - 16 * mm, 8 * mm, f"Page {doc.page}")
        canvas.restoreState()

    # Cover and report identity
    story.extend([
        Spacer(1, 28 * mm),
        Paragraph("RepoMind AI", title),
        Paragraph("Repository Analysis Report", subtitle),
        _paragraph(repository_id, heading),
        _paragraph(analysis.description or "Repository description was not provided.", body),
        Spacer(1, 8 * mm),
    ])
    add_table(
        ["Report identity", "Snapshot value"],
        [
            ["Repository URL", analysis.normalized_repository_url or f"https://github.com/{repository_id}"],
            ["Branch", branch],
            ["Commit SHA", commit_id],
            ["Analysis ID", analysis.analysis_id or "Not available"],
            ["Analysis timestamp", coverage.analyzed_at or "Not available"],
            ["Report generated", datetime.now(timezone.utc).isoformat(timespec="seconds")],
            ["Coverage status", coverage.status],
            ["Coverage", f"{coverage.files_processed} processed / {coverage.files_discovered} discovered; {coverage.files_ast_parsed} AST-parsed"],
        ],
        [42 * mm, 136 * mm],
    )
    story.append(Spacer(1, 6 * mm))
    story.append(_paragraph(
        "Every attached result in this report is validated against this repository analysis ID, branch, and commit. "
        "A missing result is marked unavailable rather than replaced with an older run.",
        small,
    ))
    story.append(PageBreak())

    # 1. Executive summary
    section("1. Executive Summary")
    executive = (
        _ai_text(ai.get("executive_summary"))
        or _ai_text(ai.get("repository_summary"))
        or analysis.description
        or (
            f"Static analysis examined {coverage.files_processed} files from {repository_id}. "
            f"It found {analysis.security_analysis.total_findings} security findings and "
            f"{len(analysis.entity_graph.nodes)} graph entities."
        )
    )
    story.append(_paragraph(executive, body))
    story.append(_paragraph(
        "AI interpretation is included only when it was produced for this exact analysis snapshot."
        if ai.get("status") == "completed"
        else "This summary uses repository metadata and deterministic analysis because a matching AI interpretation is unavailable.",
        small,
    ))
    security = analysis.security_analysis
    bug = analysis.bug_risk_analysis
    summary_items = [
        f"Security scan: {security.files_scanned} files scanned; "
        f"{security.critical_count} critical, {security.high_count} high, "
        f"{security.medium_count} medium, and {security.low_count} low findings.",
        f"Bug-risk scan: {bug.files_analyzed} files analyzed; "
        f"{bug.critical_count} critical and {bug.high_risk_count} high-risk files.",
    ]
    if architecture_drift:
        drift_score = architecture_drift.get("drift_score", {})
        summary_items.append(
            f"Architecture Drift: score {drift_score.get('score', 'unavailable')}/100, "
            f"{len(architecture_drift.get('findings', []))} findings."
        )
    else:
        summary_items.append("Architecture Drift: no matching run is attached.")
    if change_impact:
        risk = change_impact.get("risk", {})
        summary_items.append(
            f"Change Impact: {change_impact.get('change_type', 'change')} of "
            f"{change_impact.get('selected_entity', {}).get('name', 'selected entity')} "
            f"scored {risk.get('score', 'unavailable')}/100; this is a prioritization score, not a probability."
        )
    else:
        summary_items.append("Change Impact: no matching simulation is attached.")
    add_bullets(summary_items)

    # 2. Repository overview
    subsection("2. Repository Overview")
    languages = ", ".join(
        f"{name} ({byte_count} bytes)"
        for name, byte_count in sorted(
            analysis.languages.items(),
            key=lambda item: (-item[1], item[0].casefold()),
        )
    ) or NOT_AVAILABLE
    imported_modules = _unique([
        binding.qualified_name.split(".", 1)[0]
        for item in analysis.ast_analysis
        for binding in item.import_bindings
    ])
    ai_technologies = _string_items(ai.get("technology_stack"))
    top_level_paths = _unique([
        item.path.split("/", 1)[0]
        for item in analysis.structure
        if item.type in {"dir", "tree"}
    ])
    add_table(
        ["Topic", "Evidence from analysis"],
        [
            ["Purpose", _ai_text(ai.get("purpose")) or analysis.description or NOT_AVAILABLE],
            ["Languages", languages],
            [
                "Technology evidence",
                ", ".join(ai_technologies[:12])
                if ai_technologies
                else f"Observed imported modules (incomplete inventory): {', '.join(imported_modules[:12]) or NOT_AVAILABLE}",
            ],
            ["Important folders", ", ".join(top_level_paths[:12]) or NOT_AVAILABLE],
            [
                "GitHub-reported repository size",
                f"{analysis.repository_size} KB; {len(analysis.structure)} retrieved items. "
                "This metadata is not the sum of source-file bytes.",
            ],
        ],
        [42 * mm, 136 * mm],
    )
    entry_points = _entry_point_evidence(analysis)
    subsection("Entry-point evidence")
    add_bullets(entry_points)
    subsection("Analysis coverage")
    add_table(
        ["Coverage measure", "Count / status"],
        [
            ["Discovered / eligible files", f"{coverage.files_discovered} / {coverage.eligible_source_files}"],
            ["Retrieved / processed files", f"{coverage.files_retrieved} / {coverage.files_processed}"],
            ["AST parsed / failed", f"{coverage.files_ast_parsed} / {coverage.files_ast_parse_failed}"],
            ["Security scanned / bug-risk analyzed", f"{coverage.files_security_scanned} / {coverage.files_bug_risk_analyzed}"],
            ["AST / graph coverage", f"{_percentage(coverage.ast_coverage_percent)} / {_percentage(coverage.graph_coverage_percent)}"],
        ],
        [78 * mm, 100 * mm],
    )
    add_bullets(coverage.limitations + coverage.warnings)

    # 3. Architecture
    story.append(PageBreak())
    section("3. Architecture")
    architecture = analysis.architecture_analysis
    story.append(_paragraph(
        f"Observed pattern: {architecture.architecture_pattern}. "
        f"Confidence: {architecture.confidence}. "
        "Components and relationships below are derived from extracted repository structure and dependency evidence.",
        body,
    ))
    components = [
        [
            component.name,
            component.component_type,
            component.representative_path or ", ".join(component.files[:3]) or NOT_AVAILABLE,
            "; ".join(component.evidence[:2]) or "No responsibility evidence was extracted.",
            component.source_file_count,
            component.confidence,
        ]
        for component in architecture.components
    ]
    add_table(
        ["Component", "Type", "Representative path", "Evidence / responsibility", "Files", "Confidence"],
        components,
        [27 * mm, 22 * mm, 40 * mm, 53 * mm, 15 * mm, 21 * mm],
    )
    subsection("Important component relationships")
    relationships = sorted(
        architecture.relationships,
        key=lambda item: (-item.evidence_count, item.source_component, item.target_component),
    )
    relationship_rows = [
        [
            f"{item.source_component} -> {item.target_component}",
            item.relationship_type or item.label,
            ", ".join(item.supporting_files[:4]) or NOT_AVAILABLE,
            item.confidence,
        ]
        for item in relationships[:30]
    ]
    add_table(
        ["Relationship", "Type", "Supporting paths", "Confidence"],
        relationship_rows,
        [50 * mm, 30 * mm, 78 * mm, 20 * mm],
    )
    if len(relationships) > 30:
        story.append(_paragraph(
            f"{len(relationships) - 30} lower-ranked relationships are omitted from this summary; the full graph remains available in the analysis.",
            small,
        ))
    subsection("Knowledge graph")
    edge_types = {}
    for edge in analysis.entity_graph.edges:
        edge_types[edge.relationship] = edge_types.get(edge.relationship, 0) + 1
    add_table(
        ["Graph measure", "Count"],
        [
            ["Entities", str(len(analysis.entity_graph.nodes))],
            ["Relationships", str(len(analysis.entity_graph.edges))],
            *[[f"{name} relationships", str(count)] for name, count in sorted(edge_types.items())],
        ],
        [90 * mm, 88 * mm],
    )

    # 4. Architecture Drift
    if architecture_drift:
        story.append(PageBreak())
    section("4. Architecture Drift")
    if not architecture_drift:
        story.append(_paragraph(
            "Architecture Drift is unavailable for this report because no matching run was supplied. "
            "No score or findings have been substituted from another analysis.",
            body,
        ))
    else:
        drift = architecture_drift
        score = drift.get("drift_score", {})
        findings = drift.get("findings", [])
        story.append(_paragraph(
            f"Drift score: {score.get('score', 'unavailable')}/100 ({score.get('status', 'unavailable')}). "
            f"Critical: {score.get('critical_count', 0)}; high: {score.get('high_count', 0)}; "
            f"total findings: {len(findings)}. The score describes detected deviations, not overall software quality.",
            body,
        ))
        story.append(_paragraph(
            f"Drift run ID: {drift.get('analysis_id', NOT_AVAILABLE)}. "
            f"Baseline: {drift.get('baseline_id') or 'No confirmed baseline attached'}.",
            small,
        ))
        story.append(_paragraph(
            "Findings are measured against the supplied confirmed baseline."
            if drift.get("baseline_id")
            else "No confirmed baseline was compared; findings are source-recovered or heuristic signals, not confirmed deviations from an approved architecture.",
            small,
        ))
        story.append(_paragraph(
            score.get("formula") or "Scoring formula unavailable.",
            small,
        ))
        story.append(_paragraph(score.get("explanation") or NOT_AVAILABLE, small))
        drift_rows = [
            [
                finding.get("severity", NOT_AVAILABLE),
                finding.get("category", NOT_AVAILABLE),
                f"{finding.get('source_component', NOT_AVAILABLE)} -> {finding.get('target_component') or NOT_AVAILABLE}",
                finding.get("relationship_type") or NOT_AVAILABLE,
                "; ".join(finding.get("evidence", [])[:3]) or "Evidence unavailable",
                finding.get("recommended_correction") or NOT_AVAILABLE,
            ]
            for finding in findings
        ]
        add_table(
            ["Severity", "Category", "Components", "Relationship", "Evidence", "Recommendation"],
            drift_rows,
            [18 * mm, 27 * mm, 38 * mm, 24 * mm, 38 * mm, 33 * mm],
        )
        if score.get("limitations"):
            subsection("Limitations")
            add_bullets(score["limitations"])
        if drift.get("coverage", {}).get("limitations"):
            add_bullets(drift["coverage"]["limitations"])

    # 5. Change Impact
    if change_impact:
        story.append(PageBreak())
    section("5. Change Impact")
    if not change_impact:
        story.append(_paragraph(
            "No Change Impact simulation is attached to this analysis. No previous impact result is shown.",
            body,
        ))
    else:
        selected = change_impact.get("selected_entity", {})
        risk = change_impact.get("risk", {})
        graph_delta = change_impact.get("simulation_graph") or {}
        direct = change_impact.get("direct_impact", [])
        transitive = change_impact.get("transitive_impact", [])
        relationships_removed = graph_delta.get("removed_relationships", [])
        relationships_changed = graph_delta.get("changed_relationships", [])
        unresolved = graph_delta.get("newly_unresolved_references", [])
        file_path = selected.get("file_path")
        story.append(_paragraph(
            f"Impact run ID: {change_impact.get('impact_id', NOT_AVAILABLE)}. "
            f"Run timestamp: {change_impact.get('created_at', NOT_AVAILABLE)}.",
            small,
        ))
        story.append(_paragraph(
            f"Target: {selected.get('name', NOT_AVAILABLE)} ({selected.get('entity_type', NOT_AVAILABLE)}); "
            f"path: {file_path or NOT_AVAILABLE}. Proposed change: {change_impact.get('change_type', NOT_AVAILABLE)}.",
            body,
        ))
        story.append(_paragraph(
            f"The simulation targets {file_path or selected.get('name', 'the selected entity')}. "
            f"{_impact_role(analysis, file_path)} It identified {len(direct)} direct and {len(transitive)} "
            f"transitive affected entities, {len(relationships_removed)} relationships removed, "
            f"{len(relationships_changed)} relationships modified, and {len(unresolved)} newly unresolved references. "
            "External consumers were not assessed.",
            body,
        ))
        story.append(_paragraph(
            f"Risk score: {risk.get('score', NOT_AVAILABLE)}/100 ({risk.get('level', NOT_AVAILABLE)}); "
            f"confidence: {risk.get('confidence', NOT_AVAILABLE)}. Risk is a prioritization signal, not a probability of failure.",
            body,
        ))
        story.append(_paragraph(
            risk.get("formula") or "Scoring formula unavailable for this run.",
            small,
        ))
        target_ast = next(
            (item for item in analysis.ast_analysis if item.path == file_path),
            None,
        )
        if target_ast:
            target_symbols = list(target_ast.functions)
            for class_detail in target_ast.class_details:
                target_symbols.append(class_detail.name)
                target_symbols.extend(
                    f"{class_detail.name}.{method.name}"
                    for method in class_detail.methods
                )
            story.append(_paragraph(
                "Source-defined functions and classes: "
                + (", ".join(_unique(target_symbols)) or "None extracted.")
                + " These names come from AST evidence; external/public consumers were not assessed.",
                small,
            ))
        subsection("Score breakdown")
        breakdown = risk.get("breakdown", {})
        breakdown_labels = {
            "direct_entities": "Direct affected entities",
            "transitive_entities": "Transitive affected entities",
            "relationship_risk": "Relationship importance",
            "entry_point_significance": "Entry-point significance",
            "public_api_exposure": "Public API exposure",
            "shared_component_significance": "Shared component significance",
            "architecture_violations": "Architecture violations",
            "architecture_impact": "Architecture impact",
            "test_impact": "Test impact",
            "completeness": "Coverage / completeness",
            "unresolved_references": "Unresolved references",
            "signature_incompatibility": "Signature incompatibility",
            "simulated_architecture": "Simulated architecture",
            "circular_dependencies": "Circular dependencies",
        }
        if isinstance(breakdown, dict) and breakdown:
            add_table(
                ["Factor", "Contribution"],
                [
                    [breakdown_labels.get(key, key.replace("_", " ").capitalize()), str(value)]
                    for key, value in breakdown.items()
                ],
                [135 * mm, 43 * mm],
            )
        else:
            story.append(_paragraph("No score breakdown was supplied for this run.", small))
        subsection("Affected entities and components")
        impact_rows = [
            [
                "Direct",
                item.get("entity_name", NOT_AVAILABLE),
                item.get("entity_type", NOT_AVAILABLE),
                item.get("source_file") or item.get("target_file") or NOT_AVAILABLE,
                item.get("explanation") or item.get("description") or NOT_AVAILABLE,
            ]
            for item in direct
        ] + [
            [
                "Transitive",
                item.get("entity_name", NOT_AVAILABLE),
                item.get("entity_type", NOT_AVAILABLE),
                item.get("source_file") or item.get("target_file") or NOT_AVAILABLE,
                item.get("explanation") or item.get("description") or NOT_AVAILABLE,
            ]
            for item in transitive
        ]
        add_table(
            ["Scope", "Entity", "Type", "Path", "Evidence-based explanation"],
            impact_rows,
            [18 * mm, 34 * mm, 23 * mm, 40 * mm, 63 * mm],
        )
        if change_impact.get("potentially_affected_tests"):
            subsection("Potentially affected tests")
            add_bullets(change_impact["potentially_affected_tests"])
        if change_impact.get("affected_components"):
            subsection("Affected architecture components")
            add_bullets(change_impact["affected_components"])
        relationship_rows = [
            [
                relationship.get("relationship_type", NOT_AVAILABLE),
                f"{relationship.get('source_entity', NOT_AVAILABLE)} -> {relationship.get('target_entity', NOT_AVAILABLE)}",
                relationship.get("source_file") or NOT_AVAILABLE,
                "; ".join(relationship.get("evidence", [])[:2]) or "Evidence unavailable",
            ]
            for relationship in relationships_removed + relationships_changed + unresolved
        ]
        if relationship_rows:
            subsection("Relationships removed, modified, or unresolved")
            add_table(
                ["Type", "Relationship", "Source path", "Evidence"],
                relationship_rows,
                [28 * mm, 63 * mm, 37 * mm, 50 * mm],
            )
        graph_counts = [
            ["Entities before / after", f"{graph_delta.get('original_entity_count', NOT_AVAILABLE)} / {graph_delta.get('simulated_entity_count', NOT_AVAILABLE)}"],
            ["Relationships before / after", f"{graph_delta.get('original_relationship_count', NOT_AVAILABLE)} / {graph_delta.get('simulated_relationship_count', NOT_AVAILABLE)}"],
        ]
        add_table(["Simulation graph", "Before / after"], graph_counts, [90 * mm, 88 * mm])
        if risk.get("limitations") or change_impact.get("coverage", {}).get("limitations"):
            subsection("Coverage and limitations")
            add_bullets(
                risk.get("limitations", [])
                + change_impact.get("coverage", {}).get("limitations", [])
            )
        story.append(_paragraph(
            "This is a non-mutating simulation. It does not change repository files or assess external consumers.",
            small,
        ))

    # 6. Security
    story.append(PageBreak())
    section("6. Security")
    security = analysis.security_analysis
    normalized_security = normalize_security_presentation(
        security.model_dump(mode="json"),
        coverage.model_dump(mode="json"),
    )
    security_summary = (
        f"{security.files_scanned} files were scanned; {len(normalized_security['findings'])} unique findings were reported. "
        f"Severity counts: critical {normalized_security['critical_count']}, high {normalized_security['high_count']}, "
        f"medium {normalized_security['medium_count']}, low {normalized_security['low_count']}."
    )
    unique_count = normalized_security["unique_finding_count"]
    posture = (
        f"{normalized_security['security_risk_score']:.1f}/10"
        if normalized_security["security_risk_score"] is not None
        else "Unavailable"
    )
    coverage = (
        f"{normalized_security['assessment_coverage'] * 100:.0f}%"
        if normalized_security["assessment_coverage"] is not None
        else "Unavailable"
    )
    security_summary += (
        f" RepoMind Security Posture: {posture} (higher is better, internal heuristic, not CVSS); "
        f"{unique_count} unique findings; assessment coverage {coverage}. "
        f"{normalized_security['security_risk_formula']}"
    )
    if security.files_skipped or security.skipped_reasons:
        security_summary += f" Skipped files: {security.files_skipped}."
        if security.skipped_reasons:
            security_summary += " Reasons: " + ", ".join(
                f"{key}: {value}" for key, value in security.skipped_reasons.items()
            ) + "."
    story.append(_paragraph(
        security_summary,
        body,
    ))
    if not security.findings:
        story.append(_paragraph(
            "This static scan reported no findings. A zero-finding result does not prove that the repository is secure.",
            body,
        ))
    security_rows = [
        [
            finding.get("severity"),
            finding.get("title"),
            f"{finding.get('file')}:{finding.get('line')}" if finding.get("line") is not None else finding.get("file"),
            finding.get("rule_id") or finding.get("rule"),
            " / ".join(value for value in [finding.get("cwe"), finding.get("owasp")] if value) or NOT_AVAILABLE,
            finding.get("confidence"),
            f"{finding.get('evidence') or 'Evidence unavailable'} Remediation: {finding.get('recommendation')}",
        ]
        for finding in normalized_security["findings"]
    ]
    add_table(
        ["Severity", "Finding", "File:line", "Rule", "CWE / OWASP", "Confidence", "Evidence and remediation"],
        security_rows,
        [14 * mm, 28 * mm, 30 * mm, 17 * mm, 20 * mm, 16 * mm, 53 * mm],
        compact=True,
    )

    # 7. Bug risk
    story.append(PageBreak())
    section("7. Bug Risk")
    ranked_bug_findings = sorted(
        bug.findings,
        key=lambda item: (-item.score, item.path.casefold()),
    )
    story.append(_paragraph(
        f"{bug.files_analyzed} files analyzed. "
        f"Distribution: {bug.critical_count} critical, {bug.high_risk_count} high, "
        f"{bug.medium_risk_count} medium, {bug.low_risk_count} low.",
        body,
    ))
    story.append(_paragraph(
        "The primary summary ranks the five highest-scoring files. Scores are static-analysis indicators, not proof of defects.",
        small,
    ))
    top_bug_rows = [
        [
            finding.path,
            f"{finding.score}/100 ({finding.level})",
            "; ".join(finding.factors) or "No contributing factors recorded",
            finding.explanation or NOT_AVAILABLE,
            _bug_risk_recommendation(finding),
        ]
        for finding in ranked_bug_findings[:5]
    ]
    add_table(
        ["File", "Risk", "Evidence-backed factors", "Why it matters", "Recommended action"],
        top_bug_rows,
        [36 * mm, 22 * mm, 40 * mm, 40 * mm, 40 * mm],
    )
    if not ranked_bug_findings:
        story.append(_paragraph("No per-file bug-risk results are available.", body))

    # 8. Repository metrics
    story.append(PageBreak())
    section("8. Repository Metrics")
    metrics = analysis.metrics
    if metrics:
        add_table(
            ["Metric", "Value"],
            [
                ["Repository items / directories", f"{metrics.total_repository_items} / {metrics.directory_count}"],
                ["Source / AST-analyzed files", f"{metrics.source_files} / {metrics.ast_analyzed_files}"],
                ["Functions / classes / methods", f"{metrics.total_functions} / {metrics.total_classes} / {metrics.total_methods}"],
                ["Imports / dependency edges", f"{metrics.total_imports} / {metrics.dependency_edges}"],
                ["Graph entities / relationships", f"{metrics.entity_nodes} / {metrics.entity_relationships}"],
                ["Architecture components / relationships", f"{metrics.architecture_components} / {metrics.architecture_relationships}"],
                ["AST coverage", _percentage(metrics.ast_coverage_percent)],
                ["Average entity degree", str(metrics.average_entity_degree or NOT_AVAILABLE)],
            ],
            [90 * mm, 88 * mm],
        )
        if metrics.language_file_counts:
            subsection("Source files by language")
            add_table(
                ["Language", "Files"],
                [[name, str(count)] for name, count in sorted(metrics.language_file_counts.items())],
                [130 * mm, 48 * mm],
            )
    else:
        story.append(_paragraph("Repository metrics are unavailable for this analysis.", body))

    # 9. Documentation
    subsection("9. Documentation")
    docs = analysis.documentation_analysis
    if docs:
        story.append(_paragraph(
            f"The analysis found {docs.documentation_files} documentation files. "
            f"README: {'available' if docs.readme.exists else 'not found'}. "
            f"AST coverage: {_percentage(docs.ast_coverage_percent)}. "
            f"Functions with documentation: {docs.functions.documented} of {docs.functions.total} "
            f"({_percentage(docs.functions.coverage)}). "
            f"Classes: {docs.classes.documented} of {docs.classes.total} "
            f"({_percentage(docs.classes.coverage)}). "
            f"Methods: {docs.methods.documented} of {docs.methods.total} "
            f"({_percentage(docs.methods.coverage)}).",
            body,
        ))
        story.append(_paragraph(
            f"Source comments: {docs.source_comment_lines} lines; TODO markers: {docs.todo_count}; "
            f"FIXME markers: {docs.fixme_count}. Coverage measures presence, not the clarity or correctness of documentation.",
            small,
        ))
    else:
        story.append(_paragraph("Documentation analysis is unavailable.", body))

    # 10. Recommendations
    subsection("10. Recommendations")
    recommendations = []
    for finding in security.findings:
        if finding.severity.casefold() in {"critical", "high"}:
            recommendations.append(
                f"Immediate - {finding.title} ({finding.file}"
                + (f":{finding.line}" if finding.line is not None else "")
                + f"): {finding.recommendation}"
            )
    if architecture_drift:
        for finding in architecture_drift.get("findings", []):
            if finding.get("severity", "").casefold() in {"critical", "high"}:
                recommendations.append(
                    f"High priority - {finding.get('category', 'Architecture Drift')}: "
                    f"{finding.get('recommended_correction', NOT_AVAILABLE)}"
                )
    if change_impact and change_impact.get("recommendations"):
        recommendations.extend(
            f"High priority - Change Impact: {item}"
            for item in change_impact["recommendations"]
            if isinstance(item, str) and item.strip()
        )
    for finding in ranked_bug_findings[:5]:
        if finding.level.casefold() in {"critical", "high"}:
            recommendations.append(
                f"Improvement - {finding.path} (score {finding.score}): "
                f"{_bug_risk_recommendation(finding)}"
            )
    if docs and docs.functions.total and (docs.functions.coverage or 0) < 50:
        recommendations.append(
            f"Improvement - function documentation coverage is {_percentage(docs.functions.coverage)}; "
            "document the public functions included in the coverage analysis."
        )
    add_bullets(recommendations)

    # 11. Methodology and limitations
    story.append(PageBreak())
    section("11. Methodology and Limitations")
    add_bullets([
        "Repository metrics, graph relationships, architecture, security, bug risk, and documentation results are derived from the analyzed snapshot and extracted source.",
        "Static analysis cannot establish runtime behavior, prove exploitability, or identify every external consumer.",
        "Risk scores prioritize evidence and are not probabilities of failure or measures of overall software quality.",
        f"Analysis coverage status is {coverage.status}; AST coverage is {_percentage(coverage.ast_coverage_percent)} and graph coverage is {_percentage(coverage.graph_coverage_percent)}.",
        *coverage.limitations,
        *coverage.warnings,
        *(_string_items(ai.get("limitations")) if ai.get("status") == "completed" else ["AI interpretation was unavailable or not attached to this analysis snapshot."]),
    ])

    if len(ranked_bug_findings) > 5:
        story.append(PageBreak())
        section("Appendix A. Remaining Bug-Risk Files")
        story.append(_paragraph(
            f"{len(ranked_bug_findings) - 5} additional ranked files follow the five highest-risk files in the main summary.",
            body,
        ))
        add_table(
            ["File", "Risk", "Contributing factors"],
            [
                [
                    finding.path,
                    f"{finding.score}/100 ({finding.level})",
                    "; ".join(finding.factors) or "No contributing factors recorded",
                ]
                for finding in ranked_bug_findings[5:]
            ],
            [65 * mm, 34 * mm, 79 * mm],
        )

    document.build(story, onFirstPage=on_page, onLaterPages=on_page)
    return buffer.getvalue()


def _validate_report_analysis_identity(analysis: RepositoryAnalysis) -> None:
    expected_repository = f"{analysis.owner}/{analysis.name}"
    expected_url = f"https://github.com/{expected_repository}"
    coverage = analysis.coverage
    if (
        not analysis.analysis_id
        or not analysis.normalized_repository_url
        or analysis.normalized_repository_url.casefold() != expected_url.casefold()
        or not coverage.repository
        or coverage.repository.casefold() != expected_repository.casefold()
        or not coverage.branch
    ):
        raise ValueError("Repository analysis identity is missing or inconsistent.")


def _validate_report_result_identity(
    field: str,
    result: dict | None,
    analysis: RepositoryAnalysis,
) -> None:
    if result is None:
        return
    if not isinstance(result, dict):
        raise ValueError(f"{field} must be an object from the active analysis.")
    expected_repository = f"{analysis.owner}/{analysis.name}".casefold()
    source_analysis_id = result.get("source_analysis_id")
    source_commit_id = result.get("source_commit_id")
    repository = result.get("repository")
    if (
        source_analysis_id != analysis.analysis_id
        or "source_commit_id" not in result
        or source_commit_id != analysis.coverage.commit_id
        or not isinstance(repository, str)
    ):
        raise ValueError(f"{field} does not match the active analysis ID and commit.")
    result_repository, separator, result_branch = repository.partition("@")
    if (
        result_repository.casefold() != expected_repository
        or (
            separator
            and result_branch.casefold() != (analysis.coverage.branch or "").casefold()
        )
    ):
        raise ValueError(f"{field} does not match the active repository and branch.")
    if field == "change_impact" and (
        not isinstance(result.get("impact_id"), str)
        or not result["impact_id"].strip()
        or not isinstance(result.get("created_at"), str)
        or not result["created_at"].strip()
    ):
        raise ValueError("change_impact is missing its run ID or timestamp.")
    if field == "architecture_drift" and (
        not isinstance(result.get("analysis_id"), str)
        or not result["analysis_id"].strip()
    ):
        raise ValueError("architecture_drift is missing its run ID.")


def _validate_report_ai_identity(
    result: dict | None,
    analysis: RepositoryAnalysis,
) -> None:
    if not isinstance(result, dict) or result.get("status") != "completed":
        return
    expected_repository = f"{analysis.owner}/{analysis.name}".casefold()
    if (
        result.get("source_analysis_id") != analysis.analysis_id
        or "source_commit_id" not in result
        or result.get("source_commit_id") != analysis.coverage.commit_id
        or str(result.get("repository", "")).casefold() != expected_repository
        or str(result.get("branch", "")).casefold()
        != (analysis.coverage.branch or "").casefold()
    ):
        raise ValueError("ai_result does not match the active analysis snapshot.")


@router.post("/analyze", response_model=RepositoryAnalysis)
async def analyze_repository(
    request: AnalyzeRequest,
    response: Response,
    http_request: Request,
    user: User = Depends(get_authenticated_user),
) -> RepositoryAnalysis:
    require_csrf(http_request)
    response.headers["Cache-Control"] = "no-store"
    response.headers["Pragma"] = "no-cache"
    started = time.monotonic()
    try:
        analysis = await GitHubService().analyze_repository(request.repository_url)
    except RepositoryNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="GitHub repository not found",
        ) from error
    except RepositoryLimitError as error:
        raise HTTPException(
            status_code=413,
            detail=str(error),
        ) from error
    except GitHubAPIError as error:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Unable to retrieve repository information from GitHub",
        ) from error
    except ConfigurationError as error:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="GitHub token is not configured",
        ) from error
    if analysis.analysis_id:
        try:
            http_request.app.state.analysis_transfer_store.store_snapshot(
                analysis,
                str(user.id) if SessionLocal is not None and user else None,
            )
        except AnalysisTransferStoreFullError as error:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="The repository analysis could not be retained for Architecture Drift. Run the analysis again shortly.",
            ) from error
    if SessionLocal is not None:
        try:
            with SessionLocal() as db:
                persist_successful_analysis(
                    db,
                    user.id,
                    analysis,
                    trigger_type="manual",
                    duration_seconds=time.monotonic() - started,
                )
        except (ValueError, SQLAlchemyError) as error:
            logger.warning("PostgreSQL persistence was unavailable for analysis %s: %s", analysis.analysis_id, error)
    return analysis


@router.post("/ai/reason", response_model=AIAnalysisOutput)
async def reason_about_repository(request: AIReasonRequest) -> AIAnalysisOutput:
    try:
        repository = RepositoryAnalysis.model_validate(request.analysis)
    except ValueError as error:
        return AIAnalysisOutput(
            provider="none", model="none", status="error",
            repository_summary="", purpose="", project_type="",
            architecture_summary="", architecture_pattern="",
            security_summary="", bug_risk_summary="",
            code_quality_summary="", documentation_summary="",
            executive_summary="", error_code="AI_INVALID_RESPONSE",
            error_message="The supplied repository analysis does not match the backend contract.",
        )
    try:
        return await ReasoningAgent().analyze(repository, request.agent_summary)
    except AIUnavailableError as error:
        return AIAnalysisOutput(
            provider="none", model="none", status="unavailable",
            repository_summary="", purpose="", project_type="",
            architecture_summary="", architecture_pattern="",
            security_summary="", bug_risk_summary="",
            code_quality_summary="", documentation_summary="",
            executive_summary="AI reasoning is unavailable. Configure an AI provider key in backend/.env.",
            error_code="AI_UNAVAILABLE",
            error_message=f"Provider attempts: {', '.join(error.attempts)}",
        )


@router.post("/report/pdf")
async def generate_report(request: dict) -> Response:
    try:
        analysis = RepositoryAnalysis.model_validate(request.get("analysis", {}))
        _validate_report_analysis_identity(analysis)
        _validate_report_ai_identity(request.get("ai_result"), analysis)
        _validate_report_result_identity(
            "architecture_drift",
            request.get("architecture_drift"),
            analysis,
        )
        _validate_report_result_identity(
            "change_impact",
            request.get("change_impact"),
            analysis,
        )
        pdf = build_pdf_report(
            analysis,
            request.get("ai_result"),
            request.get("architecture_drift"),
            request.get("change_impact"),
        )
    except (TypeError, ValueError, KeyError) as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    filename = f"RepoMind_{analysis.owner}_{analysis.name}_Analysis_Report.pdf"
    return Response(content=pdf, media_type="application/pdf", headers={"Content-Disposition": f'attachment; filename="{filename}"'})