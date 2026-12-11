// @vitest-environment jsdom

import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import type { RepositoryAnalysis } from "./analysisApi"

const mocks = vi.hoisted(() => ({
  getAnalysisAuthorizationHeader: vi.fn(() => "Bearer test-access-key"),
  saveAnalysisAccessKey: vi.fn(),
}))

vi.mock("./analysisAccess", () => mocks)

import {
  analyzeDatabaseGraph,
  DatabaseGraphApiError,
  databaseGraphRequestFromAnalysis,
  retrieveDatabaseGraph,
} from "./databaseGraphApi"

function analysis(overrides: Partial<RepositoryAnalysis> = {}): RepositoryAnalysis {
  const base = {
    analysis_id: "analysis-1",
    owner: "octocat",
    name: "database-demo",
    default_branch: "main",
    coverage: {
      branch: "feature/db",
      commit_id: "commit-123",
    },
  }
  const value = { ...base, ...overrides, coverage: { ...base.coverage, ...overrides.coverage } }
  return value as RepositoryAnalysis
}

function apiResponse() {
  return {
    database_graph_id: "graph-123",
    result: {
      database_graph_version: "database-graph-1",
      source_analysis_id: "analysis-1",
      source_commit_id: "commit-123",
      repository: "octocat/database-demo",
      branch: "feature/db",
      graph: { nodes: [], edges: [] },
      capabilities: [],
      conflicts: [],
      unresolved_references: [],
      coverage: {
        status: "completed",
        files_discovered: 0,
        artifacts_analyzed: 0,
        artifacts_parse_failed: 0,
        technologies_detected: [],
        per_technology: {},
        languages_detected: [],
        detectors_applied: [],
        unsupported_patterns: [],
        unresolved_references: 0,
        conflicts: 0,
        limitations: [],
      },
    },
  }
}

const fetchMock = vi.fn()

beforeEach(() => {
  fetchMock.mockReset()
  mocks.getAnalysisAuthorizationHeader.mockClear()
  mocks.saveAnalysisAccessKey.mockClear()
  vi.stubGlobal("fetch", fetchMock)
})

afterEach(() => {
  vi.unstubAllGlobals()
})

describe("Database Graph API", () => {
  it("uses the active analysis identity and never sends repository source contents", async () => {
    fetchMock.mockResolvedValue({
      ok: true,
      status: 200,
      json: async () => apiResponse(),
    } as Response)
    const active = analysis({
      source_files: [{ path: "src/app.py", language: "python", content: "private source" }],
    })

    await analyzeDatabaseGraph(active)

    const [url, options] = fetchMock.mock.calls[0]
    expect(url).toBe("/api/database-graph/analyze")
    expect(options).toMatchObject({
      method: "POST",
      headers: {
        Authorization: "Bearer test-access-key",
        "Content-Type": "application/json",
      },
      cache: "no-store",
    })
    expect(JSON.parse(options.body)).toEqual({
      analysis_id: "analysis-1",
      repository: "octocat/database-demo",
      branch: "feature/db",
      commit_sha: "commit-123",
    })
    expect(options.body).not.toContain("private source")
    expect(options.body).not.toContain("database_artifact_files")
  })

  it("falls back to the default branch and allows an unavailable commit SHA", () => {
    const request = databaseGraphRequestFromAnalysis(analysis({
      coverage: { ...analysis().coverage!, branch: null, commit_id: null },
    }))

    expect(request).toEqual({
      analysis_id: "analysis-1",
      repository: "octocat/database-demo",
      branch: "main",
      commit_sha: null,
    })
  })

  it("retrieves a graph result by ID with an authenticated no-store GET", async () => {
    fetchMock.mockResolvedValue({
      ok: true,
      status: 200,
      json: async () => apiResponse(),
    } as Response)
    const controller = new AbortController()

    await retrieveDatabaseGraph("graph/id", controller.signal)

    expect(fetchMock).toHaveBeenCalledWith(
      "/api/database-graph/graph%2Fid",
      expect.objectContaining({
        method: "GET",
        headers: { Authorization: "Bearer test-access-key" },
        cache: "no-store",
        signal: controller.signal,
      }),
    )
  })

  it("discards unexpected internal artifact fields from API results", async () => {
    const unsafe = {
      ...apiResponse(),
      database_artifact_files: [{ path: "secrets.env", content: "private raw config" }],
      result: {
        ...apiResponse().result,
        database_artifact_files: [{ path: "schema.sql", content: "private schema" }],
      },
    }
    fetchMock.mockResolvedValue({
      ok: true,
      status: 200,
      json: async () => unsafe,
    } as Response)

    const graph = await retrieveDatabaseGraph("graph-123")

    expect(graph).not.toHaveProperty("database_artifact_files")
    expect(graph.result).not.toHaveProperty("database_artifact_files")
    expect(JSON.stringify(graph)).not.toContain("private raw config")
    expect(JSON.stringify(graph)).not.toContain("private schema")
  })

  it("rejects an analysis without an active ID without sending a request", async () => {
    expect(() => analyzeDatabaseGraph(analysis({ analysis_id: null })))
      .toThrow(expect.objectContaining({ status: 422, kind: "invalid_request" }))
    expect(fetchMock).not.toHaveBeenCalled()
  })

  it.each([
    [401, "unauthorized"],
    [404, "missing"],
    [409, "identity_mismatch"],
    [410, "snapshot_expired"],
    [422, "invalid_request"],
    [500, "server"],
    [503, "server"],
  ] as const)("maps HTTP %s to a typed frontend error", async (status, kind) => {
    fetchMock.mockResolvedValue({
      ok: false,
      status,
      json: async () => ({ detail: "Do not forward arbitrary backend detail" }),
    } as Response)

    await expect(analyzeDatabaseGraph(analysis()))
      .rejects.toMatchObject({ status, kind })
    await expect(analyzeDatabaseGraph(analysis()))
      .rejects.not.toThrow("Do not forward arbitrary backend detail")
  })

  it("clears the configured key after an authorization failure", async () => {
    fetchMock.mockResolvedValue({
      ok: false,
      status: 401,
      json: async () => ({ detail: "unauthorized" }),
    } as Response)

    await expect(analyzeDatabaseGraph(analysis())).rejects.toMatchObject({ status: 401 })
    expect(mocks.saveAnalysisAccessKey).toHaveBeenCalledWith("")
  })
})
