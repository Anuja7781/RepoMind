// @vitest-environment jsdom

import { afterEach, describe, expect, it, vi } from "vitest"
import type { RepositoryAnalysis } from "./analysisApi"
import { saveAnalysisAccessKey } from "./analysisAccess"
import { analyzeImpact, ImpactApiError } from "./impactApi"

afterEach(() => {
  vi.unstubAllGlobals()
})

describe("impact API errors", () => {
  it("preserves HTTP 429 and Retry-After for manual retry guidance", async () => {
    saveAnalysisAccessKey("test-access-key")
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(
        new Response(JSON.stringify({ detail: "Rate limit exceeded." }), {
          status: 429,
          headers: { "Retry-After": "4" },
        }),
      ),
    )
    const analysis = {
      analysis_id: "analysis-1",
      name: "repo",
      owner: "example",
      default_branch: "main",
      coverage: { commit_id: "commit-1" },
    } as RepositoryAnalysis

    await expect(analyzeImpact(analysis, "file:src/main.py")).rejects.toMatchObject({
      name: "ImpactApiError",
      status: 429,
      retryAfterMs: 4000,
    } satisfies Partial<ImpactApiError>)
  })
})
