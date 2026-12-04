import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import type { RepositoryAnalysis } from "./analysisApi"

const mocks = vi.hoisted(() => ({
  getAnalysisAuthorizationHeader: vi.fn(() => "Bearer test-access-key"),
}))

vi.mock("./analysisAccess", () => mocks)

import {
  analyzeArchitectureDrift,
  createArchitectureBaseline,
  suggestArchitecture,
} from "./architectureDriftApi"

const analysis = {
  analysis_id: "analysis-vitalsense",
  owner: "Pragathi-singh",
  name: "VitalSense-ContactLess-Health-Monitoring-System",
  default_branch: "main",
  coverage: {
    branch: "main",
    commit_id: "commit-vitalsense",
  },
} as RepositoryAnalysis

const fetchMock = vi.fn()

beforeEach(() => {
  fetchMock.mockReset()
  fetchMock.mockResolvedValue({
    ok: true,
    json: async () => ({}),
  } as Response)
  vi.stubGlobal("fetch", fetchMock)
})

afterEach(() => {
  vi.unstubAllGlobals()
})

describe("architecture drift API", () => {
  it("uses the active analysis ID and identity for Analyze and Suggest without sending analysis JSON", async () => {
    const controller = new AbortController()
    await Promise.all([
      analyzeArchitectureDrift(analysis, undefined, undefined, controller.signal),
      suggestArchitecture(analysis, controller.signal),
    ])

    expect(fetchMock).toHaveBeenCalledTimes(2)
    expect(fetchMock.mock.calls.map(([url]) => url)).toEqual([
      "/api/architecture-drift/analyze",
      "/api/architecture-drift/suggest",
    ])
    const requests = fetchMock.mock.calls.map(([, init]) => init as RequestInit)
    const bodies = requests.map(request => JSON.parse(String(request.body)))
    const expectedReference = {
      analysis_id: "analysis-vitalsense",
      repository: "Pragathi-singh/VitalSense-ContactLess-Health-Monitoring-System@main",
      branch: "main",
      commit_id: "commit-vitalsense",
    }

    expect(bodies[0]).toMatchObject({
      ...expectedReference,
      baseline_id: null,
      configuration: { coupling_threshold: 6 },
    })
    expect(bodies[1]).toEqual(expectedReference)
    expect(bodies.every(body => !("analysis" in body))).toBe(true)
    expect(requests.map(request => request.signal)).toEqual([
      controller.signal,
      controller.signal,
    ])
    expect(requests.every(request =>
      (request.headers as Record<string, string>).Authorization === "Bearer test-access-key",
    )).toBe(true)
  })

  it("creates a confirmed baseline from the analysis reference", async () => {
    await createArchitectureBaseline(analysis, true)

    const request = fetchMock.mock.calls[0][1] as RequestInit
    const body = JSON.parse(String(request.body))
    expect(body).toMatchObject({
      analysis_id: "analysis-vitalsense",
      repository: "Pragathi-singh/VitalSense-ContactLess-Health-Monitoring-System@main",
      branch: "main",
      commit_id: "commit-vitalsense",
      confirmed: true,
    })
    expect(body.analysis).toBeUndefined()
  })
})
