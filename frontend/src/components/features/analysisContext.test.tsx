// @vitest-environment jsdom

import { act, type ReactNode } from "react"
import { createRoot, type Root } from "react-dom/client"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import type { RepositoryAnalysis } from "@/services/analysisApi"
import ImpactAnalysis from "./ImpactAnalysis"
import ArchitectureDrift from "./ArchitectureDrift"
import type { ImpactResult } from "@/services/impactApi"
import { saveAnalysisAccessKey } from "@/services/analysisAccess"
import { notifyAnalysisContextChanged, saveAnalysisContext } from "@/services/analysisSession"

const mocks = vi.hoisted(() => ({
  listImpactEntities: vi.fn(),
  analyzeImpact: vi.fn(),
  simulateImpact: vi.fn(),
  ImpactApiError: class extends Error {
    status: number
    retryAfterMs: number | null

    constructor(message: string, status: number, retryAfterMs: number | null) {
      super(message)
      this.status = status
      this.retryAfterMs = retryAfterMs
    }
  },
  analyzeArchitectureDrift: vi.fn(),
  suggestArchitecture: vi.fn(),
  createArchitectureBaseline: vi.fn(),
}))

vi.mock("@/services/impactApi", () => mocks)
vi.mock("@/services/architectureDriftApi", () => mocks)

function makeAnalysis(owner: string, name: string, id: string, commitId: string): RepositoryAnalysis {
  const branch = "main"
  const entityId = `function:src/${name}.py:run:1`
  const architecture = {
    components: [{
      id: "core",
      name: "Core",
      component_type: "Core",
      files: [`src/${name}.py`],
      source_file_count: 1,
      representative_path: `src/${name}.py`,
      confidence: "medium",
      evidence: ["Path/file convention supports the Core category."],
    }],
    relationships: [],
    architecture_pattern: "Repository structure",
    confidence: "medium",
    entry_point: null,
    primary_language: "python",
    description: "Recovered from repository source.",
    evidence: ["Core source path"],
    architecture_basis: "Source-recovered architecture",
    documentation_available: false,
  }
  return {
    analysis_id: id,
    normalized_repository_url: `https://github.com/${owner}/${name}`,
    name,
    owner,
    description: null,
    default_branch: branch,
    stars: 0,
    forks: 0,
    repository_size: 1,
    languages: { Python: 1 },
    structure: [],
    source_files: [],
    ast_analysis: [],
    dependency_analysis: [],
    dependency_graph: { nodes: [], edges: [] },
    entity_graph: {
      nodes: [{ id: entityId, label: "run", node_type: "function" }],
      edges: [],
    },
    architecture_analysis: architecture,
    security_analysis: {
      status: "completed",
      summary: "No findings.",
      findings: [],
      total_findings: 0,
      critical_count: 0,
      high_count: 0,
      medium_count: 0,
      low_count: 0,
      files_scanned: 1,
      rules_applied: [],
      rules_triggered: [],
      files_skipped: 0,
      skipped_reasons: {},
    },
    metrics: null,
    documentation_analysis: null,
    bug_risk_analysis: {
      status: "completed",
      total_files_analyzed: 1,
      files_analyzed: 1,
      signals_used: [],
      high_risk_count: 0,
      medium_risk_count: 0,
      low_risk_count: 0,
      critical_count: 0,
      findings: [],
    },
    tree_item_count: 1,
    source_files_count: 1,
    ast_files_count: 1,
    source_files_skipped: 0,
    source_skip_reasons: {},
    analysis_warnings: [],
    coverage: {
      status: "complete",
      repository: `${owner}/${name}`,
      branch,
      commit_id: commitId,
      analyzed_at: new Date().toISOString(),
      files_discovered: 1,
      eligible_source_files: 1,
      files_retrieved: 1,
      files_analyzed: 1,
      files_failed: 0,
      files_skipped: 0,
      ast_coverage_percent: 100,
      graph_coverage_percent: 100,
      languages_supported: ["python"],
      languages_detected: ["python"],
      methods_used: ["AST"],
      rules_version: "test",
      limitations: [],
      warnings: [],
    },
  } as RepositoryAnalysis
}

function impactResult(analysis: RepositoryAnalysis): ImpactResult {
  const entity = impactEntities(analysis).entities[0]
  return {
    impact_id: "impact-run-current",
    impact_engine_version: "impact-3",
    created_at: new Date().toISOString(),
    source_analysis_id: analysis.analysis_id ?? null,
    source_commit_id: analysis.coverage?.commit_id ?? null,
    repository: `${analysis.owner}/${analysis.name}@${analysis.default_branch}`,
    selected_entity: entity,
    change_type: "modify",
    change_description: "test",
    human_explanation: "Test impact explanation.",
    direct_impact: [],
    transitive_impact: [],
    affected_symbols: [],
    owned_entities: [],
    outgoing_dependencies: [],
    potentially_affected_tests: [],
    paths: [],
    affected_components: [],
    architecture_consequences: [],
    recommendations: [],
    risk: {
      score: 0,
      level: "low",
      confidence: "high",
      formula: "test",
      breakdown: {
        direct_entities: 0,
        transitive_entities: 0,
        relationship_risk: 0,
        entry_point_significance: 0,
        public_api_exposure: 0,
        shared_component_significance: 0,
        architecture_impact: 0,
        test_impact: 0,
        unresolved_references: 0,
        signature_incompatibility: 0,
        circular_dependencies: 0,
      },
      contributions: [],
      explanation: "No evidence factors.",
      limitations: [],
      overall_score: 0,
      system_breakage: {
        score: 0,
        level: "low",
        formula: "test",
        breakdown: { unique_direct_dependents: 0 },
        contributions: [],
        explanation: "No breakage evidence.",
      },
      functionality_loss: {
        score: 0,
        level: "low",
        formula: "test",
        breakdown: { owned_functions_classes_methods: 0 },
        contributions: [],
        explanation: "No functionality-loss evidence.",
      },
    },
    coverage: {
      analyzed_source_files: 1,
      ast_analyzed_files: 1,
      ast_coverage_percent: 100,
      graph_coverage_percent: 100,
      runtime_config_files: 0,
      impact_entity_count: 1,
      impact_relationship_count: 0,
      dependency_edges: 0,
      entity_nodes: 1,
      entity_relationships: 0,
      unsupported_languages: [],
      limitations: [],
    },
    relationships: [],
    impact_graph: { nodes: [], edges: [] },
    ai_summary: null,
    signature_compatibility: [],
    dependency_simulation: null,
    introduced_cycle_paths: [],
    simulation_graph: null,
  }
}

function impactEntities(analysis: RepositoryAnalysis) {
  const node = analysis.entity_graph.nodes[0]
  return {
    source_analysis_id: analysis.analysis_id,
    source_commit_id: analysis.coverage?.commit_id,
    repository: `${analysis.owner}/${analysis.name}@${analysis.default_branch}`,
    total: 1,
    entities: [{
      id: node.id,
      name: node.label,
      entity_type: node.node_type,
      file_path: `src/${analysis.name}.py`,
      line_start: 1,
      line_end: 1,
      parent_entity: null,
      repository: `${analysis.owner}/${analysis.name}@${analysis.default_branch}`,
      relationship_count: 0,
      confidence: "high",
    }],
  }
}

function driftResult(analysis: RepositoryAnalysis) {
  return {
    analysis_id: `drift-${analysis.analysis_id}`,
    source_analysis_id: analysis.analysis_id,
    source_commit_id: analysis.coverage?.commit_id,
    repository: `${analysis.owner}/${analysis.name}@${analysis.default_branch}`,
    drift_score: {
      score: 0,
      status: "clear",
      formula: "test",
      severity_counts: { critical: 0, high: 0, medium: 0, low: 0, informational: 0 },
      explanation: "No supported drift findings.",
      weights: {},
      breakdown: {},
      critical_count: 0,
      high_count: 0,
      limitations: [],
    },
    violation_count: 0,
    findings: [],
    actual_architecture: analysis.architecture_analysis,
    expected_architecture: { name: "Recovered architecture", components: [], relationships: [], rules: [] },
    coverage: {
      ast_coverage_percent: 100,
      analyzed_source_files: 1,
      ast_analyzed_files: 1,
      dependency_edges: 0,
      architecture_components: 1,
      architecture_relationships: 0,
      limitations: [],
    },
    recommendations: [],
    baseline_id: null,
  }
}

let root: Root | null = null
let container: HTMLDivElement | null = null

async function mount(element: ReactNode): Promise<void> {
  container = document.createElement("div")
  document.body.append(container)
  root = createRoot(container)
  await act(async () => {
    root?.render(element)
    await new Promise(resolve => setTimeout(resolve, 0))
  })
}

async function flush(): Promise<void> {
  await act(async () => {
    await new Promise(resolve => setTimeout(resolve, 0))
  })
}

beforeEach(() => {
  sessionStorage.clear()
  saveAnalysisAccessKey("test-access-key")
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true)
  vi.clearAllMocks()
})

afterEach(() => {
  if (root) act(() => root?.unmount())
  root = null
  container?.remove()
  container = null
  vi.unstubAllGlobals()
})

describe("repository feature analysis context", () => {
  it("loads Change Impact entities from the active analysis without requiring another repository analysis", async () => {
    const analysis = makeAnalysis("example", "small-repo", "analysis-small", "commit-small")
    saveAnalysisContext(analysis)
    mocks.listImpactEntities.mockResolvedValue(impactEntities(analysis))

    await mount(<ImpactAnalysis />)
    await flush()

    expect(container?.textContent).toContain("example/small-repo")
    expect(container?.textContent).toContain("Commit commit-small")
    expect(container?.textContent).not.toContain("Run a repository analysis first")
    expect(mocks.listImpactEntities).toHaveBeenCalledWith(analysis)
  })

  it("discards a saved impact result from an older engine version", async () => {
    const analysis = makeAnalysis("example", "small-repo", "analysis-small", "commit-small")
    saveAnalysisContext(analysis)
    mocks.listImpactEntities.mockResolvedValue(impactEntities(analysis))
    sessionStorage.setItem(
      `repomind.impact.${analysis.analysis_id}`,
      JSON.stringify({ ...impactResult(analysis), impact_engine_version: "impact-1" }),
    )

    await mount(<ImpactAnalysis />)
    await flush()

    expect(container?.textContent).toContain("saved result from an older impact engine was discarded")
    expect(container?.textContent).not.toContain("Overall Change Impact")
    expect(container?.textContent).not.toContain("impact-run-current")
    expect(sessionStorage.getItem(`repomind.impact.${analysis.analysis_id}`)).toBeNull()
  })

  it("renders the backend impact subgraph with direction and source evidence", async () => {
    const analysis = makeAnalysis("example", "small-repo", "analysis-small", "commit-small")
    const result = impactResult(analysis)
    const selected = result.selected_entity
    const caller = {
      ...selected,
      id: "function:src/caller.py:run:7",
      name: "caller",
      file_path: "src/caller.py",
      line_start: 7,
      line_end: 7,
    }
    const callerFinding = {
      id: "finding-caller",
      entity_id: caller.id,
      entity_name: caller.name,
      entity_type: "function",
      classification: "direct",
      impact_type: "calls",
      severity: "medium",
      confidence: "high",
      description: "Caller invokes the selected function.",
      explanation: "The extracted call edge identifies this caller.",
      evidence: ["Extracted source line 12"],
      source_file: caller.file_path,
      target_file: selected.file_path,
      path: [caller.id, selected.id],
      relationship_types: ["calls"],
      recommended_action: "Review this caller before changing the target.",
    }
    result.direct_impact = [callerFinding]
    result.affected_symbols = [callerFinding]
    result.coverage.impact_entity_count = 2
    result.coverage.impact_relationship_count = 2
    result.impact_graph = {
      nodes: [
        { entity: selected, classifications: ["selected"], states: ["existing"] },
        { entity: caller, classifications: ["direct"], states: ["existing"] },
      ],
      edges: [{
        relationship: {
          id: "caller-calls-selected",
          source_entity: caller.id,
          target_entity: selected.id,
          relationship_type: "calls",
          direction: "outgoing",
          evidence_status: "available",
          evidence: ["Extracted source line 12"],
          source_file: caller.file_path,
          target_file: selected.file_path,
          source_line: 12,
          target_line: null,
          source_lines: [12],
        },
        classifications: ["direct"],
        states: ["existing"],
      }, {
        relationship: {
          id: "caller-references-selected",
          source_entity: caller.id,
          target_entity: selected.id,
          relationship_type: "references",
          direction: "outgoing",
          evidence_status: "available",
          evidence: ["Extracted source line 13"],
          source_file: caller.file_path,
          target_file: selected.file_path,
          source_line: 13,
          target_line: null,
          source_lines: [13],
        },
        classifications: ["direct"],
        states: ["existing"],
      }],
    }
    saveAnalysisContext(analysis)
    mocks.listImpactEntities.mockResolvedValue(impactEntities(analysis))
    mocks.simulateImpact.mockResolvedValue(result)

    await mount(<ImpactAnalysis />)
    await flush()
    const simulate = [...(container?.querySelectorAll("button") ?? [])]
      .find(button => button.textContent?.includes("Simulate"))
    await act(async () => {
      simulate?.dispatchEvent(new MouseEvent("click", { bubbles: true }))
      await new Promise(resolve => setTimeout(resolve, 0))
    })
    const callerNode = container?.querySelector('[aria-label="Select direct entity caller"]')
    await act(async () => {
      callerNode?.dispatchEvent(new MouseEvent("click", { bubbles: true }))
    })

    expect(container?.textContent).toContain("Full impact graph: 2 entities / 2 relationships")
    expect(container?.textContent).toContain("The source function or method calls the target symbol.")
    expect(container?.textContent).toContain("Affected symbols")
    const symbolMetric = [...(container?.querySelectorAll("div") ?? [])]
      .find(element => element.textContent?.trim() === "Affected symbols")
    expect(symbolMetric?.previousElementSibling?.textContent).toBe("1")
    expect(container?.textContent).toContain("Incoming arrows are dependents.")

    const relationshipFilter = container?.querySelector<HTMLSelectElement>(
      'select[aria-label="Filter graph by relationship"]',
    )
    expect(relationshipFilter).toBeTruthy()
    await act(async () => {
      if (relationshipFilter) {
        Object.getOwnPropertyDescriptor(
          HTMLSelectElement.prototype,
          "value",
        )?.set?.call(relationshipFilter, "calls")
        relationshipFilter.dispatchEvent(new Event("change", { bubbles: true }))
      }
    })
    expect(container?.textContent).toContain("Displayed: 2 entities / 1 relationships")
    await act(async () => {
      callerNode?.dispatchEvent(new MouseEvent("click", { bubbles: true }))
    })
    expect(container?.textContent).toContain("Connected evidence edges: 1")
    const relationshipCard = container?.querySelector<HTMLElement>(
      '[data-testid="relationship-evidence-card"]',
    )
    expect(relationshipCard?.textContent).toContain("caller · src/caller.py")
    const technicalDetails = relationshipCard?.querySelector<HTMLDetailsElement>(
      '[data-testid="relationship-technical-details"]',
    )
    expect(technicalDetails?.open).toBe(false)
    await act(async () => {
      technicalDetails?.querySelector("summary")?.dispatchEvent(
        new MouseEvent("click", { bubbles: true }),
      )
    })
    expect(technicalDetails?.open).toBe(true)
    expect(technicalDetails?.textContent).toContain("src/caller.py:12")
    expect(technicalDetails?.textContent).toContain("function:src/caller.py:run:7")
  })

  it("renders readable responsive score cards with unchanged points and contained evidence", async () => {
    const analysis = makeAnalysis("example", "small-repo", "analysis-small", "commit-small")
    const result = impactResult(analysis)
    const systemFactors = [
      ["unique_direct_dependents", "Direct Dependents", 8, 25],
      ["unique_transitive_dependents", "Transitive Dependents", 5, 15],
      ["verified_startup_importance", "Application Startup Importance", 6, 15],
      ["public_api_interface_exposure", "Public API Exposure", 5, 10],
      ["unresolved_references", "Unresolved References", 0, 10],
      ["mapped_test_impact", "Test Impact", 2, 10],
      ["dependency_graph_centrality", "Dependency Graph Centrality", 4, 10],
      ["architecture_criticality", "Architecture Criticality", 1, 5],
    ] as const
    const functionalityFactors = [
      ["owned_functions_classes_methods", "Owned Functions & Classes", 4, 20],
      ["verified_commands_routes_entry_points", "Commands, Routes & Entry Points", 15, 25],
      ["repository_capabilities_workflows", "Repository Capabilities", 10, 20],
      ["owning_architecture_component", "Architecture Component Importance", 8, 15],
      ["exported_public_symbols", "Exported Public Symbols", 5, 10],
      ["data_config_integration_responsibilities", "Data & Integration Responsibilities", 6, 10],
    ] as const
    const contributions = (factors: readonly (readonly [string, string, number, number])[]) =>
      factors.map(([factor, , points, cap]) => ({
        factor,
        points,
        cap,
        rationale: "Evidence-backed relationship and source analysis.",
        evidence: factor === "unique_direct_dependents"
          ? ["src/caller.py:12: caller invokes the selected function."]
          : [],
      }))
    const breakageContributions = contributions(systemFactors)
    const functionalityContributions = contributions(functionalityFactors)
    result.risk.score = 37
    result.risk.overall_score = 37
    result.risk.system_breakage = {
      score: 40,
      level: "medium",
      formula: "test",
      breakdown: {},
      contributions: breakageContributions,
      explanation: "test",
    }
    result.risk.functionality_loss = {
      score: 31,
      level: "medium",
      formula: "test",
      breakdown: {},
      contributions: functionalityContributions,
      explanation: "test",
    }
    saveAnalysisContext(analysis)
    mocks.listImpactEntities.mockResolvedValue(impactEntities(analysis))
    mocks.simulateImpact.mockResolvedValue(result)

    await mount(<ImpactAnalysis />)
    await flush()
    const simulate = [...(container?.querySelectorAll("button") ?? [])]
      .find(button => button.textContent?.includes("Simulate"))
    await act(async () => {
      simulate?.dispatchEvent(new MouseEvent("click", { bubbles: true }))
      await new Promise(resolve => setTimeout(resolve, 0))
    })

    for (const [, label] of [...systemFactors, ...functionalityFactors]) {
      expect(container?.textContent).toContain(label)
    }
    expect(container?.textContent).not.toContain("unique_direct_dependents")
    expect(container?.textContent).not.toContain("data_config_integration_responsibilities")
    expect(container?.textContent).toContain("+8 / 25 points")
    expect(container?.textContent).toContain("+6 / 10 points")
    expect(container?.textContent).toContain("Overall Change Impact")
    expect(container?.textContent).toContain("37")

    for (const testId of ["system-breakage", "functionality-loss"]) {
      const grid = container?.querySelector(`[data-testid="score-breakdown-grid-${testId}"]`)
      expect(grid?.classList.contains("grid-cols-1")).toBe(true)
      expect(grid?.classList.contains("md:grid-cols-2")).toBe(true)
      expect(grid?.classList.contains("xl:grid-cols-3")).toBe(true)
    }

    const directCard = container?.querySelector<HTMLDetailsElement>(
      '[data-testid="score-factor-unique_direct_dependents"]',
    )
    expect(directCard?.classList.contains("min-w-0")).toBe(true)
    const label = directCard?.querySelector("summary span span")
    expect(label?.classList.contains("[overflow-wrap:anywhere]")).toBe(true)
    await act(async () => {
      directCard?.querySelector("summary")?.dispatchEvent(
        new MouseEvent("click", { bubbles: true }),
      )
    })
    expect(directCard?.open).toBe(true)
    expect(directCard?.textContent).toContain("src/caller.py:12")
    expect(directCard?.querySelector("li")?.textContent).toContain("src/caller.py:12")

    const emptyEvidenceCard = container?.querySelector(
      '[data-testid="score-factor-unresolved_references"]',
    )
    expect(emptyEvidenceCard?.textContent).toContain(
      "No supporting evidence contributed to this factor.",
    )
  })

  it("clears Change Impact state only on repository switch and loads the newly active graph", async () => {
    const first = makeAnalysis("example", "repo-a", "analysis-a", "commit-a")
    const second = makeAnalysis("example", "repo-b", "analysis-b", "commit-b")
    saveAnalysisContext(first)
    mocks.listImpactEntities.mockImplementation(async (analysis: RepositoryAnalysis) => impactEntities(analysis))

    await mount(<ImpactAnalysis />)
    await flush()
    saveAnalysisContext(second)
    await act(async () => {
      notifyAnalysisContextChanged(second.analysis_id ?? null)
      await new Promise(resolve => setTimeout(resolve, 0))
    })

    expect(container?.textContent).toContain("example/repo-b")
    expect(container?.textContent).toContain("Commit commit-b")
    expect(mocks.listImpactEntities).toHaveBeenCalledTimes(2)
    expect(mocks.listImpactEntities.mock.calls[1][0].analysis_id).toBe("analysis-b")
    expect(container?.querySelector<HTMLSelectElement>(
      'select[aria-label="Filter entities by type"]',
    )?.value).toBe("all")
    expect(container?.querySelector<HTMLInputElement>(
      'input[placeholder="Search name or file path"]',
    )?.value).toBe("")
    expect(container?.querySelectorAll<HTMLSelectElement>("select")[1]?.value)
      .toBe("function:src/repo-b.py:run:1")
  })

  it("does not keep a previous score visible after a rate-limited request", async () => {
    const analysis = makeAnalysis("example", "small-repo", "analysis-small", "commit-small")
    saveAnalysisContext(analysis)
    mocks.listImpactEntities.mockResolvedValue(impactEntities(analysis))
    mocks.simulateImpact
      .mockResolvedValueOnce(impactResult(analysis))
      .mockRejectedValueOnce(new mocks.ImpactApiError("Rate limit exceeded.", 429, 5000))

    await mount(<ImpactAnalysis />)
    await flush()
    const simulate = [...(container?.querySelectorAll("button") ?? [])]
      .find(button => button.textContent?.includes("Simulate"))
    await act(async () => {
      simulate?.dispatchEvent(new MouseEvent("click", { bubbles: true }))
      await new Promise(resolve => setTimeout(resolve, 0))
    })
    expect(container?.textContent).toContain("Overall Change Impact")

    await act(async () => {
      simulate?.dispatchEvent(new MouseEvent("click", { bubbles: true }))
      await new Promise(resolve => setTimeout(resolve, 0))
    })

    expect(mocks.simulateImpact).toHaveBeenCalledTimes(2)
    expect(container?.textContent).toContain("failed request did not produce an impact score")
    expect(container?.textContent).toContain("Retry is available in")
    expect(container?.textContent).not.toContain("Overall Change Impact")
    expect(simulate?.hasAttribute("disabled")).toBe(true)
  })

  it("guards against duplicate impact requests before React rerenders", async () => {
    const analysis = makeAnalysis("example", "small-repo", "analysis-small", "commit-small")
    saveAnalysisContext(analysis)
    mocks.listImpactEntities.mockResolvedValue(impactEntities(analysis))
    let resolveImpact: (value: ImpactResult) => void = () => {}
    mocks.simulateImpact.mockReturnValue(
      new Promise<ImpactResult>(resolve => {
        resolveImpact = resolve
      }),
    )

    await mount(<ImpactAnalysis />)
    await flush()
    const simulate = [...(container?.querySelectorAll("button") ?? [])]
      .find(button => button.textContent?.includes("Simulate"))
    await act(async () => {
      simulate?.dispatchEvent(new MouseEvent("click", { bubbles: true }))
      simulate?.dispatchEvent(new MouseEvent("click", { bubbles: true }))
      await new Promise(resolve => setTimeout(resolve, 0))
    })
    expect(mocks.simulateImpact).toHaveBeenCalledTimes(1)

    await act(async () => {
      resolveImpact(impactResult(analysis))
      await new Promise(resolve => setTimeout(resolve, 0))
    })
    expect(container?.textContent).toContain("Completed result")
  })

  it("shows heuristic drift and a missing-baseline message for a valid active analysis", async () => {
    const analysis = makeAnalysis("example", "small-repo", "analysis-small", "commit-small")
    saveAnalysisContext(analysis)
    mocks.analyzeArchitectureDrift.mockImplementation(async (repository: RepositoryAnalysis) => driftResult(repository))
    mocks.suggestArchitecture.mockResolvedValue({
      suggested_architecture: { name: "Unconfirmed suggestion", components: [], relationships: [], rules: [] },
      confirmed: false,
      ai_assisted: false,
      ai_status: "deterministic",
      evidence: [],
      limitations: [],
    })

    await mount(<ArchitectureDrift />)
    await flush()

    expect(container?.textContent).toContain("example/small-repo")
    expect(container?.textContent).toContain("No confirmed baseline exists.")
    expect(container?.textContent).not.toContain("No active repository analysis")
    expect(mocks.analyzeArchitectureDrift).toHaveBeenCalledWith(
      analysis,
      undefined,
      undefined,
      expect.any(AbortSignal),
    )
    expect(mocks.suggestArchitecture).toHaveBeenCalledWith(
      analysis,
      expect.any(AbortSignal),
    )
  })

  it("rejects a drift response from a different analysis context", async () => {
    const analysis = makeAnalysis("example", "repo-a", "analysis-a", "commit-a")
    saveAnalysisContext(analysis)
    mocks.analyzeArchitectureDrift.mockResolvedValue({
      ...driftResult(analysis),
      source_analysis_id: "analysis-other",
    })
    mocks.suggestArchitecture.mockResolvedValue({
      suggested_architecture: { name: "Suggestion", components: [], relationships: [], rules: [] },
      confirmed: false,
      ai_assisted: false,
      ai_status: "deterministic",
      evidence: [],
      limitations: [],
    })

    await mount(<ArchitectureDrift />)
    await flush()

    expect(container?.textContent).toContain("does not match the active repository analysis and commit")
    expect(container?.textContent).not.toContain("Drift Score")
  })
})
