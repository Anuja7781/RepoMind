// @vitest-environment jsdom

import { act } from "react"
import { createRoot, type Root } from "react-dom/client"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import type { RepositoryAnalysis } from "@/services/analysisApi"
import RepositoryAnalyzer from "./index"

const mocks = vi.hoisted(() => ({
  useAnalysis: vi.fn(),
}))

vi.mock("@/hooks/useAnalysis", () => mocks)
vi.mock("framer-motion", () => ({
  motion: { div: ({ children, ...props }: React.HTMLAttributes<HTMLDivElement>) => <div {...props}>{children}</div> },
  AnimatePresence: ({ children }: { children: React.ReactNode }) => <>{children}</>,
}))
vi.mock("./ArchitectureGraph", () => ({ default: () => <div>Architecture graph panel</div> }))
vi.mock("./AnalysisCoveragePanel", () => ({ default: () => null }))
vi.mock("./KnowledgeGraph", () => ({ default: () => <div>Knowledge graph panel</div> }))
vi.mock("./DatabaseGraph", () => ({
  default: ({ analysis }: { analysis: RepositoryAnalysis }) => (
    <div data-testid="database-graph-panel">Database graph for {analysis.owner}/{analysis.name}</div>
  ),
}))
vi.mock("./RepositoryTree", () => ({ default: () => null }))
vi.mock("./SecurityPanel", () => ({ default: () => <div>Security panel</div> }))
vi.mock("./MetricsPanel", () => ({ default: () => <div>Metrics panel</div> }))
vi.mock("./DocumentationPanel", () => ({ default: () => <div>Documentation panel</div> }))
vi.mock("./AIInsights", () => ({ default: () => <div>AI insights panel</div> }))
vi.mock("./RepositoryChat", () => ({ default: () => <div>Repository chat panel</div> }))

function repository(): RepositoryAnalysis {
  return {
    analysis_id: "active-analysis",
    owner: "octocat",
    name: "database-demo",
    description: "Test repository",
    default_branch: "main",
    stars: 2,
    forks: 0,
    repository_size: 1,
    languages: { SQL: 1 },
    structure: [],
    source_files: [],
    ast_analysis: [],
    dependency_analysis: [],
    dependency_graph: { nodes: [], edges: [] },
    entity_graph: { nodes: [], edges: [] },
    architecture_analysis: {
      components: [],
      relationships: [],
      architecture_pattern: "unknown",
      confidence: "low",
      entry_point: null,
      primary_language: null,
      description: "",
      evidence: [],
      architecture_basis: "",
      documentation_available: false,
    },
    security_analysis: {
      status: "completed",
      summary: "",
      findings: [],
      total_findings: 0,
      critical_count: 0,
      high_count: 0,
      medium_count: 0,
      low_count: 0,
      files_scanned: 0,
      rules_applied: [],
      rules_triggered: [],
      files_skipped: 0,
      skipped_reasons: {},
    },
    metrics: null,
    documentation_analysis: null,
    bug_risk_analysis: {
      status: "completed",
      total_files_analyzed: 0,
      files_analyzed: 0,
      signals_used: [],
      high_risk_count: 0,
      medium_risk_count: 0,
      low_risk_count: 0,
      critical_count: 0,
      findings: [],
    },
    tree_item_count: 0,
    source_files_count: 0,
    ast_files_count: 0,
    source_files_skipped: 0,
    source_skip_reasons: {},
    analysis_warnings: [],
  } as RepositoryAnalysis
}

let root: Root | null = null
let container: HTMLDivElement | null = null

beforeEach(() => {
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true)
  mocks.useAnalysis.mockReset().mockReturnValue({
    state: "complete",
    phases: [],
    currentPhase: 0,
    phaseProgress: 100,
    result: { repository: repository(), completedAt: "now" },
    error: null,
    persistenceWarning: null,
    repoUrl: "",
    setRepoUrl: vi.fn(),
    startAnalysis: vi.fn(),
    loadTransferredAnalysis: vi.fn(),
    reset: vi.fn(),
  })
})

afterEach(() => {
  if (root) act(() => root?.unmount())
  root = null
  container?.remove()
  container = null
  vi.unstubAllGlobals()
})

describe("Repository Analyzer result navigation", () => {
  it("adds a lazy Database Graph tab while retaining existing result tabs", async () => {
    container = document.createElement("div")
    document.body.append(container)
    root = createRoot(container)
    await act(async () => {
      root?.render(<RepositoryAnalyzer />)
    })

    const buttons = [...(container.querySelectorAll("button") ?? [])]
    for (const label of [
      "Overview",
      "Architecture",
      "Knowledge Graph",
      "Database Graph",
      "Security",
      "Metrics",
      "Bug Prediction",
      "Documentation",
      "AI Insights",
      "Repository Chat",
    ]) {
      expect(buttons.some(button => button.textContent?.trim() === label)).toBe(true)
    }
    expect(container.querySelector('[data-testid="database-graph-panel"]')).toBeNull()

    await act(async () => {
      buttons.find(button => button.textContent?.trim() === "Database Graph")?.click()
    })
    expect(container.textContent).toContain("Database graph for octocat/database-demo")

    await act(async () => {
      [...(container?.querySelectorAll("button") ?? [])]
        .find(button => button.textContent?.trim() === "Knowledge Graph")
        ?.click()
    })
    expect(container.textContent).toContain("Knowledge graph panel")
    expect(container.querySelector('[data-testid="database-graph-panel"]')).toBeNull()

    await act(async () => {
      [...(container?.querySelectorAll("button") ?? [])]
        .find(button => button.textContent?.trim() === "Repository Chat")
        ?.click()
    })
    expect(container.textContent).toContain("Repository chat panel")

    await act(async () => {
      [...(container?.querySelectorAll("button") ?? [])]
        .find(button => button.textContent?.trim() === "AI Insights")
        ?.click()
    })
    expect(container.textContent).toContain("AI insights panel")
  })
})
