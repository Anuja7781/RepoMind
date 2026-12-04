// @vitest-environment jsdom

import { act } from "react"
import { createRoot, type Root } from "react-dom/client"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import type { BugRiskSummary } from "@/services/analysisApi"
import { BugPredictionTab } from "./index"

const bugRisk: BugRiskSummary = {
  status: "completed",
  total_files_analyzed: 7,
  files_analyzed: 7,
  signals_used: [],
  high_risk_count: 3,
  medium_risk_count: 2,
  low_risk_count: 2,
  critical_count: 1,
  findings: [96, 88, 78, 68, 52, 31, 12].map((score, index) => ({
    path: `src/risk_${index + 1}.py`,
    score,
    level: score >= 80 ? "high" : score >= 60 ? "medium" : "low",
    factors: [`factor-${index + 1}`],
    explanation: `Evidence for file ${index + 1}`,
    confidence: "medium",
    evidence: { ast_complexity: score, dependency_count: index },
  })),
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

async function renderRiskTab() {
  container = document.createElement("div")
  document.body.append(container)
  root = createRoot(container)
  await act(async () => {
    root?.render(<BugPredictionTab bugRisk={bugRisk} />)
  })
}

describe("BugPredictionTab", () => {
  it("shows only the five highest-scoring files initially and reveals then collapses the remaining results", async () => {
    await renderRiskTab()

    expect(container?.querySelectorAll("details")).toHaveLength(5)
    expect(container?.textContent).toContain("src/risk_1.py")
    expect(container?.textContent).toContain("src/risk_5.py")
    expect(container?.textContent).not.toContain("src/risk_6.py")
    expect(container?.textContent).toContain("Show more files (2 remaining)")

    await act(async () => {
      [...(container?.querySelectorAll("button") ?? [])].find(button => button.textContent?.startsWith("Show more files"))?.dispatchEvent(
        new MouseEvent("click", { bubbles: true }),
      )
    })
    expect(container?.querySelectorAll("details")).toHaveLength(7)
    expect(container?.textContent).toContain("src/risk_7.py")

    await act(async () => {
      [...(container?.querySelectorAll("button") ?? [])].find(button => button.textContent === "Show top five files")?.dispatchEvent(
        new MouseEvent("click", { bubbles: true }),
      )
    })
    expect(container?.querySelectorAll("details")).toHaveLength(5)
  })

  it("searches findings outside the initial top five", async () => {
    await renderRiskTab()

    await act(async () => {
      const input = container?.querySelector<HTMLInputElement>('input[placeholder="Search file, symbol or factor"]')
      if (input) {
        const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")?.set
        setter?.call(input, "risk_7.py")
        input.dispatchEvent(new Event("input", { bubbles: true }))
      }
    })

    expect(container?.querySelectorAll("details")).toHaveLength(1)
    expect(container?.textContent).toContain("src/risk_7.py")
    expect(container?.textContent).toContain("Showing all 1 matching files from the full result set.")
  })
})
