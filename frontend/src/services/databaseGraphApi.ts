import { getAnalysisAuthorizationHeader, saveAnalysisAccessKey } from "./analysisAccess"
import { getCsrfHeader } from "./userApi"
import type { RepositoryAnalysis } from "./analysisApi"

export interface DatabaseEvidence {
  evidence_type: string
  detection_method: string
  source_file: string
  line_start: number | null
  line_end: number | null
  excerpt: string | null
  declared: boolean
  confidence: string
}

export interface DatabaseNode {
  id: string
  label: string
  node_type: string
  technology: string
  database_name: string | null
  instance_name: string | null
  schema_name: string | null
  properties: Record<string, unknown>
  data_type: string | null
  required: boolean | null
  is_primary_key: boolean
  is_partition_key: boolean
  is_clustering_key: boolean
  is_unique: boolean
  evidence_status: string
  evidence: DatabaseEvidence[]
}

export interface DatabaseEdge {
  id: string
  source: string
  target: string
  relationship_type: string
  technology: string
  cardinality: string | null
  properties: Record<string, unknown>
  evidence_status: string
  evidence: DatabaseEvidence[]
}

export interface DatabaseCapability {
  technology: string
  category: string
  support_level: string
  supported_artifacts: string[]
  extracted: string[]
  limitations: string[]
}

export interface DatabaseConflict {
  kind: string
  name: string
  description: string
  source_files: string[]
  confidence: string
}

export interface DatabaseUnresolvedReference {
  kind: string
  name: string
  source_file: string
  line_start: number | null
  reason: string
  confidence: string
}

export interface DatabaseCoverage {
  status: string
  files_discovered: number
  artifacts_analyzed: number
  artifacts_parse_failed: number
  technologies_detected: string[]
  per_technology: Record<string, Record<string, unknown>>
  languages_detected: string[]
  detectors_applied: string[]
  unsupported_patterns: string[]
  unresolved_references: number
  conflicts: number
  limitations: string[]
}

export interface DatabaseGraphResult {
  database_graph_version: string
  source_analysis_id: string | null
  source_commit_id: string | null
  repository: string
  branch: string
  graph: {
    nodes: DatabaseNode[]
    edges: DatabaseEdge[]
  }
  capabilities: DatabaseCapability[]
  conflicts: DatabaseConflict[]
  unresolved_references: DatabaseUnresolvedReference[]
  coverage: DatabaseCoverage
}

export interface DatabaseGraphApiResponse {
  database_graph_id: string
  result: DatabaseGraphResult
}

export interface DatabaseGraphRequest {
  analysis_id: string
  repository: string
  branch: string
  commit_sha: string | null
}

export type DatabaseGraphApiErrorKind =
  | "unauthorized"
  | "missing"
  | "identity_mismatch"
  | "snapshot_expired"
  | "invalid_request"
  | "server"
  | "other"

export class DatabaseGraphApiError extends Error {
  constructor(
    message: string,
    readonly status: number,
    readonly kind: DatabaseGraphApiErrorKind,
  ) {
    super(message)
    this.name = "DatabaseGraphApiError"
  }
}

export function databaseGraphRequestFromAnalysis(
  analysis: RepositoryAnalysis,
): DatabaseGraphRequest {
  if (!analysis.analysis_id) {
    throw new DatabaseGraphApiError(
      "The active analysis has no analysis ID. Run repository analysis again.",
      422,
      "invalid_request",
    )
  }
  const branch = analysis.coverage?.branch || analysis.default_branch
  if (!branch?.trim()) {
    throw new DatabaseGraphApiError(
      "The active analysis has no branch identity. Run repository analysis again.",
      422,
      "invalid_request",
    )
  }
  return {
    analysis_id: analysis.analysis_id,
    repository: `${analysis.owner}/${analysis.name}`,
    branch,
    commit_sha: analysis.coverage?.commit_id ?? null,
  }
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value)
}

function isStringArray(value: unknown): value is string[] {
  return Array.isArray(value) && value.every(item => typeof item === "string")
}

function isDatabaseCoverage(value: unknown): value is DatabaseCoverage {
  if (!isRecord(value) || !isRecord(value.per_technology)) return false
  return (
    typeof value.status === "string"
    && typeof value.files_discovered === "number"
    && typeof value.artifacts_analyzed === "number"
    && typeof value.artifacts_parse_failed === "number"
    && isStringArray(value.technologies_detected)
    && Object.values(value.per_technology).every(isRecord)
    && isStringArray(value.languages_detected)
    && isStringArray(value.detectors_applied)
    && isStringArray(value.unsupported_patterns)
    && typeof value.unresolved_references === "number"
    && typeof value.conflicts === "number"
    && isStringArray(value.limitations)
  )
}

function errorForStatus(status: number): DatabaseGraphApiError {
  if (status === 401) {
    saveAnalysisAccessKey("")
    return new DatabaseGraphApiError(
      "Database Graph access was denied. Check the RepoMind backend access key and retry.",
      status,
      "unauthorized",
    )
  }
  if (status === 404) {
    return new DatabaseGraphApiError(
      "The analysis snapshot or Database Graph result was not found. Run repository analysis again.",
      status,
      "missing",
    )
  }
  if (status === 409) {
    return new DatabaseGraphApiError(
      "The active repository, branch, or commit no longer matches this analysis. Run repository analysis again.",
      status,
      "identity_mismatch",
    )
  }
  if (status === 410) {
    return new DatabaseGraphApiError(
      "The repository analysis snapshot has expired. Run repository analysis again.",
      status,
      "snapshot_expired",
    )
  }
  if (status === 422) {
    return new DatabaseGraphApiError(
      "The Database Graph request was invalid. Run repository analysis again and retry.",
      status,
      "invalid_request",
    )
  }
  if (status === 500 || status === 503 || status >= 500) {
    return new DatabaseGraphApiError(
      "Database Graph is temporarily unavailable. Retry in a moment.",
      status,
      "server",
    )
  }
  return new DatabaseGraphApiError(
    "The Database Graph request could not be completed.",
    status,
    "other",
  )
}

async function requestDatabaseGraph(
  path: string,
  method: "GET" | "POST",
  body?: DatabaseGraphRequest,
  signal?: AbortSignal,
): Promise<DatabaseGraphApiResponse> {
  let response: Response
  try {
    response = await fetch(`/api/database-graph${path}`, {
      method,
      headers: {
        Authorization: getAnalysisAuthorizationHeader(),
        ...getCsrfHeader(),
        ...(body ? { "Content-Type": "application/json" } : {}),
      },
      ...(body ? { body: JSON.stringify(body) } : {}),
      cache: "no-store",
      signal,
    })
  } catch (error) {
    if (error instanceof DOMException && error.name === "AbortError") throw error
    throw new Error("The RepoMind backend could not be reached. Check the backend connection and retry.")
  }

  const payload: unknown = await response.json().catch(() => null)
  if (!response.ok) throw errorForStatus(response.status)
  if (
    !isRecord(payload)
    || typeof payload.database_graph_id !== "string"
  ) {
    throw new DatabaseGraphApiError(
      "The backend returned an unexpected Database Graph response.",
      response.status,
      "other",
    )
  }
  const result = payload.result
  const graph = isRecord(result) ? result.graph : null
  const repository = isRecord(result) ? result.repository : null
  const branch = isRecord(result) ? result.branch : null
  const coverage = isRecord(result) ? result.coverage : null
  const capabilities = isRecord(result) ? result.capabilities : null
  const conflicts = isRecord(result) ? result.conflicts : null
  const unresolvedReferences = isRecord(result) ? result.unresolved_references : null
  if (
    !isRecord(result)
    || !isRecord(graph)
    || !Array.isArray(graph.nodes)
    || !Array.isArray(graph.edges)
    || !isDatabaseCoverage(coverage)
    || typeof repository !== "string"
    || typeof branch !== "string"
    || !Array.isArray(capabilities)
    || !Array.isArray(conflicts)
    || !Array.isArray(unresolvedReferences)
  ) {
    throw new DatabaseGraphApiError(
      "The backend returned an unexpected Database Graph response.",
      response.status,
      "other",
    )
  }
  return {
    database_graph_id: payload.database_graph_id,
    result: {
      database_graph_version: typeof result.database_graph_version === "string"
        ? result.database_graph_version
        : "database-graph-1",
      source_analysis_id: typeof result.source_analysis_id === "string" ? result.source_analysis_id : null,
      source_commit_id: typeof result.source_commit_id === "string" ? result.source_commit_id : null,
      repository,
      branch,
      graph: {
        nodes: graph.nodes as DatabaseNode[],
        edges: graph.edges as DatabaseEdge[],
      },
      capabilities: capabilities as DatabaseCapability[],
      conflicts: conflicts as DatabaseConflict[],
      unresolved_references: unresolvedReferences as DatabaseUnresolvedReference[],
      coverage,
    },
  }
}

export function analyzeDatabaseGraph(
  analysis: RepositoryAnalysis,
  signal?: AbortSignal,
): Promise<DatabaseGraphApiResponse> {
  const request = databaseGraphRequestFromAnalysis(analysis)
  return requestDatabaseGraph("/analyze", "POST", request, signal)
}

export function retrieveDatabaseGraph(
  databaseGraphId: string,
  signal?: AbortSignal,
): Promise<DatabaseGraphApiResponse> {
  if (!databaseGraphId || databaseGraphId.length > 100) {
    throw new DatabaseGraphApiError(
      "The Database Graph result ID is invalid.",
      422,
      "invalid_request",
    )
  }
  return requestDatabaseGraph(`/${encodeURIComponent(databaseGraphId)}`, "GET", undefined, signal)
}
