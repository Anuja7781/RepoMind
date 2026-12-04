// @vitest-environment jsdom

import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import type { RepositoryAnalysis } from "./analysisApi"

const mocks = vi.hoisted(() => ({
  isRepositoryAnalysis: vi.fn(() => true),
  retrieveAnalysisSnapshot: vi.fn(),
}))

vi.mock("./analysisApi", () => mocks)

function makeAnalysis(id: string): RepositoryAnalysis {
  return {
    analysis_id: id,
    normalized_repository_url: "https://github.com/example/vitalsense",
    owner: "example",
    name: "vitalsense",
    default_branch: "main",
    coverage: {
      repository: "example/vitalsense",
      branch: "main",
      commit_id: "commit-vitalsense",
    },
    structure: Array.from({ length: 150 }, (_, index) => ({
      path: `src/module-${index}.py`,
      type: "file",
      size: 1024,
    })),
    source_files: Array.from({ length: 112 }, (_, index) => ({
      path: `src/module-${index}.py`,
      language: "python",
      content: "x".repeat(4_000),
    })),
  } as RepositoryAnalysis
}

let analysisSession: typeof import("./analysisSession")

beforeEach(async () => {
  sessionStorage.clear()
  vi.resetModules()
  mocks.isRepositoryAnalysis.mockReset().mockReturnValue(true)
  mocks.retrieveAnalysisSnapshot.mockReset()
  analysisSession = await import("./analysisSession")
})

afterEach(() => {
  vi.restoreAllMocks()
})

describe("analysis snapshot persistence", () => {
  it("persists only a compact identity reference for a large analysis", () => {
    const analysis = makeAnalysis("vitalsense-analysis")
    const fullPayloadBytes = new TextEncoder().encode(JSON.stringify(analysis)).length

    expect(analysisSession.saveAnalysisContext(analysis)).toBeNull()

    const reference = sessionStorage.getItem("repomind.activeAnalysisReference")
    expect(reference).not.toBeNull()
    expect(new TextEncoder().encode(reference ?? "").length).toBeLessThan(1_000)
    expect(reference).not.toContain("source_files")
    expect(reference).not.toContain("content")
    const savedReference = JSON.parse(reference ?? "null")
    expect(savedReference).toMatchObject({
      analysis_id: "vitalsense-analysis",
      normalized_repository_url: "https://github.com/example/vitalsense",
      owner: "example",
      name: "vitalsense",
      default_branch: "main",
      branch: "main",
      commit_id: "commit-vitalsense",
    })
    expect(fullPayloadBytes).toBeGreaterThan(400_000)
    expect(sessionStorage.getItem("repomind.analysis.vitalsense-analysis")).toBeNull()
  })

  it("restores the active repository snapshot from its backend analysis ID", async () => {
    const analysis = makeAnalysis("vitalsense-analysis")
    analysisSession.saveAnalysisContext(analysis)
    vi.resetModules()
    analysisSession = await import("./analysisSession")
    mocks.retrieveAnalysisSnapshot.mockResolvedValue(analysis)

    const restored = await analysisSession.restoreActiveAnalysis()

    expect(mocks.retrieveAnalysisSnapshot).toHaveBeenCalledWith("vitalsense-analysis")
    expect(restored).toBe(analysis)
    expect(analysisSession.getActiveStoredAnalysis()?.analysis_id).toBe("vitalsense-analysis")
  })

  it("does not restore a snapshot after the active repository changes", async () => {
    const first = makeAnalysis("analysis-a")
    const second = makeAnalysis("analysis-b")
    analysisSession.saveAnalysisContext(first)
    vi.resetModules()
    analysisSession = await import("./analysisSession")
    let resolveSnapshot!: (analysis: RepositoryAnalysis) => void
    mocks.retrieveAnalysisSnapshot.mockReturnValue(new Promise(resolve => {
      resolveSnapshot = resolve
    }))

    const restoration = analysisSession.restoreActiveAnalysis()
    analysisSession.beginAnalysisContext("request-b")
    resolveSnapshot(first)

    await expect(restoration).rejects.toThrow("no longer matches the active repository")
    analysisSession.saveAnalysisContext(second)
    expect(analysisSession.getActiveStoredAnalysis()?.analysis_id).toBe("analysis-b")
  })

  it("rejects a restored snapshot with a different commit", async () => {
    const expected = makeAnalysis("analysis-commit")
    analysisSession.saveAnalysisContext(expected)
    vi.resetModules()
    analysisSession = await import("./analysisSession")
    mocks.retrieveAnalysisSnapshot.mockResolvedValue({
      ...expected,
      coverage: { ...expected.coverage, commit_id: "different-commit" },
    })

    await expect(analysisSession.restoreActiveAnalysis()).rejects.toThrow(
      "no longer matches the active repository, branch, and commit",
    )
  })

  it("reports the actual storage exception without discarding the successful result", () => {
    const analysis = makeAnalysis("analysis-quota")
    const originalSetItem = Storage.prototype.setItem
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(function(
      this: Storage,
      key: string,
      value: string,
    ) {
      if (
        key === "repomind.activeAnalysisReference"
        || key === "repomind.activeAnalysisId"
      ) {
        throw new DOMException("storage quota exceeded", "QuotaExceededError")
      }
      return originalSetItem.call(this, key, value)
    })

    const warning = analysisSession.saveAnalysisContext(analysis)

    expect(warning).toContain("QuotaExceededError")
    expect(warning).toContain("storage quota exceeded")
    expect(analysisSession.getActiveStoredAnalysis()).toBe(analysis)
  })
})
