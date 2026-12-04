// @vitest-environment jsdom

import { act } from "react"
import { createRoot, type Root } from "react-dom/client"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import type { RepositoryAnalysis } from "@/services/analysisApi"
import AIInsights from "./AIInsights"

const mocks = vi.hoisted(() => ({
  downloadAnalysisReport: vi.fn(),
  getActiveStoredAnalysis: vi.fn(),
  runAIReasoning: vi.fn(),
}))

vi.mock("@/services/aiApi", () => ({
  runAIReasoning: mocks.runAIReasoning,
}))
vi.mock("@/services/reportApi", () => ({
  downloadAnalysisReport: mocks.downloadAnalysisReport,
}))
vi.mock("@/services/analysisSession", () => ({
  getActiveStoredAnalysis: mocks.getActiveStoredAnalysis,
}))
vi.mock("@/hooks/useActiveRepositoryAnalysis", () => ({
  getAnalysisContextKey: (analysis: RepositoryAnalysis | null) => {
    if (!analysis?.analysis_id) return null
    return [
      analysis.analysis_id,
      `${analysis.owner}/${analysis.name}`.toLocaleLowerCase(),
      analysis.coverage?.branch ?? analysis.default_branch,
      analysis.coverage?.commit_id ?? "",
    ].join("|")
  },
}))

function makeAnalysis(id = "analysis-1"): RepositoryAnalysis {
  return {
    analysis_id: id,
    owner: "example",
    name: "repo",
    default_branch: "main",
    description: null,
    coverage: {
      branch: "main",
      commit_id: "commit-1",
    },
  } as RepositoryAnalysis
}

describe("AIInsights report action", () => {
  let container: HTMLDivElement
  let root: Root
  let analysis: RepositoryAnalysis

  beforeEach(() => {
    analysis = makeAnalysis()
    mocks.getActiveStoredAnalysis.mockReturnValue(analysis)
    mocks.downloadAnalysisReport.mockResolvedValue(undefined)
    mocks.runAIReasoning.mockReset()
    container = document.createElement("div")
    document.body.appendChild(container)
    root = createRoot(container)
  })

  afterEach(async () => {
    await act(async () => root.unmount())
    container.remove()
    sessionStorage.clear()
    vi.clearAllMocks()
  })

  it("renders a single clearly labelled PDF action and ignores global latest results", async () => {
    sessionStorage.setItem(
      "repomind.latestImpactResult",
      JSON.stringify({
        source_analysis_id: "analysis-old",
        impact_id: "impact-old",
      }),
    )
    await act(async () => {
      root.render(<AIInsights repository={analysis} />)
    })

    const reportButtons = [...container.querySelectorAll("button")]
      .filter(button => button.textContent?.includes("Analysis Report"))
    expect(reportButtons).toHaveLength(1)
    expect(reportButtons[0].textContent).toContain("Download Analysis Report (PDF)")

    await act(async () => {
      reportButtons[0].click()
      await Promise.resolve()
    })
    expect(mocks.downloadAnalysisReport).toHaveBeenCalledWith(
      analysis,
      null,
      null,
      null,
    )
  })

  it("does not display AI results from a previous repository analysis", async () => {
    mocks.runAIReasoning.mockResolvedValue({
      status: "completed",
      provider: "test",
      model: "test",
      repository_summary: "old repository summary",
      purpose: "",
      project_type: "",
      functionalities: [],
      technology_stack: [],
      architecture_summary: "",
      architecture_pattern: "",
      entry_points: [],
      security_summary: "",
      security_priorities: [],
      bug_risk_summary: "",
      high_risk_areas: [],
      code_quality_summary: "",
      documentation_summary: "",
      key_findings: [],
      recommendations: [],
      installation: [],
      usage: [],
      important_files: [],
      limitations: [],
      executive_summary: "",
    })
    await act(async () => {
      root.render(<AIInsights repository={analysis} />)
    })
    const runButton = [...container.querySelectorAll("button")]
      .find(button => button.textContent?.includes("Run AI Analysis"))
    expect(runButton).toBeDefined()
    await act(async () => {
      runButton?.click()
      await Promise.resolve()
    })
    expect(container.textContent).toContain("old repository summary")

    const nextAnalysis = makeAnalysis("analysis-2")
    mocks.getActiveStoredAnalysis.mockReturnValue(nextAnalysis)
    await act(async () => {
      root.render(<AIInsights repository={nextAnalysis} />)
    })
    expect(container.textContent).not.toContain("old repository summary")
  })
})
