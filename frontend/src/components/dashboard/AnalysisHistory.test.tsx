// @vitest-environment jsdom

import { act } from "react"
import { createRoot, type Root } from "react-dom/client"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import AnalysisHistory from "./AnalysisHistory"

vi.mock("@/services/dashboardApi", () => ({
  getHistory: vi.fn().mockResolvedValue({
    items: [{
      id: "run-1",
      analysis_id: "analysis-1",
      repository: "octocat/Hello-World",
      repository_id: "repo-1",
      branch: "master",
      commit_sha: "abc123",
      started_at: "2026-12-11T10:00:00Z",
      completed_at: "2026-12-11T10:00:03Z",
      duration_seconds: 3,
      analysis_type: "scheduled",
      status: "completed",
      is_latest_success: true,
      summary: { security_findings: 2 },
    }],
    page: 1,
    page_size: 20,
    total: 1,
    pages: 1,
  }),
  getHistoryDetail: vi.fn().mockResolvedValue({
    id: "run-1",
    analysis_id: "analysis-1",
    repository_id: "repo-1",
    repository: "octocat/Hello-World",
    owner: "octocat",
    repository_name: "Hello-World",
    branch: "master",
    commit_sha: "abc123",
    status: "completed",
    trigger_type: "scheduled",
    duration_seconds: 3,
    started_at: "2026-12-11T10:00:00Z",
    completed_at: "2026-12-11T10:00:03Z",
    error_message: null,
    snapshot: {
      analysis_id: "analysis-1",
      owner: "octocat",
      name: "Hello-World",
      description: "Test repository",
      default_branch: "master",
      stars: 1,
      forks: 1,
      repository_size: 1,
      languages: { Python: 1 },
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
        confidence: "medium",
        entry_point: null,
        primary_language: "Python",
        description: "Two architectural components were recovered.",
        evidence: [],
        architecture_basis: "Source-recovered architecture",
        documentation_available: false,
      },
      security_analysis: {
        status: "completed",
        summary: "Static analysis",
        findings: [],
        total_findings: 0,
        critical_count: 0,
        high_count: 0,
        medium_count: 0,
        low_count: 0,
        informational_count: 0,
        files_scanned: 1,
        rules_applied: [],
        rules_triggered: [],
        files_skipped: 0,
        skipped_reasons: {},
      },
      bug_risk_analysis: { status: "completed", findings: [], total_files_analyzed: 0, files_analyzed: 0, signals_used: [], high_risk_count: 0, medium_risk_count: 0, low_risk_count: 0, critical_count: 0 },
      tree_item_count: 0,
      source_files_count: 1,
      ast_files_count: 1,
      source_files_skipped: 0,
      source_skip_reasons: {},
      analysis_warnings: [],
      coverage: {
        status: "complete",
        repository: "octocat/Hello-World",
        branch: "master",
        commit_id: "abc123",
        analyzed_at: "2026-12-11T10:00:00Z",
        files_discovered: 1,
        eligible_source_files: 1,
        files_retrieved: 1,
        files_analyzed: 1,
        files_failed: 0,
        files_skipped: 0,
        ast_coverage_percent: 100,
        graph_coverage_percent: 100,
        languages_supported: ["Python"],
        languages_detected: ["Python"],
        methods_used: [],
        rules_version: "1.0",
        limitations: [],
        warnings: [],
      },
    },
    comparison: {
      previous_run_id: null,
      previous_commit_sha: null,
      baseline_exists: false,
      security: { new: [], resolved: [], modified: [], unchanged: [] },
      architecture: { added: [], removed: [], unchanged: [] },
      database: { added: [], removed: [], unchanged: [], available: false },
      change_impact: { added: [], removed: [], unchanged: [] },
    },
    results: [{ result_type: "repository_analysis", payload: {} }],
  }),
}))

let root: Root | null = null
let container: HTMLDivElement | null = null

beforeEach(() => {
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true)
  container = document.createElement("div")
  document.body.append(container)
  root = createRoot(container)
})

afterEach(() => {
  if (root) act(() => root?.unmount())
  root = null
  container?.remove()
  container = null
  vi.unstubAllGlobals()
})

describe("Analysis History", () => {
  it("renders and opens an individual historical run", async () => {
    await act(async () => {
      root?.render(<AnalysisHistory />)
      await Promise.resolve()
    })
    expect(container?.textContent).toContain("octocat/Hello-World")
    expect(container?.textContent).toContain("Scheduled")

    const runButton = Array.from(container?.querySelectorAll("button") ?? [])
      .find(button => button.textContent?.includes("octocat/Hello-World"))
    await act(async () => {
      runButton?.dispatchEvent(new MouseEvent("click", { bubbles: true }))
      await Promise.resolve()
    })
    expect(container?.textContent).toContain("Saved Analysis Report")
    expect(container?.textContent).toContain("Executive Summary")
    const changesTab = Array.from(container?.querySelectorAll("button") ?? [])
      .find(button => button.textContent?.trim() === "What Changed?")
    await act(async () => {
      changesTab?.dispatchEvent(new MouseEvent("click", { bubbles: true }))
      await Promise.resolve()
    })
    expect(container?.textContent).toContain("First successful analysis baseline")
    expect(container?.textContent).not.toContain('"snapshot"')
  })
})
