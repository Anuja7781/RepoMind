import { getAnalysisAuthorizationHeader } from "./analysisAccess"
import { getCsrfHeader } from "./userApi"
import type { RepositoryAnalysis } from "./analysisApi"

export interface ImpactEntity {
  id: string
  name: string
  entity_type: string
  file_path: string | null
  line_start: number | null
  line_end: number | null
  parent_entity: string | null
  repository: string
  relationship_count: number
  confidence: string
}

export interface ImpactFinding {
  id: string
  entity_id: string
  entity_name: string
  entity_type: string
  classification: string
  impact_type: string
  severity: string
  confidence: string
  description: string
  explanation: string
  evidence: string[]
  source_file: string | null
  target_file: string | null
  path: string[]
  relationship_types: string[]
  recommended_action: string
}

export interface SignatureCompatibilityFinding {
  id: string
  caller_entity_id: string
  caller_name: string
  caller_file: string | null
  call_line: number | null
  status: string
  severity: string
  confidence: string
  description: string
  evidence: string[]
  recommended_action: string
}

export interface DependencySimulationResult {
  action: string
  source_component: string
  target_component: string
  source_file: string | null
  target_file: string | null
  relationship_type: string
  original_dependency_edge_count: number
  simulated_dependency_edge_count: number
  already_exists: boolean
  dependency_added: boolean
  dependency_removed: boolean
  introduced_cycle: boolean
  cycle_paths: string[][]
  newly_affected_components: string[]
  coupling_change: number
}

export interface ImpactGraphDelta {
  original_entity_count: number
  original_relationship_count: number
  simulated_entity_count: number
  simulated_relationship_count: number
  removed_entities?: ImpactEntity[]
  removed_relationships: ImpactRelationship[]
  changed_relationships: ImpactRelationship[]
  newly_unresolved_references: ImpactRelationship[]
}

export interface ImpactScoreContribution {
  factor: string
  points: number
  cap: number
  rationale: string
  evidence: string[]
}

export interface ImpactDimensionRisk {
  score: number
  level: string
  formula: string
  breakdown: Record<string, number>
  contributions: ImpactScoreContribution[]
  explanation: string
}

export interface ImpactGraphNode {
  entity: ImpactEntity
  classifications: string[]
  states: string[]
}

export interface ImpactGraphEdge {
  relationship: ImpactRelationship
  classifications: string[]
  states: string[]
}

export interface ImpactSubgraph {
  nodes: ImpactGraphNode[]
  edges: ImpactGraphEdge[]
}

export interface ImpactRelationship {
  id: string
  source_entity: string
  target_entity: string
  relationship_type: string
  direction: string
  evidence_status: string
  evidence: string[]
  source_file: string | null
  target_file: string | null
  source_line: number | null
  target_line: number | null
  source_lines?: number[]
}

export interface ImpactStartupImpact {
  role: string
  status: string
  confidence: string
  significance_points: number
  evidence: string[]
  limitations: string[]
}

export interface ImpactResult {
  impact_id: string
  impact_engine_version: string
  created_at: string
  source_analysis_id: string | null
  source_commit_id?: string | null
  repository: string
  selected_entity: ImpactEntity
  change_type: string
  change_description: string | null
  human_explanation: string
  rename_to?: string | null
  direct_impact: ImpactFinding[]
  transitive_impact: ImpactFinding[]
  affected_symbols: ImpactFinding[]
  owned_entities: ImpactEntity[]
  outgoing_dependencies: ImpactRelationship[]
  direct_affected_files?: string[]
  transitive_affected_files?: string[]
  affected_files?: string[]
  potentially_affected_tests: string[]
  paths: string[][]
  affected_components: string[]
  architecture_consequences: string[]
  recommendations: string[]
  risk: {
    score: number
    level: string
    confidence: string
    formula: string
    breakdown: Record<string, number>
    contributions: ImpactScoreContribution[]
    explanation: string
    limitations: string[]
    system_breakage?: ImpactDimensionRisk | null
    functionality_loss?: ImpactDimensionRisk | null
    overall_score?: number | null
  }
  coverage: {
    analyzed_source_files: number
    ast_analyzed_files: number
    ast_coverage_percent: number | null
    graph_coverage_percent: number | null
    runtime_config_files: number
    impact_entity_count: number
    impact_relationship_count: number
    dependency_edges: number
    entity_nodes: number
    entity_relationships: number
    unsupported_languages: string[]
    limitations: string[]
  }
  relationships: ImpactRelationship[]
  impact_graph: ImpactSubgraph
  startup_impact?: ImpactStartupImpact
  ai_summary: string | null
  signature_compatibility: SignatureCompatibilityFinding[]
  dependency_simulation: DependencySimulationResult | null
  introduced_cycle_paths: string[][]
  simulation_graph: ImpactGraphDelta | null
}

export class ImpactApiError extends Error {
  constructor(
    message: string,
    readonly status: number,
    readonly retryAfterMs: number | null,
  ) {
    super(message)
    this.name = "ImpactApiError"
  }
}

export interface ImpactEntitySearchResult {
  entities: ImpactEntity[]
  total: number
  source_analysis_id: string | null
  source_commit_id: string | null
  repository: string | null
}

function retryAfterMilliseconds(
  response: Response,
  payload: unknown,
): number | null {
  const retryAfter = response.headers.get("Retry-After")
  if (retryAfter) {
    const seconds = Number(retryAfter)
    if (Number.isFinite(seconds)) {
      return Math.max(0, seconds * 1000)
    }
    const date = Date.parse(retryAfter)
    if (Number.isFinite(date)) {
      return Math.max(0, date - Date.now())
    }
  }
  if (payload && typeof payload === "object") {
    const body = payload as Record<string, unknown>
    const seconds = body.retry_after_seconds ?? body.retry_after
    if (typeof seconds === "number" && Number.isFinite(seconds)) {
      return Math.max(0, seconds * 1000)
    }
  }
  return null
}

async function post<T>(path: string, body: unknown): Promise<T> {
  const response = await fetch(`/api/impact${path}`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      Authorization: getAnalysisAuthorizationHeader(),
      ...getCsrfHeader(),
    },
    body: JSON.stringify(body),
  })
  const payload: unknown = await response.json().catch(() => null)
  if (!response.ok) {
    const detail =
      payload && typeof payload === "object" && "detail" in payload
        ? String(payload.detail)
        : "Impact analysis request failed."
    throw new ImpactApiError(
      detail,
      response.status,
      response.status === 429
        ? retryAfterMilliseconds(response, payload)
        : null,
    )
  }
  return payload as T
}

export function listImpactEntities(
  analysis: RepositoryAnalysis,
  search = "",
  entityType?: string,
  filePath?: string,
): Promise<ImpactEntitySearchResult> {
  return post("/entities/list", {
    analysis,
    search,
    entity_type: entityType,
    file_path: filePath,
    limit: 500,
  })
}

export function analyzeImpact(
  analysis: RepositoryAnalysis,
  entityId: string,
  maxDepth = 4,
  relationshipTypes: string[] = [],
): Promise<ImpactResult> {
  return post("/analyze", {
    analysis,
    entity_id: entityId,
    max_depth: maxDepth,
    relationship_types: relationshipTypes,
  })
}

export function simulateImpact(
  analysis: RepositoryAnalysis,
  entityId: string,
  changeType: "delete" | "modify" | "rename" | "signature_change" | "dependency_change",
  changeDescription: string,
  maxDepth = 4,
  relationshipTypes: string[] = [],
  options?: {
    proposedParameters?: string[]
    renameTo?: string
    sourceComponent?: string
    targetComponent?: string
    relationshipType?: string
    dependencyAction?: "add" | "remove"
    baselineId?: string
  },
): Promise<ImpactResult> {
  return post("/simulate", {
    analysis,
    entity_id: entityId,
    change_type: changeType,
    change_description: changeDescription,
    rename_to: options?.renameTo ?? null,
    max_depth: maxDepth,
    relationship_types: relationshipTypes,
    proposed_signature: options?.proposedParameters !== undefined
      ? { proposed_parameters: options.proposedParameters }
      : null,
    dependency_change: options?.sourceComponent || options?.targetComponent
      ? {
          source_component: options.sourceComponent ?? null,
          target_component: options.targetComponent ?? null,
          relationship_type: options.relationshipType ?? "depends_on",
          action: options.dependencyAction ?? "add",
        }
      : null,
    baseline_id: options?.baselineId ?? null,
  })
}
