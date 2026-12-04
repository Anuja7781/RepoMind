// @vitest-environment jsdom

import { beforeEach, describe, expect, it } from "vitest"
import {
  getAnalysisAuthorizationHeader,
  getStoredAnalysisAccessKey,
  saveAnalysisAccessKey,
} from "./analysisAccess"

describe("analysis access UI separation", () => {
  beforeEach(() => {
    sessionStorage.clear()
  })

  it("does not persist or return an analysis access key in the browser", () => {
    saveAnalysisAccessKey("test-access-key")

    expect(sessionStorage.getItem("repomind.analysisAccessKey")).toBeNull()
    expect(getStoredAnalysisAccessKey()).toBe("")
    expect(getAnalysisAuthorizationHeader()).toBe("")
  })
})
