import { getAnalysisAuthorizationHeader } from "./analysisAccess"
import { getCsrfHeader } from "./userApi"
import type { ArchitectureAnalysis, RepositoryAnalysis } from "./analysisApi"

export interface ArchitectureDriftRule {
  source_component: string
  target_component: string
  relationship_type: string
  allowed: boolean
  required: boolean
  description: string | null
}

export interface ArchitectureExpected {
  name: string
  description: string | null
  components: ArchitectureAnalysis["components"]
  relationships: ArchitectureAnalysis["relationships"]
  rules: ArchitectureDriftRule[]
}

export interface ArchitectureBaseline extends ArchitectureExpected {
  baseline_id: string
  repository: string
  branch: string | null
  commit_id: string | null
  created_at: string
  version: number
  confirmed: boolean
}

export interface ArchitectureDriftConfiguration {
  coupling_threshold: number
}

export interface ArchitectureDriftFinding {
  id: string
  category: string
  severity: "critical" | "high" | "medium" | "low" | "informational"
  source_component: string
  target_component: string | null
  description: string
  explanation: string
  expected_relationship: string | null
  actual_relationship: string | null
  evidence: string[]
  affected_files: string[]
  recommended_correction: string
  confidence: string
  relationship_type: string | null
  source_file_path: string | null
  target_file_path: string | null
  evidence_status: "available" | "unavailable" | string
}

export interface ArchitectureDriftResult {
  analysis_id: string
  source_analysis_id: string | null
  source_commit_id?: string | null
  repository: string
  drift_score: {
    score: number
    status: string
    formula: string
    severity_counts: Record<string, number>
    explanation: string
    weights: Record<string, number>
    breakdown: Record<string, number>
    critical_count: number
    high_count: number
    limitations: string[]
  }
  violation_count: number
  findings: ArchitectureDriftFinding[]
  actual_architecture: ArchitectureAnalysis
  expected_architecture: ArchitectureExpected
  coverage: {
    ast_coverage_percent: number | null
    analyzed_source_files: number
    ast_analyzed_files: number
    dependency_edges: number
    architecture_components: number
    architecture_relationships: number
    limitations: string[]
  }
  recommendations: string[]
  baseline_id: string | null
}

export interface ArchitectureDriftSuggestion {
  suggested_architecture: ArchitectureExpected
  confirmed: boolean
  ai_assisted: boolean
  ai_status: string
  evidence: string[]
  limitations: string[]
}

function analysisReference(analysis: RepositoryAnalysis) {
  if (!analysis.analysis_id) {
    throw new Error("The active repository analysis has no analysis ID. Run repository analysis again.")
  }
  return {
    analysis_id: analysis.analysis_id,
    repository: `${analysis.owner}/${analysis.name}@${analysis.default_branch}`,
    branch: analysis.coverage?.branch || analysis.default_branch,
    commit_id: analysis.coverage?.commit_id ?? null,
  }
}

async function request<T>(path: string, body: unknown, signal?: AbortSignal): Promise<T> {
  const response = await fetch(`/api/architecture-drift${path}`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      Authorization: getAnalysisAuthorizationHeader(),
      ...getCsrfHeader(),
    },
    body: JSON.stringify(body),
    signal,
  })
  const payload: unknown = await response.json().catch(() => null)
  if (!response.ok) {
    const detail =
      payload && typeof payload === "object" && "detail" in payload
        ? String(payload.detail)
        : "Architecture drift request failed."
    throw new Error(detail)
  }
  return payload as T
}

export function analyzeArchitectureDrift(
  analysis: RepositoryAnalysis,
  baselineId?: string,
  configuration?: ArchitectureDriftConfiguration,
  signal?: AbortSignal,
): Promise<ArchitectureDriftResult> {
  return request("/analyze", {
    ...analysisReference(analysis),
    baseline_id: baselineId ?? null,
    configuration: configuration ?? { coupling_threshold: 6 },
  }, signal)
}

export function suggestArchitecture(
  analysis: RepositoryAnalysis,
  signal?: AbortSignal,
): Promise<ArchitectureDriftSuggestion> {
  return request("/suggest", analysisReference(analysis), signal)
}

export function createArchitectureBaseline(
  analysis: RepositoryAnalysis,
  confirmed: boolean,
  name = "Confirmed architecture baseline",
  signal?: AbortSignal,
): Promise<{ baseline: ArchitectureBaseline }> {
  return request("/baselines", {
    ...analysisReference(analysis),
    confirmed,
    name,
  }, signal)
}

