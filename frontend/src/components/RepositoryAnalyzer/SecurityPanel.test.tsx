// @vitest-environment jsdom

import { act } from "react"
import { createRoot, type Root } from "react-dom/client"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import type { AnalysisCoverage, SecurityAnalysis, SecurityFinding } from "@/services/analysisApi"
import SecurityPanel from "./SecurityPanel"

const coverage: AnalysisCoverage = {
  status: "partially_complete",
  repository: "owner/repository",
  branch: "main",
  commit_id: "abc123",
  analyzed_at: "2026-12-01T10:00:00Z",
  files_discovered: 12,
  eligible_source_files: 10,
  files_retrieved: 9,
  files_analyzed: 9,
  files_security_scanned: 8,
  files_failed: 1,
  files_skipped: 1,
  ast_coverage_percent: 80,
  graph_coverage_percent: 75,
  languages_supported: ["python", "javascript", "typescript"],
  languages_detected: ["python", "rust"],
  methods_used: ["static"],
  rules_version: "1",
  limitations: ["Unsupported languages are not scanned."],
  warnings: [],
}

function finding(index: number, severity: SecurityFinding["severity"] = "medium"): SecurityFinding {
  return {
    id: `finding-${index}`,
    rule: "sql_concat",
    rule_id: "SEC-007",
    severity,
    category: "Injection",
    title: `Potential SQL injection ${index}`,
    file: `src/file-${index}.py`,
    line: index,
    line_end: index,
    column: 1,
    evidence: `cursor.execute(query_${index})`,
    evidence_status: "extracted",
    description: "User-controlled query text reaches an execution sink.",
    impact: "The query may be altered.",
    recommendation: "Use a parameterized query.",
    confidence: "high",
    cwe: "CWE-89",
    owasp: "A03:2021",
    detection_method: "python_ast",
  }
}

const baseAnalysis: SecurityAnalysis = {
  status: "completed",
  summary: "Static heuristic analysis.",
  findings: Array.from({ length: 7 }, (_, index) => finding(index + 1, index === 0 ? "critical" : "medium")),
  total_findings: 7,
  critical_count: 1,
  high_count: 0,
  medium_count: 6,
  low_count: 0,
  informational_count: 0,
  files_scanned: 8,
  files_parse_failed: 0,
  rules_applied: ["sql_concat"],
  rules_triggered: ["sql_concat"],
  files_skipped: 1,
  skipped_reasons: { rust: 1 },
}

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

async function renderPanel(
  analysis: SecurityAnalysis | null = baseAnalysis,
  analysisId = "analysis-1",
  suppliedCoverage: AnalysisCoverage | null = coverage,
) {
  await act(async () => {
    root?.render(<SecurityPanel analysis={analysis} coverage={suppliedCoverage} analysisId={analysisId} />)
  })
}

describe("SecurityPanel", () => {
  it("shows the top five findings and reveals and collapses the rest", async () => {
    await renderPanel()

    expect(container?.querySelectorAll("details.finding-card")).toHaveLength(5)
    expect(container?.textContent).toContain("Potential SQL injection 1")
    expect(container?.textContent).toContain("Potential SQL injection 5")
    expect(container?.textContent).not.toContain("Potential SQL injection 6")
    expect(container?.textContent).toContain("Show more findings (2 remaining)")

    await act(async () => {
      [...(container?.querySelectorAll("button") ?? [])]
        .find(button => button.textContent?.startsWith("Show more findings"))
        ?.dispatchEvent(new MouseEvent("click", { bubbles: true }))
    })
    expect(container?.querySelectorAll("details.finding-card")).toHaveLength(7)
    expect(container?.textContent).toContain("Potential SQL injection 7")

    await act(async () => {
      [...(container?.querySelectorAll("button") ?? [])]
        .find(button => button.textContent === "Show fewer findings")
        ?.dispatchEvent(new MouseEvent("click", { bubbles: true }))
    })
    expect(container?.textContent).not.toContain("Potential SQL injection 6")
  })

  it("derives severity counts from findings and reports coverage separately from security", async () => {
    await renderPanel()

    expect(container?.textContent).toContain("7 potential findings are present in this result.")
    expect(container?.textContent).toContain("Critical findings")
    expect(container?.textContent).toContain("Medium findings")
    expect(container?.textContent).toContain("Security-scanned files")
    expect(container?.textContent).toContain("Eligible repository source files")
    expect(container?.textContent).toContain("Unsupported-language files skipped")
    expect(container?.textContent).toContain("Coverage is partial")
    expect(container?.textContent).toContain("Security score")
    expect(container?.textContent).toContain("3.4 / 10")
  })

  it("uses singular grammar when one potential finding is present", async () => {
    await renderPanel({
      ...baseAnalysis,
      findings: [finding(1)],
    })

    expect(container?.textContent).toContain("1 potential finding is present in this result.")
  })

  it("discloses missing evidence instead of presenting it as extracted source", async () => {
    const analysis: SecurityAnalysis = {
      ...baseAnalysis,
      findings: [{ ...finding(1), evidence: "", evidence_status: "unavailable" }],
    }
    await renderPanel(analysis)

    const card = [...(container?.querySelectorAll("details") ?? [])]
      .find(item => item.textContent?.includes("Potential SQL injection 1"))
    await act(async () => {
      if (card) {
        card.open = true
        card.dispatchEvent(new Event("toggle"))
      }
    })
    expect(card?.textContent).toContain("Source evidence is unavailable")
  })

  it("does not show findings from the previous repository after the active analysis changes", async () => {
    await renderPanel({
      ...baseAnalysis,
      findings: [finding(1)],
    }, "repository-one-analysis")
    expect(container?.textContent).toContain("Potential SQL injection 1")

    await renderPanel({
      ...baseAnalysis,
      findings: [finding(20)],
    }, "repository-two-analysis")
    expect(container?.textContent).not.toContain("Potential SQL injection 1")
    expect(container?.textContent).toContain("Potential SQL injection 20")
  })

  it("calculates the saved 5 high and 26 medium finding scenario", async () => {
    const findings31 = [
      ...Array.from({ length: 5 }, (_, index) => finding(index + 1, "high")),
      ...Array.from({ length: 26 }, (_, index) => finding(index + 6, "medium")),
    ].map(item => ({ ...item, confidence: "medium" as const }))
    await renderPanel(
      {
        ...baseAnalysis,
        findings: findings31,
        total_findings: 31,
        unique_finding_count: 0,
        assessment_coverage: null,
        security_risk_score: 0,
        high_count: 5,
        medium_count: 26,
      },
      "analysis-31",
      { ...coverage, eligible_source_files: 112, files_security_scanned: 110 },
    )
    expect(container?.textContent).toContain("31 unique findings")
    expect(container?.textContent).toContain("1.9 / 10")
    expect(container?.textContent).toContain("98% source coverage")
  })

  it("does not imply safety when no supported files were scanned", async () => {
    await renderPanel({
      ...baseAnalysis,
      status: "no_eligible_files",
      findings: [],
      total_findings: 0,
      files_scanned: 0,
      files_skipped: 2,
    })

    expect(container?.textContent).toContain("No supported source files were scanned")
    expect(container?.textContent).toContain("No security conclusion can be drawn")
    expect(container?.textContent).not.toContain("repository is secure without qualification")
  })
})
