// @vitest-environment jsdom

import { act } from "react"
import { createRoot, type Root } from "react-dom/client"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import App from "./App"

const mocks = vi.hoisted(() => ({
  getActiveAnalysisReference: vi.fn(),
  getActiveStoredAnalysis: vi.fn(),
  notifyAnalysisContextChanged: vi.fn(),
  restoreActiveAnalysis: vi.fn(),
}))

vi.mock("@/services/analysisSession", () => mocks)
vi.mock("@/services/userApi", () => ({
  restoreSession: vi.fn().mockResolvedValue({
    id: "test-user",
    name: "Test User",
    email: "test@example.com",
  }),
  loadPersistedRepositories: vi.fn().mockResolvedValue([]),
  loadAnalysisHistory: vi.fn().mockResolvedValue([]),
  loginUser: vi.fn(),
  registerUser: vi.fn(),
  logoutUser: vi.fn().mockResolvedValue(undefined),
  getCsrfHeader: vi.fn().mockReturnValue({}),
}))
vi.mock("@/components/sections/Nav", () => ({ default: () => null }))
vi.mock("@/components/sections/Hero", () => ({ default: () => null }))
vi.mock("@/components/sections/Features", () => ({ default: () => null }))
vi.mock("@/components/sections/HowItWorks", () => ({ default: () => null }))
vi.mock("@/components/sections/UseCases", () => ({ default: () => null }))
vi.mock("@/components/sections/Research", () => ({ default: () => null }))
vi.mock("@/components/sections/FinalCTA", () => ({ default: () => null }))
vi.mock("@/components/sections/Footer", () => ({ default: () => null }))
vi.mock("@/components/RepositoryAnalyzer", () => ({
  default: () => <div>Repository Analyzer route</div>,
}))
vi.mock("@/components/features/ImpactAnalysis", () => ({
  default: () => <div>Change Impact Analysis route</div>,
}))
vi.mock("@/components/features/ArchitectureDrift", () => ({
  default: () => <div>Architecture Drift route</div>,
}))

let root: Root | null = null
let container: HTMLDivElement | null = null

async function renderApp(): Promise<void> {
  container = document.createElement("div")
  document.body.append(container)
  root = createRoot(container)
  await act(async () => {
    root?.render(<App />)
    await Promise.resolve()
  })
}

async function clickButton(label: string): Promise<void> {
  const button = Array.from(container?.querySelectorAll("button") ?? [])
    .find(candidate => {
      const text = candidate.textContent?.trim() ?? ""
      return text === label || (text.startsWith(label) && text.includes("Launch →"))
    })
  if (!button) throw new Error(`Could not find button "${label}".`)
  await act(async () => {
    button.dispatchEvent(new MouseEvent("click", { bubbles: true }))
    await Promise.resolve()
  })
}

beforeEach(() => {
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true)
  mocks.getActiveAnalysisReference.mockReset().mockReturnValue(null)
  mocks.getActiveStoredAnalysis.mockReset().mockReturnValue(null)
  mocks.restoreActiveAnalysis.mockReset().mockResolvedValue(null)
  mocks.notifyAnalysisContextChanged.mockReset()
})

afterEach(() => {
  if (root) act(() => root?.unmount())
  root = null
  container?.remove()
  container = null
  vi.unstubAllGlobals()
})

describe("feature navigation", () => {
  it("keeps both feature links visible while repository context is unavailable", async () => {
    mocks.getActiveStoredAnalysis.mockReturnValue(null)
    await renderApp()
    await clickButton("Repository Analyzer")

    expect(document.body.textContent).toContain("Change Impact Analysis")
    expect(document.body.textContent).toContain("Architecture Drift")

    await clickButton("Architecture Drift")
    expect(document.body.textContent).toContain("Repository analysis required")
    await clickButton("Change Impact Analysis")
    expect(document.body.textContent).toContain("Repository analysis required")
  })

  it("opens both existing features and returns to Repository Analyzer with active context", async () => {
    mocks.getActiveAnalysisReference.mockReturnValue({ analysis_id: "active-analysis" })
    mocks.getActiveStoredAnalysis.mockReturnValue({ analysis_id: "active-analysis" })
    await renderApp()
    await clickButton("Change Impact Analysis")
    expect(document.body.textContent).toContain("Change Impact Analysis route")

    await clickButton("Architecture Drift")
    expect(document.body.textContent).toContain("Architecture Drift route")

    await act(async () => {
      root?.unmount()
      root = null
    })
    container?.remove()
    container = null
    await renderApp()
    await clickButton("Architecture Drift")
    expect(document.body.textContent).toContain("Architecture Drift route")

    await clickButton("Repository Analyzer")
    expect(document.body.textContent).toContain("Repository Analyzer route")
    expect(mocks.getActiveStoredAnalysis).toHaveBeenCalled()
  })

  it("uses the active analysis event when the large snapshot is not in page memory", async () => {
    mocks.getActiveAnalysisReference.mockReturnValue(null)
    mocks.getActiveStoredAnalysis.mockReturnValue(null)
    await renderApp()

    await act(async () => {
      window.dispatchEvent(new CustomEvent("repomind-analysis-context-changed", {
        detail: { analysisId: "new-analysis" },
      }))
    })
    await clickButton("Change Impact Analysis")

    expect(document.body.textContent).toContain("Change Impact Analysis route")
  })
})
