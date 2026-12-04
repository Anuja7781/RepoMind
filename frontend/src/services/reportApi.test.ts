// @vitest-environment jsdom

import { afterEach, describe, expect, it, vi } from "vitest"
import type { RepositoryAnalysis } from "./analysisApi"
import type { AIAnalysisOutput } from "./aiApi"
import { saveAnalysisAccessKey } from "./analysisAccess"

const mocks = vi.hoisted(() => ({
  getActiveStoredAnalysis: vi.fn(),
}))

vi.mock("./analysisSession", () => ({
  getActiveStoredAnalysis: mocks.getActiveStoredAnalysis,
}))

import { downloadAnalysisReport } from "./reportApi"

function makeAnalysis(id = "analysis-1"): RepositoryAnalysis {
  return {
    analysis_id: id,
    normalized_repository_url: "https://github.com/example/repo",
    name: "repo",
    owner: "example",
    description: null,
    default_branch: "main",
    stars: 0,
    forks: 0,
    repository_size: 1,
    languages: {},
    structure: [],
    source_files: [],
    ast_analysis: [],
    dependency_analysis: [],
    dependency_graph: { nodes: [], edges: [] },
    entity_graph: { nodes: [], edges: [] },
    architecture_analysis: {
      components: [],
      relationships: [],
      architecture_pattern: "Repository structure",
      confidence: "low",
      entry_point: null,
      primary_language: null,
      description: "Test analysis",
      evidence: [],
      architecture_basis: "Source-recovered architecture",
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
    coverage: {
      status: "complete",
      repository: "example/repo",
      branch: "main",
      commit_id: "commit-1",
      analyzed_at: "2026-03-10T12:00:00Z",
      files_discovered: 0,
      eligible_source_files: 0,
      files_retrieved: 0,
      files_analyzed: 0,
      files_failed: 0,
      files_skipped: 0,
      ast_coverage_percent: 100,
      graph_coverage_percent: 100,
      languages_supported: [],
      languages_detected: [],
      methods_used: [],
      rules_version: "1",
      limitations: [],
      warnings: [],
    },
  }
}

afterEach(() => {
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
  sessionStorage.clear()
})

describe("analysis report download", () => {
  it("binds completed AI output to the active snapshot and downloads one PDF", async () => {
    const analysis = makeAnalysis()
    mocks.getActiveStoredAnalysis.mockReturnValue(analysis)
    saveAnalysisAccessKey("test-access-key")
    const fetchMock = vi.fn().mockResolvedValue(
      new Response("pdf", {
        status: 200,
        headers: { "Content-Type": "application/pdf" },
      }),
    )
    vi.stubGlobal("fetch", fetchMock)
    vi.stubGlobal("URL", {
      createObjectURL: vi.fn(() => "blob:report"),
      revokeObjectURL: vi.fn(),
    })
    const click = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {})

    await downloadAnalysisReport(
      analysis,
      {
        provider: "test",
        model: "test",
        status: "completed",
        repository_summary: "",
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
      } satisfies AIAnalysisOutput,
    )

    const requestOptions = fetchMock.mock.calls[0][1] as RequestInit
    const payload = JSON.parse(requestOptions.body as string)
    expect(payload.ai_result).toMatchObject({
      source_analysis_id: "analysis-1",
      source_commit_id: "commit-1",
      repository: "example/repo",
      branch: "main",
    })
    expect(fetchMock).toHaveBeenCalledTimes(1)
    expect(click).toHaveBeenCalledTimes(1)
  })

  it("rejects a dependent result from a different analysis before requesting a PDF", async () => {
    const analysis = makeAnalysis()
    mocks.getActiveStoredAnalysis.mockReturnValue(analysis)
    const fetchMock = vi.fn()
    vi.stubGlobal("fetch", fetchMock)

    await expect(downloadAnalysisReport(analysis, null, null, {
      impact_id: "impact-old",
      created_at: "2026-03-10T12:05:00Z",
      source_analysis_id: "analysis-old",
      source_commit_id: "commit-1",
      repository: "example/repo@main",
    })).rejects.toThrow("does not match the active repository")

    expect(fetchMock).not.toHaveBeenCalled()
  })

  it("does not download a report if the active analysis changes during generation", async () => {
    const analysis = makeAnalysis()
    mocks.getActiveStoredAnalysis
      .mockReturnValueOnce(analysis)
      .mockReturnValueOnce(makeAnalysis("analysis-2"))
    saveAnalysisAccessKey("test-access-key")
    const fetchMock = vi.fn().mockResolvedValue(
      new Response("pdf", {
        status: 200,
        headers: { "Content-Type": "application/pdf" },
      }),
    )
    vi.stubGlobal("fetch", fetchMock)
    const click = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {})

    await expect(downloadAnalysisReport(analysis, null)).rejects.toThrow(
      "active analysis changed while the report was being generated",
    )
    expect(click).not.toHaveBeenCalled()
  })
})
