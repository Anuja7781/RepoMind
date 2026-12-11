// @vitest-environment jsdom

import { act } from "react"
import { createRoot, type Root } from "react-dom/client"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import RepositoryMonitoring from "./RepositoryMonitoring"

vi.mock("@/services/dashboardApi", () => ({
  getMonitoring: vi.fn().mockResolvedValue([{
    id: "monitor-1",
    repository_id: "repo-1",
    repository: "octocat/Hello-World",
    enabled: false,
    branch: "master",
    interval_seconds: 3600,
    paused_at: null,
    last_run_at: null,
    next_run_at: null,
    last_error: null,
    retry_count: 0,
    last_result: "completed",
  }]),
  updateMonitoring: vi.fn().mockResolvedValue({}),
  disableMonitoring: vi.fn().mockResolvedValue(undefined),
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

describe("Repository Monitoring", () => {
  it("shows repositories and enables monitoring without navigation", async () => {
    await act(async () => {
      root?.render(<RepositoryMonitoring onAnalyzeRepository={() => {}} repositories={[{
        id: "repo-1",
        provider: "github",
        owner: "octocat",
        name: "Hello-World",
        full_name: "octocat/Hello-World",
        normalized_url: "https://github.com/octocat/Hello-World",
        default_branch: "master",
        metadata: {},
        updated_at: "2026-12-11T10:00:00Z",
      }]} />)
      await Promise.resolve()
    })
    expect(container?.textContent).toContain("octocat/Hello-World")
    expect(container?.textContent).toContain("Schedule Re-analysis")
    expect(container?.textContent).toContain("Resume")
  })

    it("opens the schedule form with a repository and one-hour default", async () => {
      await act(async () => {
        root?.render(<RepositoryMonitoring onAnalyzeRepository={() => {}} repositories={[{
          id: "repo-1",
          provider: "github",
          owner: "octocat",
          name: "Hello-World",
          full_name: "octocat/Hello-World",
          normalized_url: "https://github.com/octocat/Hello-World",
          default_branch: "master",
          metadata: {},
          updated_at: "2026-12-11T10:00:00Z",
        }]} />)
        await Promise.resolve()
      })
      const scheduleButton = Array.from(container?.querySelectorAll("button") ?? [])
        .find(button => button.textContent?.includes("Schedule Re-analysis"))
      await act(async () => {
        scheduleButton?.dispatchEvent(new MouseEvent("click", { bubbles: true }))
        await Promise.resolve()
      })
      expect(container?.textContent).toContain("Monitoring schedule")
      expect(container?.textContent).toContain("octocat/Hello-World")
      expect(container?.textContent).toContain("Every 1 hour")
    })
})
