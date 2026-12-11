import type { RepositoryAnalysis } from "./analysisApi"
import type { AIAnalysisOutput } from "./aiApi"
import {
  getAnalysisAuthorizationHeader,
  saveAnalysisAccessKey,
} from "./analysisAccess"
import { getActiveStoredAnalysis } from "./analysisSession"
import { getCsrfHeader } from "./userApi"

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value)
}

function matchesAnalysis(
  candidate: RepositoryAnalysis | null,
  expected: RepositoryAnalysis,
): boolean {
  return Boolean(
    candidate
    && candidate.analysis_id === expected.analysis_id
    && `${candidate.owner}/${candidate.name}`.toLocaleLowerCase()
      === `${expected.owner}/${expected.name}`.toLocaleLowerCase()
    && candidate.coverage?.branch === expected.coverage?.branch
    && candidate.coverage?.commit_id === expected.coverage?.commit_id,
  )
}

function validateDependentResult(
  name: string,
  value: unknown,
  repository: RepositoryAnalysis,
): Record<string, unknown> | null {
  if (value === null) return null
  if (!isRecord(value)) {
    throw new Error(`${name} is not a valid result for this analysis.`)
  }
  const expectedRepository = `${repository.owner}/${repository.name}`.toLocaleLowerCase()
  const expectedBranch = repository.coverage?.branch
  const identity = typeof value.repository === "string"
    ? value.repository.split("@")
    : []
  if (
    value.source_analysis_id !== repository.analysis_id
    || !("source_commit_id" in value)
    || value.source_commit_id !== (repository.coverage?.commit_id ?? null)
    || identity.length !== 2
    || identity[0].toLocaleLowerCase() !== expectedRepository
    || identity[1] !== expectedBranch
  ) {
    throw new Error(`${name} does not match the active repository, branch, commit, and analysis.`)
  }
  if (name === "Change Impact" && (
    typeof value.impact_id !== "string"
    || !value.impact_id
    || typeof value.created_at !== "string"
    || !value.created_at
  )) {
    throw new Error("Change Impact is missing its run ID or timestamp.")
  }
  if (name === "Architecture Drift" && (
    typeof value.analysis_id !== "string"
    || !value.analysis_id
  )) {
    throw new Error("Architecture Drift is missing its run ID.")
  }
  return value
}

export async function downloadAnalysisReport(
  repository: RepositoryAnalysis,
  aiResult: AIAnalysisOutput | null,
  architectureDrift: unknown | null = null,
  changeImpact: unknown | null = null,
): Promise<void> {
  const expectedRepository = `${repository.owner}/${repository.name}`
  const expectedUrl = `https://github.com/${expectedRepository}`
  const activeAnalysis = getActiveStoredAnalysis()
  if (
    !repository.analysis_id
    || repository.normalized_repository_url?.toLocaleLowerCase() !== expectedUrl.toLocaleLowerCase()
    || repository.coverage?.repository?.toLocaleLowerCase() !== expectedRepository.toLocaleLowerCase()
    || !repository.coverage?.branch
    || !matchesAnalysis(activeAnalysis, repository)
  ) {
    throw new Error("The active repository analysis changed or has incomplete provenance.")
  }
  const validatedDrift = validateDependentResult(
    "Architecture Drift",
    architectureDrift,
    repository,
  )
  const validatedImpact = validateDependentResult(
    "Change Impact",
    changeImpact,
    repository,
  )
  const contextualAiResult = aiResult?.status === "completed"
    ? {
        ...aiResult,
        source_analysis_id: repository.analysis_id,
        source_commit_id: repository.coverage.commit_id ?? null,
        repository: expectedRepository,
        branch: repository.coverage.branch,
      }
    : aiResult ?? { status: "unavailable" }

  const authorization = getAnalysisAuthorizationHeader()
  const response = await fetch("/api/report/pdf", {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      Authorization: authorization,
      ...getCsrfHeader(),
    },
    body: JSON.stringify({
      analysis: repository,
      ai_result: contextualAiResult,
      architecture_drift: validatedDrift,
      change_impact: validatedImpact,
    }),
  })
  if (response.status === 401) {
    saveAnalysisAccessKey("")
    throw new Error("The backend rejected the access key. Update it and retry.")
  }
  if (!response.ok) {
    let message = "Report generation failed."
    try {
      const payload: unknown = await response.json()
      if (isRecord(payload) && typeof payload.detail === "string") {
        message = payload.detail
      }
    } catch (error) {
      if (!(error instanceof SyntaxError)) throw error
    }
    throw new Error(message)
  }
  if (!response.headers.get("content-type")?.includes("application/pdf")) {
    throw new Error("The report service did not return a PDF.")
  }
  if (!matchesAnalysis(getActiveStoredAnalysis(), repository)) {
    throw new Error("The active analysis changed while the report was being generated.")
  }
  const blob = await response.blob()
  const url = URL.createObjectURL(blob)
  const anchor = document.createElement("a")
  anchor.href = url
  anchor.download = `RepoMind_${repository.owner}_${repository.name}_Analysis_Report.pdf`
  document.body.appendChild(anchor)
  anchor.click()
  anchor.remove()
  window.setTimeout(() => URL.revokeObjectURL(url), 1000)
}