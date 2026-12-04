// @vitest-environment jsdom

import { act } from "react"
import { createRoot, type Root } from "react-dom/client"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import {
  useAnalysis,
  type InitialAnalysisRequest,
  type UseAnalysisReturn,
} from "./useAnalysis"
import type { RepositoryAnalysis } from "@/services/analysisApi"
import { saveAnalysisAccessKey } from "@/services/analysisAccess"
import { getActiveStoredAnalysis, saveAnalysisContext } from "@/services/analysisSession"

const REPOSITORY_A = "https://github.com/example/repo-a"
const REPOSITORY_B = "https://github.com/example/repo-b"

function makeAnalysis(owner: string, name: string, analysisId: string): RepositoryAnalysis {
  const branch = "main"
  return {
    analysis_id: analysisId,
    normalized_repository_url: `https://github.com/${owner}/${name}`,
    name,
    owner,
    description: null,
    default_branch: branch,
    stars: 0,
    forks: 0,
    repository_size: 0,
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
      status: "no_eligible_files",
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
      status: "no_eligible_files",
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
      repository: `${owner}/${name}`,
      branch,
      commit_id: `${analysisId}-commit`,
      analyzed_at: new Date().toISOString(),
      files_discovered: 0,
      eligible_source_files: 0,
      files_retrieved: 0,
      files_analyzed: 0,
      files_failed: 0,
      files_skipped: 0,
      ast_coverage_percent: 0,
      graph_coverage_percent: 0,
      languages_supported: [],
      languages_detected: [],
      methods_used: [],
      rules_version: "test",
      limitations: [],
      warnings: [],
    },
  }
}

function jsonResponse(payload: unknown, status = 200): Response {
  return {
    ok: status >= 200 && status < 300,
    status,
    json: async () => payload,
  } as Response
}

let root: Root | null = null
let container: HTMLDivElement | null = null
let current: UseAnalysisReturn

function Probe({ initialRequest = null }: { initialRequest?: InitialAnalysisRequest | null }) {
  current = useAnalysis(initialRequest)
  return <div data-state={current.state}>{current.result?.repository.name ?? "no-result"}</div>
}

async function mount(initialRequest?: InitialAnalysisRequest | null): Promise<void> {
  container = document.createElement("div")
  document.body.append(container)
  root = createRoot(container)
  await act(async () => {
    root?.render(<Probe initialRequest={initialRequest} />)
  })
}

beforeEach(() => {
  sessionStorage.clear()
  saveAnalysisAccessKey("test-access-key")
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true)
})

afterEach(() => {
  if (root) {
    act(() => root?.unmount())
  }
  root = null
  container?.remove()
  container = null
  vi.unstubAllGlobals()
})

describe("useAnalysis repository isolation", () => {
  it("shows loading instead of restoring the previous repository for a submitted URL", async () => {
    const previous = makeAnalysis("example", "repo-a", "analysis-a")
    saveAnalysisContext(previous)

    await mount({ id: "request-b", repositoryUrl: REPOSITORY_B })

    expect(current.state).toBe("running")
    expect(current.repoUrl).toBe(REPOSITORY_B)
    expect(current.result).toBeNull()
    expect(container?.textContent).toBe("no-result")
  })

  it("clears the active result and reports failure instead of presenting it as new data", async () => {
    const previous = makeAnalysis("example", "repo-a", "analysis-a")
    saveAnalysisContext(previous)
    let rejectRepositoryRequest!: (response: Response) => void
    const fetchMock = vi.fn(() => new Promise<Response>(resolve => {
      rejectRepositoryRequest = resolve
    }))
    vi.stubGlobal("fetch", fetchMock)
    await mount()

    let request!: Promise<void>
    await act(async () => {
      request = current.startAnalysis(REPOSITORY_B)
    })
    expect(current.state).toBe("running")
    expect(current.result).toBeNull()
    expect(getActiveStoredAnalysis()).toBeNull()

    await act(async () => {
      rejectRepositoryRequest(jsonResponse({ detail: "Repository not found" }, 404))
      await request
    })

    expect(current.state).toBe("error")
    expect(current.error).toContain("Repository could not be found")
    expect(current.result).toBeNull()
    expect(getActiveStoredAnalysis()).toBeNull()
    expect(sessionStorage.getItem("repomind.analysis.analysis-a")).toBeNull()
  })

  it("aborts and ignores a stale response after a newer repository request completes", async () => {
    const pending = new Map<string, {
      resolve: (response: Response) => void
      signal?: AbortSignal
    }>()
    const fetchMock = vi.fn((_input: RequestInfo | URL, init?: RequestInit) => {
      const body = JSON.parse(String(init?.body)) as { repository_url: string }
      return new Promise<Response>(resolve => {
        pending.set(body.repository_url, { resolve, signal: init?.signal as AbortSignal | undefined })
      })
    })
    vi.stubGlobal("fetch", fetchMock)
    await mount()

    let requestA!: Promise<void>
    await act(async () => {
      requestA = current.startAnalysis(REPOSITORY_A)
    })
    const first = pending.get(REPOSITORY_A)
    expect(first).toBeDefined()

    let requestB!: Promise<void>
    await act(async () => {
      requestB = current.startAnalysis(REPOSITORY_B)
    })
    const second = pending.get(REPOSITORY_B)
    expect(second).toBeDefined()
    expect(first?.signal?.aborted).toBe(true)
    expect(current.state).toBe("running")
    expect(current.result).toBeNull()

    await act(async () => {
      second?.resolve(jsonResponse(makeAnalysis("example", "repo-b", "analysis-b")))
      await requestB
    })
    expect(current.state).toBe("complete")
    expect(current.result?.repository.analysis_id).toBe("analysis-b")
    expect(getActiveStoredAnalysis()?.analysis_id).toBe("analysis-b")

    await act(async () => {
      first?.resolve(jsonResponse(makeAnalysis("example", "repo-a", "analysis-a")))
      await requestA
    })
    expect(current.result?.repository.analysis_id).toBe("analysis-b")
    expect(getActiveStoredAnalysis()?.analysis_id).toBe("analysis-b")
    expect(sessionStorage.getItem("repomind.analysis.analysis-a")).toBeNull()
    expect(JSON.parse(sessionStorage.getItem("repomind.activeAnalysisReference") ?? "null").analysis_id)
      .toBe("analysis-b")
  })
})
