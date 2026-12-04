// @vitest-environment jsdom

import { act } from "react"
import { createRoot, type Root } from "react-dom/client"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import type { RepositoryAnalysis } from "@/services/analysisApi"
import AnalysisCoveragePanel from "./AnalysisCoveragePanel"

const analysis: Pick<
  RepositoryAnalysis,
  "analysis_id" | "owner" | "name" | "default_branch" | "analysis_warnings" | "source_skip_reasons" | "coverage"
> = {
  analysis_id: "analysis-coverage",
  owner: "example",
  name: "small-repo",
  default_branch: "main",
  analysis_warnings: ["One source file was skipped."],
  source_skip_reasons: { file_too_large: 1 },
  coverage: {
    status: "partially_complete",
    repository: "example/small-repo",
    branch: "main",
    commit_id: "commit-coverage",
    analyzed_at: "2026-12-01T00:00:00Z",
    files_discovered: 12,
    eligible_source_files: 5,
    files_retrieved: 4,
    files_analyzed: 4,
    files_processed: 4,
    files_ast_parsed: 3,
    files_ast_parse_failed: 1,
    files_security_scanned: 4,
    files_bug_risk_analyzed: 4,
    files_dependency_graph_included: 2,
    files_failed: 0,
    files_skipped: 1,
    files_excluded: 2,
    files_retrieval_failed: 0,
    files_parse_failed: 1,
    ast_coverage_percent: 75,
    graph_coverage_percent: 50,
    languages_supported: ["python"],
    languages_detected: ["python"],
    methods_used: ["AST"],
    rules_version: "test",
    limitations: ["Graph coverage is lower than AST coverage."],
    warnings: [],
  },
}

let root: Root | null = null
let container: HTMLDivElement | null = null

beforeEach(() => {
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true)
})

afterEach(() => {
  if (root) act(() => root?.unmount())
  root = null
  container?.remove()
  container = null
  vi.unstubAllGlobals()
})

describe("AnalysisCoveragePanel", () => {
  it("keeps the initial coverage summary compact and places technical details behind disclosure", async () => {
    container = document.createElement("div")
    document.body.append(container)
    root = createRoot(container)
    await act(async () => {
      root?.render(<AnalysisCoveragePanel analysis={analysis} />)
    })

    expect(container.textContent).toContain("12 repository files discovered")
    expect(container.textContent).toContain("4 source files analyzed")
    expect(container.textContent).toContain("AST coverage 75%")
    const details = container.querySelector("details")
    expect(details?.open).toBe(false)
    expect(details?.querySelector("summary")?.textContent).toBe("View coverage details")
    expect(details?.textContent).toContain("AST parse failures")
    expect(details?.textContent).toContain("Dependency graph files")
    expect(details?.textContent).toContain("Retrieval failures")
    expect(details?.textContent).toContain("file too large")
    expect(container.textContent).not.toContain("API source: CURRENT BACKEND")
  })

  it("omits a percentage when there is no eligible-file denominator", async () => {
    container = document.createElement("div")
    document.body.append(container)
    root = createRoot(container)
    const noEligible: typeof analysis = {
      ...analysis,
      coverage: {
        ...analysis.coverage!,
        eligible_source_files: 0,
        files_analyzed: 0,
        ast_coverage_percent: null,
      },
    }
    await act(async () => {
      root?.render(<AnalysisCoveragePanel analysis={noEligible} />)
    })

    expect(container.textContent).toContain("0 source files analyzed")
    expect(container.querySelector('[data-testid="coverage-percentage"]')).toBeNull()
  })
})
