import {
  getAnalysisAuthorizationHeader,
  saveAnalysisAccessKey,
} from "./analysisAccess"
import { getCsrfHeader } from "./userApi"

export interface AnalyzeRequest {
  repository_url: string
}

export interface RepositoryStructureItem {
  path: string
  type: string
  size: number | null
}

export interface SourceFile {
  path: string
  language: string
  content: string
}

export interface FunctionAnalysis {
  name: string
  path: string
  line_number: number
  parameters: string[]
}

export interface ClassAnalysis {
  name: string
  path: string
  line_number: number
  methods: FunctionAnalysis[]
}

export interface ASTAnalysis {
  path: string
  language: string
  imports: string[]
  classes: string[]
  functions: string[]
  function_details: FunctionAnalysis[]
  class_details: ClassAnalysis[]
}

export interface DependencyAnalysis {
  source_file: string
  target_module: string
}

export interface GraphNode {
  id: string
  label: string
  node_type: string
}

export interface GraphEdge {
  source: string
  target: string
  relationship: string
}

export interface DependencyGraph {
  nodes: GraphNode[]
  edges: GraphEdge[]
}

export interface EntityGraph {
  nodes: GraphNode[]
  edges: GraphEdge[]
}

export interface ArchitectureComponent {
  id?: string | null
  name: string
  component_type: string
  files: string[]
  source_file_count: number
  representative_path: string | null
  confidence: string
  evidence?: string[]
}

export interface ArchitectureRelationship {
  source?: string | null
  target?: string | null
  source_component: string
  target_component: string
  relationship_type: string
  label: string
  evidence_count: number
  evidence: DependencyAnalysis[]
  confidence: string
  supporting_files: string[]
}

export interface ArchitectureAnalysis {
  components: ArchitectureComponent[]
  relationships: ArchitectureRelationship[]
  architecture_pattern: string
  confidence: string
  entry_point: string | null
  primary_language: string | null
  description: string
  evidence: string[]
  architecture_basis: string
  documentation_available: boolean
}

export interface RepositoryAnalysis {
  analysis_id?: string | null
  normalized_repository_url?: string | null
  name: string
  owner: string
  description: string | null
  default_branch: string
  stars: number
  forks: number
  repository_size: number
  languages: Record<string, number>
  structure: RepositoryStructureItem[]
  source_files: SourceFile[]
  runtime_config_files?: SourceFile[]
  ast_analysis: ASTAnalysis[]
  dependency_analysis: DependencyAnalysis[]
  dependency_graph: DependencyGraph
  entity_graph: EntityGraph
  architecture_analysis: ArchitectureAnalysis
  security_analysis: SecurityAnalysis
  metrics: MetricsAnalysis | null
  documentation_analysis: DocumentationAnalysis | null
  bug_risk_analysis: BugRiskSummary
  tree_item_count: number
  source_files_count: number
  ast_files_count: number
  source_files_skipped: number
  source_skip_reasons: Record<string, number>
  analysis_warnings: string[]
  coverage?: AnalysisCoverage
}

export interface AnalysisCoverage {
  status: "complete" | "partially_complete" | "incomplete" | "failed" | string
  repository: string | null
  branch: string | null
  commit_id: string | null
  analyzed_at: string | null
  files_discovered: number
  eligible_source_files: number
  files_retrieved: number
  files_analyzed: number
  files_processed?: number
  files_ast_parsed?: number
  files_ast_parse_failed?: number
  files_security_scanned?: number
  files_bug_risk_analyzed?: number
  files_dependency_graph_included?: number
  files_failed: number
  files_skipped: number
  files_excluded?: number
  files_retrieval_failed?: number
  files_parse_failed?: number
  ast_coverage_percent: number | null
  graph_coverage_percent: number | null
  languages_supported: string[]
  languages_detected: string[]
  methods_used: string[]
  rules_version: string
  limitations: string[]
  warnings: string[]
}

export interface SecurityFinding {
  id: string
  rule: string
  severity: "critical" | "high" | "medium" | "low" | "informational"
  category: string
  title: string
  file: string
  line: number | null
  line_end?: number | null
  column?: number | null
  evidence: string
  evidence_status?: string
  description: string
  impact?: string | null
  recommendation: string
  confidence: "high" | "medium" | "low"
  rule_id?: string | null
  cwe?: string | null
  owasp?: string | null
  detection_method?: string
  false_positive_cases?: string[]
  rule_name?: string | null
  rule_description?: string | null
  rule_version?: string | null
  asvs?: string | null
  cwe_description?: string | null
  owasp_name?: string | null
  status_label?: "confirmed" | "potential" | "informational"
  untrusted_source?: string | null
  vulnerable_sink?: string | null
  vulnerability_path?: string[]
  severity_rationale?: string | null
  confidence_score?: number
  confidence_rationale?: string | null
  repo_risk_score?: number
  repo_risk_factors?: Record<string, number>
  corrected_code?: string | null
  references?: string[]
  cvss?: Record<string, unknown> | null
  advisory?: Record<string, unknown> | null
  fingerprint?: string | null
  finding_group_id?: string | null
}

export interface SecurityAnalysis {
  status: "completed" | "no_eligible_files" | "unavailable" | "failed" | string
  summary: string
  findings: SecurityFinding[]
  total_findings: number
  critical_count: number
  high_count: number
  medium_count: number
  low_count: number
  informational_count?: number
  files_scanned: number
  files_parse_failed?: number
  rules_applied: string[]
  rules_triggered: string[]
  files_skipped: number
  skipped_reasons: Record<string, number>
  limitations?: string[]
  rule_catalog_version?: string
  security_risk_score?: number
  security_risk_formula?: string
  security_risk_factors?: Record<string, number>
  scan_duration_seconds?: number | null
  unique_finding_count?: number
  assessment_coverage?: number | null
  consolidated_recommendations?: Array<{ rule_id: string; title: string; recommendation: string; locations: string[]; finding_count: number }>
}

export interface MetricsAnalysis {
  total_repository_items: number
  source_files: number
  ast_analyzed_files: number
  dependency_edges: number
  entity_nodes: number
  entity_relationships: number
  architecture_components: number
  architecture_relationships: number
  language_file_counts: Record<string, number>
  file_type_counts: Record<string, number>
  directory_count: number
  total_functions: number
  total_classes: number
  total_methods: number
  total_imports: number
  ast_coverage_percent: number | null
  dependency_density: number | null
  average_entity_degree: number | null
  architecture_connectivity: number | null
  stars: number
  forks: number
  repository_size: number
  default_branch: string
  owner: string
  name: string
}

export interface DocumentationSection {
  total: number
  documented: number
  coverage: number | null
}

export interface DocumentationAnalysis {
  source_files: number
  ast_files: number
  ast_coverage_percent: number | null
  readme: { exists: boolean; lines: number | null; word_count: number | null }
  documentation_files: number
  functions: DocumentationSection
  classes: DocumentationSection
  methods: DocumentationSection
  todo_count: number
  fixme_count: number
  source_comment_lines: number
}

export interface BugRiskFinding {
  path: string
  score: number
  level: "low" | "medium" | "high" | "critical"
  factors: string[]
  explanation: string
  confidence: string
  evidence: Record<string, unknown>
  line?: number | null
  symbol?: string | null
}

export interface BugRiskSummary {
  status: "completed" | "no_eligible_files" | "unavailable" | "failed" | string
  total_files_analyzed: number
  files_analyzed: number
  signals_used: string[]
  high_risk_count: number
  medium_risk_count: number
  low_risk_count: number
  critical_count: number
  findings: BugRiskFinding[]
  methodology?: string
  formula?: string
}

export function normalizeSecurityFindingSet(
  findings: SecurityFinding[] | null | undefined,
): SecurityFinding[] {
  const unique = new Map<string, SecurityFinding>()
  for (const finding of findings || []) {
    const ruleId = finding.rule_id || finding.rule
    const file = (finding.file || "").replace(/\\/g, "/").toLowerCase()
    const line = finding.line ?? 0
    const evidence = (finding.evidence || "").replace(/\s+/g, " ").trim().toLowerCase()
    const fingerprint = finding.fingerprint
      || `${ruleId}|${file}|${line}|${evidence}`
    unique.set(fingerprint, finding)
  }
  return [...unique.values()]
}

export function calculateSecurityPosture(
  findings: SecurityFinding[] | null | undefined,
  coverageFraction: number | null,
): number | null {
  if (coverageFraction == null) return null
  const weights: Record<string, number> = {
    critical: 10,
    high: 7,
    medium: 4,
    low: 1,
    informational: 0,
  }
  const confidence: Record<string, number> = {
    high: 1,
    confirmed: 1,
    medium: 0.75,
    low: 0.45,
  }
  const unique = normalizeSecurityFindingSet(findings)
  let risk = 0
  for (const finding of unique) {
    risk += (weights[finding.severity] ?? 0)
      * (confidence[finding.confidence?.toLowerCase()] ?? 0.75)
  }
  const coverage = Math.max(0, Math.min(1, coverageFraction))
  return Math.round(10 * coverage * (1 / (1 + risk / 25)) * 10) / 10
}

export function getSecurityPresentation(
  analysis: SecurityAnalysis,
  coverage?: AnalysisCoverage | null,
): {
  findings: SecurityFinding[]
  uniqueCount: number
  coverageFraction: number | null
  posture: number | null
} {
  const findings = normalizeSecurityFindingSet(analysis.findings)
  let coverageFraction: number | null =
    typeof analysis.assessment_coverage === "number"
      ? Math.max(0, Math.min(1, analysis.assessment_coverage))
      : null
  if (coverageFraction == null && coverage) {
    const scanned = coverage.files_security_scanned ?? analysis.files_scanned
    const eligible = coverage.eligible_source_files
    if (typeof scanned === "number" && typeof eligible === "number" && eligible > 0) {
      coverageFraction = Math.max(0, Math.min(1, scanned / eligible))
    } else if (typeof scanned === "number" && scanned > 0) {
      coverageFraction = 1
    }
  }
  let posture: number | null =
    typeof analysis.security_risk_score === "number"
      && analysis.security_risk_score > 0
      ? analysis.security_risk_score
      : null
  if (posture == null && (findings.length > 0 || analysis.status === "completed")) {
    posture = calculateSecurityPosture(findings, coverageFraction)
  }
  if (findings.length === 0 && analysis.status === "completed" && coverageFraction != null) {
    posture = 10
  }
  return {
    findings,
    uniqueCount: findings.length,
    coverageFraction,
    posture,
  }
}

export class AnalysisApiError extends Error {
  constructor(message: string, readonly status: number) {
    super(message)
    this.name = 'AnalysisApiError'
  }
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value)
}

export function isRepositoryAnalysis(value: unknown): value is RepositoryAnalysis {
  if (!(
    isRecord(value) &&
    typeof value.analysis_id === "string" &&
    value.analysis_id.length > 0 &&
    typeof value.normalized_repository_url === "string" &&
    typeof value.name === "string" &&
    typeof value.owner === "string" &&
    typeof value.default_branch === "string" &&
    isRecord(value.coverage) &&
    isRecord(value.languages) &&
    Array.isArray(value.structure) &&
    Array.isArray(value.source_files) &&
    Array.isArray(value.analysis_warnings) &&
    Array.isArray(value.ast_analysis) &&
    Array.isArray(value.dependency_analysis) &&
    isRecord(value.dependency_graph) &&
    isRecord(value.entity_graph) &&
    isRecord(value.architecture_analysis) &&
    isRecord(value.security_analysis) &&
    isRecord(value.bug_risk_analysis)
  )) return false

  const expectedPath = `${value.owner}/${value.name}`.toLocaleLowerCase()
  return (
    value.normalized_repository_url.toLocaleLowerCase()
      === `https://github.com/${value.owner}/${value.name}`.toLocaleLowerCase()
    && typeof value.coverage.repository === "string"
    && value.coverage.repository.toLocaleLowerCase() === expectedPath
    && value.coverage.branch === value.default_branch
  )
}

function normalizeRepositoryUrl(repositoryUrl: string): {
  url: string
  owner: string
  name: string
} | null {
  const match = /^https:\/\/github\.com\/([A-Za-z0-9-]+)\/([A-Za-z0-9_.-]+)\/?$/.exec(repositoryUrl.trim())
  if (!match) return null
  return {
    url: `https://github.com/${match[1]}/${match[2]}`,
    owner: match[1],
    name: match[2],
  }
}

function matchesRequestedRepository(
  repository: RepositoryAnalysis,
  requested: { url: string; owner: string; name: string },
): boolean {
  const path = `${repository.owner}/${repository.name}`.toLocaleLowerCase()
  const expectedPath = `${requested.owner}/${requested.name}`.toLocaleLowerCase()
  const coverage = repository.coverage
  return (
    path === expectedPath
    && repository.normalized_repository_url?.toLocaleLowerCase() === requested.url.toLocaleLowerCase()
    && coverage?.repository?.toLocaleLowerCase() === path
    && coverage?.branch === repository.default_branch
  )
}

function getDetailMessage(detail: unknown): string | null {
  if (typeof detail === 'string') return detail
  if (!Array.isArray(detail)) return null

  const messages = detail.map(item => {
    if (typeof item === 'string') return item
    if (item && typeof item === 'object' && 'msg' in item && typeof item.msg === 'string') return item.msg
    return null
  }).filter((message): message is string => Boolean(message))

  return messages.length > 0 ? messages.join(' ') : null
}

export async function retrieveTransferredAnalysis(resultId: string, signal?: AbortSignal): Promise<RepositoryAnalysis> {
  if (!/^[A-Za-z0-9_-]{43}$/.test(resultId)) {
    throw new AnalysisApiError("The dashboard result reference is missing or invalid.", 422)
  }

  const authorization = getAnalysisAuthorizationHeader()
  let response: Response
  try {
    response = await fetch("/api/analysis-results/retrieve", {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        Authorization: authorization,
        ...getCsrfHeader(),
      },
      signal,
      body: JSON.stringify({ result_id: resultId }),
    })
  } catch {
    throw new Error("The RepoMind backend could not be reached. Check the backend connection and reload the dashboard.")
  }

  const payload: unknown = await response.json().catch(() => null)
  if (!response.ok) {
    if (response.status === 401) {
      saveAnalysisAccessKey("")
      throw new AnalysisApiError(
        "The backend rejected the access key. Update it and retry.",
        response.status,
      )
    }
    const detail = isRecord(payload) ? getDetailMessage(payload.detail) : null
    if (response.status === 404) {
      throw new AnalysisApiError(
        "This dashboard analysis link is invalid or has expired. Analyze the repository again to create a fresh link.",
        response.status,
      )
    }
    if (response.status === 422) {
      throw new AnalysisApiError("The dashboard result reference is invalid.", response.status)
    }
    if (response.status >= 500) {
      throw new AnalysisApiError(detail ?? "The backend could not retrieve this analysis and may be unavailable. Check the backend connection and try again.", response.status)
    }
    throw new AnalysisApiError(detail ?? "The transferred repository analysis could not be retrieved.", response.status)
  }
  if (!isRepositoryAnalysis(payload)) {
    throw new AnalysisApiError("The backend returned an unexpected analysis response.", response.status)
  }
  return payload
}

export async function retrieveAnalysisSnapshot(
  analysisId: string,
  signal?: AbortSignal,
): Promise<RepositoryAnalysis> {
  if (!analysisId || analysisId.length > 200) {
    throw new AnalysisApiError("The saved analysis reference is invalid.", 422)
  }

  let response: Response
  try {
    response = await fetch(
      `/api/analysis-snapshots/${encodeURIComponent(analysisId)}`,
      {
        method: "GET",
        headers: {
          Authorization: getAnalysisAuthorizationHeader(),
          ...getCsrfHeader(),
        },
        cache: "no-store",
        signal,
      },
    )
  } catch {
    throw new Error("The RepoMind backend could not be reached while restoring the saved analysis.")
  }

  const payload: unknown = await response.json().catch(() => null)
  if (!response.ok) {
    const detail = isRecord(payload) ? getDetailMessage(payload.detail) : null
    if (response.status === 401) {
      saveAnalysisAccessKey("")
      throw new AnalysisApiError("The backend rejected the access key. Update it and retry.", response.status)
    }
    if (response.status === 404) {
      throw new AnalysisApiError(
        detail ?? "The saved repository analysis has expired. Run the repository analysis again.",
        response.status,
      )
    }
    throw new AnalysisApiError(
      detail ?? "The saved repository analysis could not be restored.",
      response.status,
    )
  }
  if (!isRepositoryAnalysis(payload)) {
    throw new AnalysisApiError("The backend returned an unexpected saved analysis response.", response.status)
  }
  return payload
}

export async function analyzeRepository(repositoryUrl: string, signal?: AbortSignal): Promise<RepositoryAnalysis> {
  const requested = normalizeRepositoryUrl(repositoryUrl)
  if (!requested) {
    throw new AnalysisApiError('Invalid GitHub repository URL.', 422)
  }

  const authorization = getAnalysisAuthorizationHeader()
  let response: Response
  try {
    response = await fetch('/api/analyze', {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        Authorization: authorization,
        ...getCsrfHeader(),
      },
      cache: "no-store",
      body: JSON.stringify({ repository_url: requested.url } satisfies AnalyzeRequest),
      signal,
    })
  } catch {
    throw new Error('Backend server is not reachable. Make sure FastAPI is running on port 8000.')
  }

  const payload = await response.json().catch(() => null)
  if (!response.ok) {
    if (response.status === 401) {
      saveAnalysisAccessKey("")
      throw new AnalysisApiError(
        'The backend rejected the access key. Update it and retry.',
        response.status,
      )
    }
    if (response.status === 413) {
      const detail = payload && typeof payload === 'object' && 'detail' in payload
        ? getDetailMessage(payload.detail)
        : null
      throw new AnalysisApiError(detail ?? 'The repository exceeds the current analysis limits.', response.status)
    }
    const detail = payload && typeof payload === 'object' && 'detail' in payload
      ? getDetailMessage(payload.detail)
      : null

    if (response.status === 404) throw new AnalysisApiError('Repository could not be found.', response.status)
    if (response.status === 422) throw new AnalysisApiError(detail ?? 'Invalid GitHub repository URL.', response.status)
    if (response.status >= 500) throw new AnalysisApiError(detail ?? 'The analysis backend failed to process the repository.', response.status)
    throw new AnalysisApiError(detail ?? 'Repository analysis failed.', response.status)
  }

  if (!isRepositoryAnalysis(payload)) {
    throw new AnalysisApiError("The backend returned an unexpected analysis response.", response.status)
  }
  if (!matchesRequestedRepository(payload, requested)) {
    throw new AnalysisApiError(
      `The backend returned analysis data for ${payload.owner}/${payload.name}, not ${requested.owner}/${requested.name}.`,
      response.status,
    )
  }
  return payload
}