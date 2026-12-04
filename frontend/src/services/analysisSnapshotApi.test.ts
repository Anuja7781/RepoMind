// @vitest-environment jsdom

import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

const mocks = vi.hoisted(() => ({
  getAnalysisAuthorizationHeader: vi.fn(() => "Bearer test-access-key"),
  saveAnalysisAccessKey: vi.fn(),
}))

vi.mock("./analysisAccess", () => mocks)

import { retrieveAnalysisSnapshot } from "./analysisApi"

function validAnalysis() {
  return {
    analysis_id: "analysis-1",
    normalized_repository_url: "https://github.com/example/repo",
    owner: "example",
    name: "repo",
    default_branch: "main",
    coverage: {
      repository: "example/repo",
      branch: "main",
      commit_id: "commit-1",
    },
    languages: {},
    structure: [],
    source_files: [],
    analysis_warnings: [],
    ast_analysis: [],
    dependency_analysis: [],
    dependency_graph: {},
    entity_graph: {},
    architecture_analysis: {},
    security_analysis: {},
    bug_risk_analysis: {},
  }
}

const fetchMock = vi.fn()

beforeEach(() => {
  fetchMock.mockReset()
  vi.stubGlobal("fetch", fetchMock)
})

afterEach(() => {
  vi.unstubAllGlobals()
})

describe("retrieveAnalysisSnapshot", () => {
  it("uses a protected, no-store GET keyed by analysis ID", async () => {
    fetchMock.mockResolvedValue({
      ok: true,
      status: 200,
      json: async () => validAnalysis(),
    } as Response)
    const controller = new AbortController()

    await retrieveAnalysisSnapshot("analysis/id", controller.signal)

    expect(fetchMock).toHaveBeenCalledWith(
      "/api/analysis-snapshots/analysis%2Fid",
      expect.objectContaining({
        method: "GET",
        headers: { Authorization: "Bearer test-access-key" },
        cache: "no-store",
        signal: controller.signal,
      }),
    )
  })

  it("explains that an expired snapshot requires a new analysis", async () => {
    fetchMock.mockResolvedValue({
      ok: false,
      status: 404,
      json: async () => ({
        detail: "The repository analysis snapshot is unavailable or expired. Run repository analysis again.",
      }),
    } as Response)

    await expect(retrieveAnalysisSnapshot("expired-id")).rejects.toThrow(
      "Run repository analysis again",
    )
  })
})
