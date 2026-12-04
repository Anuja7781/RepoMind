import { useEffect, useMemo, useRef, useState } from "react"
import {
  AlertTriangle,
  ChevronDown,
  Loader2,
  Maximize2,
  RefreshCw,
  Zap,
  ZoomIn,
  ZoomOut,
} from "lucide-react"
import type { RepositoryAnalysis } from "@/services/analysisApi"
import {
  getAnalysisContextKey,
  useActiveRepositoryAnalysis,
} from "@/hooks/useActiveRepositoryAnalysis"
import { getActiveStoredAnalysis } from "@/services/analysisSession"
import {
  analyzeImpact,
  listImpactEntities,
  simulateImpact,
  ImpactApiError,
  type ImpactEntity,
  type ImpactFinding,
  type ImpactGraphEdge as ApiImpactGraphEdge,
  type ImpactGraphNode as ApiImpactGraphNode,
  type ImpactRelationship,
  type ImpactResult,
} from "@/services/impactApi"

const IMPACT_ENGINE_VERSION = "impact-3"

function resultMatchesAnalysis(result: ImpactResult, analysis: RepositoryAnalysis): boolean {
  return (
    result.impact_engine_version === IMPACT_ENGINE_VERSION
    && result.source_analysis_id === analysis.analysis_id
    && result.source_commit_id === (analysis.coverage?.commit_id ?? null)
    && result.repository.toLocaleLowerCase()
      === `${analysis.owner}/${analysis.name}@${analysis.default_branch}`.toLocaleLowerCase()
  )
}

function formatRunTimestamp(timestamp: string | undefined): string {
  if (!timestamp) return "timestamp unavailable"
  const date = new Date(timestamp)
  return Number.isNaN(date.getTime()) ? "timestamp unavailable" : date.toLocaleString()
}

function findingFileCount(findings: ImpactFinding[]): number {
  return new Set(
    findings.map(finding => finding.source_file).filter((path): path is string => Boolean(path)),
  ).size
}

function affectedSymbolCount(result: ImpactResult): number {
  const symbolTypes = new Set(["function", "method", "class", "module"])
  return new Set(
    [
      ...result.affected_symbols,
      ...result.direct_impact,
      ...result.transitive_impact,
    ]
      .filter(finding => symbolTypes.has(finding.entity_type))
      .map(finding => finding.entity_id),
  ).size
}

function humanizeRelationshipType(type: string): string {
  return type.replace(/_/g, " ").replace(/\b\w/g, character => character.toUpperCase())
}

function relationshipEntityIndex(result: ImpactResult): Map<string, ImpactEntity> {
  return new Map(
    [
      result.selected_entity,
      ...result.owned_entities,
      ...result.impact_graph.nodes.map(node => node.entity),
    ].map(entity => [entity.id, entity]),
  )
}

function relationshipEntityLabel(
  entityId: string,
  filePath: string | null,
  entities: Map<string, ImpactEntity>,
): string {
  const entity = entities.get(entityId)
  const [entityType, ...remainder] = entityId.split(":")
  const encoded = remainder.join(":")
  const separator = encoded.indexOf(":")
  const inferredPath = separator < 0 ? encoded : encoded.slice(0, separator)
  const inferredName = separator < 0
    ? inferredPath.split(/[\\/]/).pop()
    : encoded.slice(separator + 1).split(":")[0]
  const path = entity?.file_path ?? filePath ?? inferredPath
  const name = entity?.name ?? inferredName ?? path.split(/[\\/]/).pop() ?? "Related entity"
  return `${name} · ${path || humanizeRelationshipType(entityType || "entity")}`
}

type RelationshipEvidence = Pick<
  ImpactRelationship,
  | "id"
  | "source_entity"
  | "target_entity"
  | "relationship_type"
  | "source_file"
  | "target_file"
  | "source_line"
  | "target_line"
  | "source_lines"
  | "evidence"
>

function RelationshipEvidenceCard({
  relationship,
  result,
  action,
  context,
  tone = "neutral",
}: {
  relationship: RelationshipEvidence
  result: ImpactResult
  action: string
  context?: string
  tone?: "neutral" | "removed" | "unresolved" | "hypothetical"
}) {
  const entities = relationshipEntityIndex(result)
  const actionColor = {
    neutral: "text-gray-300",
    removed: "text-red-300",
    unresolved: "text-amber-300",
    hypothetical: "text-violet-300",
  }[tone]
  const sourceLines = relationship.source_lines?.length
    ? relationship.source_lines
    : relationship.source_line
      ? [relationship.source_line]
      : []
  const sourceLocation = relationship.source_file
    ? `${relationship.source_file}${sourceLines.length ? `:${sourceLines.join(", ")}` : " · line unavailable"}`
    : "Path and line unavailable"
  const targetLocation = relationship.target_file
    ? `${relationship.target_file}${relationship.target_line ? `:${relationship.target_line}` : " · line unavailable"}`
    : "Path and line unavailable"
  return (
    <article
      data-testid="relationship-evidence-card"
      className="min-w-0 overflow-hidden rounded-lg border border-white/[0.06] px-3 py-3"
    >
      <div className="flex min-w-0 flex-wrap items-start gap-x-2 gap-y-1 text-xs text-gray-200">
        <span className="min-w-0 break-words [overflow-wrap:anywhere]">
          {relationshipEntityLabel(relationship.source_entity, relationship.source_file, entities)}
        </span>
        <span aria-hidden="true" className="shrink-0 text-gray-500">→</span>
        <span className="min-w-0 break-words [overflow-wrap:anywhere]">
          {relationshipEntityLabel(relationship.target_entity, relationship.target_file, entities)}
        </span>
      </div>
      <p className="mt-2 break-words text-[11px] leading-relaxed text-gray-400">
        <span className={`font-medium ${actionColor}`}>{action}.</span>{" "}
        {RELATIONSHIP_SEMANTICS[relationship.relationship_type]
          ?? `An extracted ${humanizeRelationshipType(relationship.relationship_type).toLowerCase()} relationship links the source to the target.`}
      </p>
      {context && <p className="mt-1 break-words text-[10px] text-gray-500">{context}</p>}
      <details data-testid="relationship-technical-details" className="mt-2 min-w-0">
        <summary className="cursor-pointer text-[10px] text-gray-500">Technical evidence</summary>
        <div className="mt-2 min-w-0 space-y-1 break-words text-[10px] text-gray-500 [overflow-wrap:anywhere]">
          <div>Relationship: {humanizeRelationshipType(relationship.relationship_type)}</div>
          <div>Source: {sourceLocation}</div>
          <div>Target: {targetLocation}</div>
          <div className="font-mono">Identifiers: {relationship.source_entity} -[{relationship.relationship_type}]-&gt; {relationship.target_entity}</div>
          {relationship.evidence.length > 0
            ? relationship.evidence.map(item => <div key={item} className="font-mono">{item}</div>)
            : <div>Evidence unavailable.</div>}
        </div>
      </details>
    </article>
  )
}

function impactConclusion(result: ImpactResult): string {
  return result.human_explanation || "No human-readable impact explanation was returned."
}

function storedImpactResult(analysis: RepositoryAnalysis): ImpactResult | null {
  if (!analysis.analysis_id) return null
  const key = `repomind.impact.${analysis.analysis_id}`
  const raw = sessionStorage.getItem(key)
    ?? sessionStorage.getItem("repomind.latestImpactResult")
  if (!raw) return null
  try {
    const result = JSON.parse(raw) as ImpactResult
    return resultMatchesAnalysis(result, analysis) ? result : null
  } catch {
    return null
  }
}

function hasStaleImpactResult(analysis: RepositoryAnalysis): boolean {
  if (!analysis.analysis_id) return false
  let discarded = false
  for (const key of [
    `repomind.impact.${analysis.analysis_id}`,
    "repomind.latestImpactResult",
  ]) {
    const raw = sessionStorage.getItem(key)
    if (!raw) continue
    try {
      const result = JSON.parse(raw) as ImpactResult
      const belongsToAnalysis = (
        result.source_analysis_id === analysis.analysis_id
        && result.source_commit_id === (analysis.coverage?.commit_id ?? null)
        && result.repository.toLocaleLowerCase()
          === `${analysis.owner}/${analysis.name}@${analysis.default_branch}`.toLocaleLowerCase()
      )
      if (belongsToAnalysis && result.impact_engine_version !== IMPACT_ENGINE_VERSION) {
        sessionStorage.removeItem(key)
        discarded = true
      }
    } catch {
      continue
    }
  }
  return discarded
}
const RISK_COLORS: Record<string, string> = {
  low: "#34d399",
  medium: "#fbbf24",
  high: "#fb923c",
  critical: "#f87171",
}

const SYSTEM_BREAKAGE_FACTOR_LABELS: Record<string, string> = {
  unique_direct_dependents: "Direct Dependents",
  unique_transitive_dependents: "Transitive Dependents",
  verified_startup_importance: "Application Startup Importance",
  public_api_interface_exposure: "Public API Exposure",
  unresolved_references: "Unresolved References",
  mapped_test_impact: "Test Impact",
  dependency_graph_centrality: "Dependency Graph Centrality",
  architecture_criticality: "Architecture Criticality",
}

const FUNCTIONALITY_LOSS_FACTOR_LABELS: Record<string, string> = {
  owned_functions_classes_methods: "Owned Functions & Classes",
  verified_commands_routes_entry_points: "Commands, Routes & Entry Points",
  repository_capabilities_workflows: "Repository Capabilities",
  owning_architecture_component: "Architecture Component Importance",
  exported_public_symbols: "Exported Public Symbols",
  data_config_integration_responsibilities: "Data & Integration Responsibilities",
}

function factorLabel(factor: string, labels: Record<string, string>): string {
  return labels[factor]
    ?? factor.replace(/_/g, " ").replace(/\b\w/g, character => character.toUpperCase())
}

type GraphNodeKind = "selected" | "direct" | "transitive" | "outgoing" | "owned" | "related"
type GraphEdgeKind = "existing" | "removed" | "unresolved" | "hypothetical"

interface ImpactGraphNode {
  id: string
  name: string
  entityType: string
  filePath: string | null
  kind: GraphNodeKind
  classifications: string[]
  states: string[]
  finding?: ImpactFinding
}

interface ImpactGraphEdge {
  id: string
  source: string
  target: string
  relationship: string
  kind: GraphEdgeKind
  classifications: string[]
  states: string[]
  sourceLine: number | null
  sourceLines: number[]
  sourceFile: string | null
  targetFile: string | null
  evidence: string[]
}

const RELATIONSHIP_SEMANTICS: Record<string, string> = {
  calls: "The source function or method calls the target symbol.",
  imports: "The source file or module imports the target module.",
  inherits: "The source class inherits from the target class.",
  depends_on: "The source file has an extracted dependency on the target file.",
  references: "The source symbol contains an extracted reference to the target.",
  uses: "The source entity uses the target; the extractor did not resolve a narrower relation.",
  startup_target: "A recovered runtime command configures the target as its startup application.",
  contains: "The source file structurally contains a module; ownership, not a caller edge.",
  defines: "The source module defines the target symbol; ownership, not a caller edge.",
  has_method: "The source class owns the target method; ownership, not a caller edge.",
}

function primaryGraphKind(classifications: string[]): GraphNodeKind {
  for (const kind of ["selected", "direct", "transitive", "outgoing", "owned"] as const) {
    if (classifications.includes(kind)) return kind
  }
  return "related"
}

function buildImpactGraph(result: ImpactResult): {
  nodes: ImpactGraphNode[]
  edges: ImpactGraphEdge[]
} {
  const findings = [
    ...result.affected_symbols,
    ...result.direct_impact,
    ...result.transitive_impact,
  ]
  const nodes = result.impact_graph.nodes.map(
    (node: ApiImpactGraphNode): ImpactGraphNode => ({
      id: node.entity.id,
      name: node.entity.name,
      entityType: node.entity.entity_type,
      filePath: node.entity.file_path,
      kind: primaryGraphKind(node.classifications),
      classifications: node.classifications,
      states: node.states,
      finding: findings.find(finding => finding.entity_id === node.entity.id),
    }),
  )
  const edges = result.impact_graph.edges.map(
    (edge: ApiImpactGraphEdge): ImpactGraphEdge => {
      const relationship = edge.relationship
      const kind: GraphEdgeKind = edge.states.includes("unresolved")
        ? "unresolved"
        : edge.states.includes("removed")
          ? "removed"
          : edge.states.includes("hypothetical")
            ? "hypothetical"
            : "existing"
      return {
        id: relationship.id,
        source: relationship.source_entity,
        target: relationship.target_entity,
        relationship: relationship.relationship_type,
        kind,
        classifications: edge.classifications,
        states: edge.states,
        sourceLine: relationship.source_line,
        sourceLines: relationship.source_lines ?? (
          relationship.source_line ? [relationship.source_line] : []
        ),
        sourceFile: relationship.source_file,
        targetFile: relationship.target_file,
        evidence: relationship.evidence,
      }
    },
  )
  return { nodes, edges }
}

function ImpactGraph({
  result,
  onExpand,
  canExpand,
}: {
  result: ImpactResult
  onExpand: () => void
  canExpand: boolean
}) {
  const viewportRef = useRef<HTMLDivElement>(null)
  const [zoom, setZoom] = useState(1)
  const [showCategories, setShowCategories] = useState({
    direct: true,
    transitive: true,
    outgoing: true,
    owned: true,
  })
  const [showUnresolved, setShowUnresolved] = useState(true)
  const [graphSearch, setGraphSearch] = useState("")
  const [relationshipFilter, setRelationshipFilter] = useState("all")
  const [selectedNodeId, setSelectedNodeId] = useState(result.selected_entity.id)
  const graph = useMemo(() => buildImpactGraph(result), [result])
  const entityIndex = useMemo(() => relationshipEntityIndex(result), [result])
  const nodeWidth = 224
  const nodeHeight = 72
  const columnGap = 54
  const rowGap = 98
  const maxRows = 8
  const kindOrder: GraphNodeKind[] = ["transitive", "direct", "selected", "outgoing", "owned", "related"]
  const nodesByKind = new Map<GraphNodeKind, ImpactGraphNode[]>(
    kindOrder.map(kind => [kind, graph.nodes.filter(node => node.kind === kind)]),
  )
  const term = graphSearch.trim().toLocaleLowerCase()
  const matchingEdgeNodeIds = new Set(
    graph.edges
      .filter(edge =>
        term
        && `${edge.relationship} ${edge.evidence.join(" ")}`.toLocaleLowerCase().includes(term),
      )
      .flatMap(edge => [edge.source, edge.target]),
  )
  const visibleNodes = graph.nodes.filter(node =>
    (node.kind !== "direct" || showCategories.direct)
    && (node.kind !== "transitive" || showCategories.transitive)
    && (node.kind !== "outgoing" || showCategories.outgoing)
    && (node.kind !== "owned" || showCategories.owned)
    && (
      !term
      || node.kind === "selected"
      || `${node.name} ${node.entityType} ${node.filePath ?? ""} ${node.id}`
        .toLocaleLowerCase()
        .includes(term)
      || matchingEdgeNodeIds.has(node.id)
    ),
  )
  const visibleIds = new Set(visibleNodes.map(node => node.id))
  const relationshipTypes = [...new Set(graph.edges.map(edge => edge.relationship))].sort()
  const visibleEdges = graph.edges.filter(edge =>
    visibleIds.has(edge.source)
    && visibleIds.has(edge.target)
    && (showUnresolved || !edge.states.includes("unresolved"))
    && (relationshipFilter === "all" || edge.relationship === relationshipFilter),
  )
  const positions = new Map<string, { x: number; y: number }>()
  let nextColumn = 0
  let graphHeight = 42
  for (const kind of kindOrder) {
    const items = (nodesByKind.get(kind) ?? [])
      .filter(node => visibleIds.has(node.id))
    if (items.length === 0) continue
    const span = Math.max(1, Math.ceil(items.length / maxRows))
    items.forEach((node, index) => {
      const localColumn = Math.floor(index / maxRows)
      const row = index % maxRows
      const column = nextColumn + localColumn
      positions.set(node.id, {
        x: 20 + column * (nodeWidth + columnGap),
        y: 30 + row * rowGap,
      })
    })
    graphHeight = Math.max(
      graphHeight,
      42 + Math.min(items.length, maxRows) * rowGap,
    )
    nextColumn += span
  }
  const graphWidth = Math.max(260, 20 + nextColumn * (nodeWidth + columnGap) - columnGap)
  const selectedNode = visibleNodes.find(node => node.id === selectedNodeId)
    ?? visibleNodes.find(node => node.id === result.selected_entity.id)
    ?? visibleNodes[0]
  const connectedEdges = visibleEdges.filter(edge =>
    edge.source === selectedNode?.id || edge.target === selectedNode?.id,
  )
  const edgeColors = {
    existing: "#67e8f9",
    removed: "#f87171",
    unresolved: "#fbbf24",
    hypothetical: "#a78bfa",
  }
  const nodeColors: Record<GraphNodeKind, string> = {
    selected: "#8b5cf6",
    direct: "#f59e0b",
    transitive: "#22d3ee",
    outgoing: "#60a5fa",
    owned: "#a78bfa",
    related: "#64748b",
  }
  const nameText = (value: string) => value.length > 28 ? `${value.slice(0, 25)}...` : value
  const pathText = (value: string | null) => value && value.length > 32 ? `${value.slice(0, 29)}...` : value

  const fitViewport = () => {
    const viewport = viewportRef.current
    const availableHeight = viewport?.clientHeight
      ? viewport.clientHeight - 24
      : 480
    const availableWidth = viewport?.clientWidth
      ? viewport.clientWidth - 24
      : graphWidth
    setZoom(Math.max(
      0.45,
      Math.min(1, availableHeight / graphHeight, availableWidth / graphWidth),
    ))
    if (viewport) {
      viewport.scrollTo?.({ left: 0, top: 0 })
    }
  }

  const resetViewport = () => {
    setZoom(1)
    viewportRef.current?.scrollTo?.({ left: 0, top: 0 })
  }

  useEffect(() => {
    setSelectedNodeId(result.selected_entity.id)
    setZoom(1)
    setGraphSearch("")
    setRelationshipFilter("all")
    viewportRef.current?.scrollTo?.({ left: 0, top: 0 })
  }, [result.impact_id, result.selected_entity.id])

  return (
    <div>
      <div className="mb-3 flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div className="min-w-0 flex flex-wrap gap-x-3 gap-y-1 text-[11px] text-gray-500">
          <span><i className="mr-1 inline-block h-2 w-2 rounded-full bg-violet-400" />Selected target</span>
          <span><i className="mr-1 inline-block h-2 w-2 rounded-full bg-amber-400" />Direct</span>
          <span><i className="mr-1 inline-block h-2 w-2 rounded-full bg-cyan-400" />Transitive</span>
          <span><i className="mr-1 inline-block h-2 w-2 rounded-full bg-blue-400" />Outgoing</span>
          <span><i className="mr-1 inline-block h-2 w-2 rounded-full bg-violet-300" />Owned</span>
          <span><i className="mr-1 inline-block h-2 w-2 rounded-full bg-cyan-200" />Existing relationship</span>
          <span><i className="mr-1 inline-block h-2 w-2 rounded-full bg-violet-400" />Hypothetical</span>
          <span><i className="mr-1 inline-block h-2 w-2 rounded-full bg-red-400" />Removed</span>
          <span><i className="mr-1 inline-block h-2 w-2 rounded-full bg-amber-300" />Unresolved</span>
        </div>
        <div className="flex flex-wrap items-center gap-1">
          <button type="button" aria-label="Zoom out" onClick={() => setZoom(value => Math.max(0.65, value - 0.1))} className="rounded border border-white/[0.08] p-1.5 text-gray-400"><ZoomOut size={14} /></button>
          <button type="button" aria-label="Zoom in" onClick={() => setZoom(value => Math.min(1.5, value + 0.1))} className="rounded border border-white/[0.08] p-1.5 text-gray-400"><ZoomIn size={14} /></button>
          <button type="button" aria-label="Reset graph view" onClick={resetViewport} className="rounded border border-white/[0.08] p-1.5 text-gray-400"><RefreshCw size={13} /></button>
          <button type="button" aria-label="Fit graph to view" onClick={fitViewport} className="rounded border border-white/[0.08] p-1.5 text-gray-400"><Maximize2 size={14} /></button>
          {canExpand && (
            <button type="button" onClick={onExpand} className="rounded border border-violet-400/20 px-2 py-1 text-[11px] text-violet-300">
              Expand one level
            </button>
          )}
        </div>
      </div>
      <div className="mb-3 flex flex-wrap items-center gap-x-4 gap-y-2 text-xs text-gray-400">
        {(["direct", "transitive", "outgoing", "owned"] as const).map(kind => (
          <label key={kind} className="flex items-center gap-2 capitalize">
            <input
              type="checkbox"
              checked={showCategories[kind]}
              onChange={event => setShowCategories(value => ({ ...value, [kind]: event.target.checked }))}
            />
            {kind === "direct" ? "Direct dependents" : kind === "transitive" ? "Transitive dependents" : kind === "outgoing" ? "Outgoing dependencies" : "Owned entities"}
          </label>
        ))}
        <label className="flex items-center gap-2">
          <input type="checkbox" checked={showUnresolved} onChange={event => setShowUnresolved(event.target.checked)} />
          Unresolved references
        </label>
        <input
          value={graphSearch}
          onChange={event => setGraphSearch(event.target.value)}
          placeholder="Search graph entities or evidence"
          className="min-w-[13rem] flex-1 rounded border border-white/[0.08] bg-[#0a0a0f] px-2 py-1 text-xs text-gray-300"
        />
        <label className="flex items-center gap-2">
          Relationship
          <select
            aria-label="Filter graph by relationship"
            value={relationshipFilter}
            onChange={event => setRelationshipFilter(event.target.value)}
            className="rounded border border-white/[0.08] bg-[#0a0a0f] px-2 py-1 text-xs text-gray-300"
          >
            <option value="all">All</option>
            {relationshipTypes.map(type => <option key={type} value={type}>{humanizeRelationshipType(type)}</option>)}
          </select>
        </label>
      </div>
      <div className="grid min-w-0 gap-4 lg:grid-cols-[minmax(0,1.9fr)_minmax(16rem,0.8fr)]">
        <div ref={viewportRef} className="max-h-[560px] min-h-[300px] min-w-0 overflow-auto rounded-lg border border-white/[0.06] bg-[#07070e]">
          {visibleNodes.length === 0 ? (
            <div className="p-6 text-sm text-gray-500">No graph entity matches the current search and filters.</div>
          ) : (
            <svg
              width={graphWidth * zoom}
              height={graphHeight * zoom}
              viewBox={`0 0 ${graphWidth} ${graphHeight}`}
              role="img"
              aria-label="Selected target and evidence-backed impact relationships"
              className="block"
            >
          <defs>
            {Object.entries(edgeColors).map(([kind, color]) => (
              <marker key={kind} id={`impact-arrow-${kind}`} markerWidth="8" markerHeight="8" refX="7" refY="4" orient="auto">
                <path d="M0 0L8 4L0 8Z" fill={color} />
              </marker>
            ))}
          </defs>
          {visibleEdges.map(edge => {
            const source = positions.get(edge.source)
            const target = positions.get(edge.target)
            if (!source || !target) return null
            const sourceIsLeft = source.x <= target.x
            const startX = sourceIsLeft ? source.x + nodeWidth : source.x
            const endX = sourceIsLeft ? target.x : target.x + nodeWidth
            const startY = source.y + nodeHeight / 2
            const endY = target.y + nodeHeight / 2
            const middleX = (startX + endX) / 2
            const color = edgeColors[edge.kind]
            const highlighted = edge.source === selectedNode?.id || edge.target === selectedNode?.id
            return (
              <g key={edge.id} opacity={selectedNode && !highlighted ? 0.35 : 1}>
                <title>{`${relationshipEntityLabel(edge.source, edge.sourceFile, entityIndex)} -[${humanizeRelationshipType(edge.relationship)}]-> ${relationshipEntityLabel(edge.target, edge.targetFile, entityIndex)}${edge.sourceLines.length ? ` · lines ${edge.sourceLines.join(", ")}` : ""}`}</title>
                <path
                  d={`M${startX} ${startY} C${middleX} ${startY}, ${middleX} ${endY}, ${endX} ${endY}`}
                  fill="none"
                  stroke={color}
                  strokeWidth={highlighted ? "2" : "1.4"}
                  strokeDasharray={edge.kind === "removed" || edge.kind === "unresolved" ? "5 4" : undefined}
                  markerEnd={`url(#impact-arrow-${edge.kind})`}
                />
                {highlighted && (
                  <text x={middleX} y={(startY + endY) / 2 - 5} textAnchor="middle" fill={color} fontSize="9" pointerEvents="none">
                    {humanizeRelationshipType(edge.relationship)}
                  </text>
                )}
              </g>
            )
          })}
          {visibleNodes.map(node => {
            const position = positions.get(node.id)
            if (!position) return null
            const color = node.states.includes("removed") ? nodeColors.related : nodeColors[node.kind]
            const selectedNodeStyle = selectedNodeId === node.id
            return (
              <g
                key={node.id}
                transform={`translate(${position.x} ${position.y})`}
                role="button"
                tabIndex={0}
                aria-label={`Select ${node.kind} entity ${node.name}`}
                onClick={() => setSelectedNodeId(node.id)}
                onKeyDown={event => {
                  if (event.key === "Enter" || event.key === " ") {
                    event.preventDefault()
                    setSelectedNodeId(node.id)
                  }
                }}
                className="cursor-pointer"
              >
                <title>{`${node.name}${node.filePath ? ` · ${node.filePath}` : ""} · ${node.classifications.join(", ")} · ${node.states.join(", ")}`}</title>
                <rect
                  width={nodeWidth}
                  height={nodeHeight}
                  rx="8"
                  fill={node.states.includes("removed") ? "#281017" : "#0d0d18"}
                  stroke={node.states.includes("removed") ? "#f87171" : color}
                  strokeWidth={selectedNodeStyle ? "2.5" : node.kind === "selected" ? "2" : "1.3"}
                  strokeDasharray={node.states.includes("removed") ? "5 3" : undefined}
                />
                <text x="12" y="24" fill="#f8fafc" fontSize="12" fontWeight="600">{nameText(node.name)}</text>
                <text x="12" y="43" fill={node.states.includes("removed") ? "#fca5a5" : color} fontSize="9">
                  {node.entityType}{node.filePath ? ` · ${pathText(node.filePath)}` : ""}
                  {node.states.includes("removed") ? " · removed" : ""}
                </text>
                <text x="12" y="59" fill="#94a3b8" fontSize="8">
                  {node.classifications.join(" · ")}
                </text>
              </g>
            )
          })}
            </svg>
          )}
        </div>
        {selectedNode ? (
          <div className="min-w-0 rounded-lg border border-white/[0.08] bg-[#10101a] p-4" aria-label="Selected graph entity details">
            <div className="flex flex-wrap items-start justify-between gap-2">
              <div className="min-w-0">
                <div className="break-words text-sm font-semibold text-white">{selectedNode.name}</div>
                <div className="mt-1 break-all font-mono text-xs text-gray-500">{selectedNode.filePath ?? "File path unavailable"}</div>
              </div>
              <span className="rounded border border-white/[0.08] px-2 py-1 text-[10px] uppercase text-violet-300">
                {selectedNode.classifications.join(" · ")}
              </span>
            </div>
            <div className="mt-3 grid gap-2 text-xs text-gray-400 sm:grid-cols-2 lg:grid-cols-1">
              <div>Type: {selectedNode.entityType}</div>
              <div>Confidence: {selectedNode.finding?.confidence ?? "not separately assessed"}</div>
              <div>States: {selectedNode.states.join(", ") || "existing"}</div>
              <div>Connected evidence edges: {connectedEdges.length}</div>
              {selectedNode.finding?.evidence.length ? (
                <div className="sm:col-span-2 lg:col-span-1">
                  {selectedNode.finding.explanation}
                </div>
              ) : null}
            </div>
            {selectedNode.finding?.evidence.length ? (
              <div className="mt-3 space-y-1">
                {selectedNode.finding.evidence.map(item => (
                  <p key={item} className="break-words font-mono text-[11px] text-gray-500">{item}</p>
                ))}
              </div>
            ) : null}
            {connectedEdges.length > 0 && (
              <div className="mt-3 max-h-[360px] space-y-2 overflow-auto">
                {connectedEdges.map(edge => (
                  <RelationshipEvidenceCard
                    key={edge.id}
                    relationship={{
                      id: edge.id,
                      source_entity: edge.source,
                      target_entity: edge.target,
                      relationship_type: edge.relationship,
                      source_file: edge.sourceFile,
                      target_file: edge.targetFile,
                      source_line: edge.sourceLine,
                      target_line: null,
                      source_lines: edge.sourceLines,
                      evidence: edge.evidence,
                    }}
                    result={result}
                    action={edge.states.includes("removed") ? "Removed in this simulation" : "Recovered relationship"}
                    context={`Classification: ${edge.classifications.join(", ") || "unavailable"} · State: ${edge.states.join(", ") || "existing"}`}
                    tone={edge.states.includes("unresolved")
                      ? "unresolved"
                      : edge.states.includes("removed")
                        ? "removed"
                        : edge.states.includes("hypothetical")
                          ? "hypothetical"
                          : "neutral"}
                  />
                ))}
              </div>
            )}
          </div>
        ) : (
          <div className="rounded-lg border border-white/[0.08] bg-[#10101a] p-4 text-xs text-gray-500">Select a graph node to inspect its evidence.</div>
        )}
      </div>
      <div className="mt-2 flex flex-wrap justify-between gap-2 text-[11px] text-gray-500">
        <span>
          Full impact graph: {result.coverage.impact_entity_count} entities / {result.coverage.impact_relationship_count} relationships ·
          {" "}Neighborhood: {graph.nodes.length} entities / {graph.edges.length} relationships ·
          {" "}Displayed: {visibleNodes.length} entities / {visibleEdges.length} relationships ·
          {" "}Filtered from neighborhood: {Math.max(0, graph.nodes.length - visibleNodes.length)} entities / {Math.max(0, graph.edges.length - visibleEdges.length)} relationships
        </span>
        <span>Scroll or swipe the viewport to pan; simulation does not modify the repository.</span>
      </div>
      <div className="mt-2 text-[11px] text-gray-500">
        Selected-node neighborhood: {connectedEdges.length} graph relationships. Display filtering changes only this view; it does not remove source entities or relationships.
      </div>
      {result.direct_impact.length === 0 && result.transitive_impact.length === 0 && (
        <p className="mt-2 text-xs text-gray-500">No incoming dependents were found in the recovered graph. Outgoing dependencies and relationships removed by the proposed change remain visible when evidence exists.</p>
      )}
      {visibleEdges.length === 0 && (
        <p className="mt-2 text-xs text-gray-500">No supported relationship matches the current filters; the target remains visible without inferred connections.</p>
      )}
      <details className="mt-3 rounded-lg border border-white/[0.06] px-3 py-2">
        <summary className="cursor-pointer text-xs text-gray-400">Relationship direction and semantics</summary>
        <p className="mt-2 text-xs text-gray-500">Every arrow is source → target: the source calls, imports, references, or otherwise depends on the target. Incoming arrows are dependents. contains, defines, and has_method represent structural ownership and are never counted as callers.</p>
        <div className="mt-2 grid gap-2 sm:grid-cols-2">
          {Object.entries(RELATIONSHIP_SEMANTICS).map(([type, meaning]) => (
            <div key={type} className="break-words text-[11px] text-gray-500">
              <span className="text-violet-300">{humanizeRelationshipType(type)}:</span> {meaning}
            </div>
          ))}
        </div>
      </details>
    </div>
  )
}

function FindingCard({ finding }: { finding: ImpactFinding }) {
  const [open, setOpen] = useState(false)
  return (
    <div className="rounded-xl border border-white/[0.08] bg-[#12121f] overflow-hidden">
      <button className="w-full px-4 py-3 text-left flex items-center gap-3" onClick={() => setOpen(value => !value)}>
        <span className="text-xs font-mono px-2 py-1 rounded border border-white/[0.08]" style={{ color: RISK_COLORS[finding.severity] ?? "#94a3b8" }}>
          {finding.classification.split("_").join(" ").toUpperCase()}
        </span>
        <div className="min-w-0 flex-1">
          <div className="text-sm text-white">{finding.entity_name}</div>
          <div className="text-xs text-gray-500 font-mono">{finding.entity_type}{finding.source_file ? ` · ${finding.source_file}` : ""}</div>
        </div>
        <ChevronDown size={13} className={`text-gray-600 transition-transform ${open ? "rotate-180" : ""}`} />
      </button>
      {open && (
        <div className="px-4 pb-4 space-y-3 border-t border-white/[0.06]">
          <p className="text-sm text-gray-400 pt-3">{finding.description}</p>
          <p className="text-xs text-gray-500">{finding.explanation}</p>
          <div className="grid gap-2 sm:grid-cols-2 text-xs text-gray-500">
            <div><span className="text-gray-600">Relationship types:</span> {finding.relationship_types.join(", ") || "unavailable"}</div>
            <div><span className="text-gray-600">Confidence:</span> {finding.confidence}</div>
            <div><span className="text-gray-600">Source file:</span> {finding.source_file ?? "unavailable"}</div>
            <div><span className="text-gray-600">Target file:</span> {finding.target_file ?? "unavailable"}</div>
          </div>
          {finding.path.length > 0 && (
            <div className="text-xs font-mono text-violet-300 break-words">{finding.path.join(" -> ")}</div>
          )}
          {finding.evidence.length > 0 && (
            <div className="flex flex-wrap gap-2">
              {finding.evidence.map(item => (
                <span key={item} className="rounded border border-white/[0.08] px-2 py-1 text-xs text-gray-500 font-mono">{item}</span>
              ))}
            </div>
          )}
          <div className="rounded-lg border border-emerald-400/20 bg-emerald-400/[0.05] p-3">
            <div className="text-xs font-semibold text-emerald-400 mb-1">Recommended action</div>
            <p className="text-xs text-gray-400">{finding.recommended_action}</p>
          </div>
        </div>
      )}
    </div>
  )
}

export default function ImpactAnalysis() {
  const analysis = useActiveRepositoryAnalysis()
  const contextKey = getAnalysisContextKey(analysis)
  const [entities, setEntities] = useState<ImpactEntity[]>([])
  const [selectedId, setSelectedId] = useState("")
  const [search, setSearch] = useState("")
  const [entityTypeFilter, setEntityTypeFilter] = useState("all")
  const [changeType, setChangeType] = useState<"delete" | "modify" | "rename" | "dependency_change">("modify")
  const [description, setDescription] = useState("")
  const [renameTo, setRenameTo] = useState("")
  const [depth, setDepth] = useState(4)
  const [relationshipFilter, setRelationshipFilter] = useState("")
  const [proposedParameters, setProposedParameters] = useState("")
  const [dependencySource, setDependencySource] = useState("")
  const [dependencyTarget, setDependencyTarget] = useState("")
  const [dependencyAction, setDependencyAction] = useState<"add" | "remove">("add")
  const [baselineId, setBaselineId] = useState("")
  const [result, setResult] = useState<ImpactResult | null>(null)
  const [resultOrigin, setResultOrigin] = useState<"previous" | "current" | null>(null)
  const [staleResultNotice, setStaleResultNotice] = useState<string | null>(null)
  const [lastOperation, setLastOperation] = useState<"analyze" | "simulate" | null>(null)
  const [entitiesLoading, setEntitiesLoading] = useState(false)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [retryBlockedUntil, setRetryBlockedUntil] = useState<number | null>(null)
  const [currentTime, setCurrentTime] = useState(Date.now())
  const requestSequence = useRef(0)
  const requestPending = useRef(false)
  const retrySecondsRemaining = retryBlockedUntil
    ? Math.max(0, Math.ceil((retryBlockedUntil - currentTime) / 1000))
    : 0

  useEffect(() => {
    if (!retryBlockedUntil) return
    const interval = window.setInterval(() => {
      const now = Date.now()
      setCurrentTime(now)
      if (now >= retryBlockedUntil) setRetryBlockedUntil(null)
    }, 250)
    return () => window.clearInterval(interval)
  }, [retryBlockedUntil])

  useEffect(() => {
    const requestId = ++requestSequence.current
    let active = true
    requestPending.current = false
    setEntities([])
    setSelectedId("")
    setSearch("")
    setEntityTypeFilter("all")
    const previousResult = analysis ? storedImpactResult(analysis) : null
    const hasStaleResult = analysis ? hasStaleImpactResult(analysis) : false
    setResult(previousResult)
    setResultOrigin(previousResult ? "previous" : null)
    setStaleResultNotice(
      hasStaleResult
        ? "A saved result from an older impact engine was discarded. Run a fresh analysis to calculate a current score."
        : null,
    )
    setLastOperation(null)
    setError(null)
    setEntitiesLoading(false)
    setLoading(false)
    setRetryBlockedUntil(null)
    setCurrentTime(Date.now())

    if (
      !analysis
      || (
        analysis.entity_graph.nodes.length === 0
        && analysis.dependency_graph.nodes.length === 0
        && analysis.source_files.length === 0
      )
    ) {
      return () => {
        active = false
      }
    }

    setEntitiesLoading(true)
    void listImpactEntities(analysis).then(response => {
      if (!active || requestId !== requestSequence.current) return
      const expectedRepository = `${analysis.owner}/${analysis.name}@${analysis.default_branch}`.toLocaleLowerCase()
      if (
        response.source_analysis_id !== analysis.analysis_id
        || response.source_commit_id !== (analysis.coverage?.commit_id ?? null)
        || response.repository?.toLocaleLowerCase() !== expectedRepository
      ) {
        throw new Error("The entity graph belongs to a different repository snapshot or commit. Select a target from the active repository or run a fresh analysis.")
      }
      const graphEntityIds = new Set([
        ...analysis.entity_graph.nodes.map(node => node.id),
        ...analysis.dependency_graph.nodes.map(node => `file:${node.id}`),
        ...analysis.dependency_graph.edges.flatMap(edge => [
          `file:${edge.source}`,
          `file:${edge.target}`,
        ]),
      ])
      const sourcePaths = new Set(analysis.source_files.map(source => source.path))
      const supportedEntities = response.entities.filter(entity =>
        (
          graphEntityIds.has(entity.id)
          || (
            entity.entity_type === "file"
            && entity.file_path !== null
            && sourcePaths.has(entity.file_path)
          )
        )
        && entity.repository.toLocaleLowerCase() === expectedRepository,
      )
      setEntities(supportedEntities)
      setSelectedId(supportedEntities[0]?.id ?? "")
    }).catch(requestError => {
      if (active && requestId === requestSequence.current) {
        setError(requestError instanceof Error ? requestError.message : "Could not list repository entities.")
      }
    }).finally(() => {
      if (active && requestId === requestSequence.current) setEntitiesLoading(false)
    })

    return () => {
      active = false
      if (requestId === requestSequence.current) requestSequence.current += 1
    }
  }, [analysis, contextKey])

  const filteredEntities = useMemo(() => {
    const term = search.trim().toLowerCase()
    return entities.filter(entity =>
      (entityTypeFilter === "all" || entity.entity_type === entityTypeFilter)
      && (
        !term
        || entity.name.toLowerCase().includes(term)
        || (entity.file_path ?? "").toLowerCase().includes(term)
      )
    )
  }, [entities, entityTypeFilter, search])

  useEffect(() => {
    if (filteredEntities.some(entity => entity.id === selectedId)) return
    setSelectedId(filteredEntities[0]?.id ?? "")
    if (result) setResultOrigin("previous")
  }, [filteredEntities, result, selectedId])

  const selectedEntityIsVisible = filteredEntities.some(entity => entity.id === selectedId)

  const run = async (simulate: boolean, requestedDepth = depth) => {
    if (requestPending.current || retrySecondsRemaining > 0) return
    if (!analysis || !selectedId || !selectedEntityIsVisible) {
      setError("Select a supported entity matching the current search and type filter.")
      return
    }
    const requestId = ++requestSequence.current
    const submittedContextKey = contextKey
    requestPending.current = true
    setLastOperation(null)
    setLoading(true)
    setError(null)
    setStaleResultNotice(null)
    setResult(null)
    setResultOrigin(null)
    try {
      const filters = relationshipFilter.trim() ? relationshipFilter.split(",").map(item => item.trim()).filter(Boolean) : []
      const response = simulate
        ? await simulateImpact(analysis, selectedId, changeType, description, requestedDepth, filters, {
            proposedParameters: proposedParameters
              .split(",")
              .map(item => item.trim())
              .filter(Boolean),
            renameTo: renameTo.trim() || undefined,
            sourceComponent: dependencySource.trim() || undefined,
            targetComponent: dependencyTarget.trim() || undefined,
            relationshipType: "depends_on",
            dependencyAction,
            baselineId: baselineId.trim() || undefined,
          })
        : await analyzeImpact(analysis, selectedId, requestedDepth, filters)
      if (
        requestId !== requestSequence.current
        || submittedContextKey !== getAnalysisContextKey(getActiveStoredAnalysis())
      ) return
      if (!resultMatchesAnalysis(response, analysis)) {
        throw new Error("The impact result belongs to a different repository snapshot or commit. Clear the old selection and choose a target from the active repository, or run a fresh analysis.")
      }
      setResult(response)
      setResultOrigin("current")
      setLastOperation(simulate ? "simulate" : "analyze")
      sessionStorage.setItem(`repomind.impact.${analysis.analysis_id}`, JSON.stringify(response))
      sessionStorage.setItem("repomind.latestImpactResult", JSON.stringify(response))
    } catch (requestError) {
      if (
        requestId === requestSequence.current
        && submittedContextKey === getAnalysisContextKey(getActiveStoredAnalysis())
      ) {
        if (requestError instanceof ImpactApiError && requestError.status === 429) {
          setError(`${requestError.message} The failed request did not produce an impact score; retry manually after the rate limit clears.`)
          if (requestError.retryAfterMs && requestError.retryAfterMs > 0) {
            setRetryBlockedUntil(Date.now() + requestError.retryAfterMs)
            setCurrentTime(Date.now())
          }
        } else {
          setError(requestError instanceof Error ? requestError.message : "Impact analysis failed.")
        }
      }
    } finally {
      if (requestId === requestSequence.current) {
        requestPending.current = false
        setLoading(false)
      }
    }
  }

  const markResultPrevious = () => {
    if (result) setResultOrigin("previous")
  }

  const expandImpact = () => {
    if (!result || !lastOperation || resultOrigin !== "current" || depth >= 10) return
    const nextDepth = Math.min(10, depth + 1)
    setDepth(nextDepth)
    void run(lastOperation === "simulate", nextDepth)
  }

  const clearResult = () => {
    if (analysis?.analysis_id && result) {
      sessionStorage.removeItem(`repomind.impact.${analysis.analysis_id}`)
      if (sessionStorage.getItem("repomind.latestImpactResult") === JSON.stringify(result)) {
        sessionStorage.removeItem("repomind.latestImpactResult")
      }
    }
    setResult(null)
    setResultOrigin(null)
    setLastOperation(null)
    setStaleResultNotice(null)
  }

  if (!analysis) {
    return (
      <div className="max-w-6xl mx-auto px-6 py-12">
        <div className="rounded-xl border border-white/[0.08] bg-[#12121f] p-8 text-center">
          <Zap className="mx-auto mb-3 text-violet-400" />
          <div className="text-white font-semibold">No active repository analysis</div>
          <p className="text-sm text-gray-500 mt-2">Analyze a repository to load its supported graph entities here.</p>
        </div>
      </div>
    )
  }

  return (
    <div className="min-h-screen">
      <div className="border-b border-white/[0.08] bg-[#12121f]">
        <div className="max-w-6xl mx-auto px-6 py-6">
          <div className="flex min-w-0 items-center gap-3">
            <div className="w-8 h-8 shrink-0 rounded-lg flex items-center justify-center bg-violet-500/10 border border-violet-500/25">
              <Zap size={16} className="text-violet-400" />
            </div>
            <div className="min-w-0 flex-1">
              <h1 className="break-words text-xl font-bold text-white">Change Impact Analysis</h1>
              <p className="break-all text-xs font-mono text-gray-500">{analysis.owner}/{analysis.name}</p>
              <p className="text-[11px] font-mono text-gray-600 break-all">
                Branch {analysis.default_branch} · Commit {analysis.coverage?.commit_id ?? "unavailable"}
                {" · Analysis "}{analysis.analysis_id ?? "unavailable"}
              </p>
              {result && (
                <p className="text-xs font-mono text-gray-600 break-all">
                  {resultOrigin === "previous" ? "Previous completed result" : "Completed result"}
                  {" · "}{formatRunTimestamp(result.created_at)}
                  {" · Run ID: "}{result.impact_id}
                  {" · Analysis: "}{result.source_analysis_id ?? "unavailable"}
                </p>
              )}
            </div>
          </div>
        </div>
      </div>

      <div className="mx-auto max-w-7xl min-w-0 px-4 py-6 sm:px-6 lg:px-8">
        {staleResultNotice && (
          <div className="mb-4 rounded-xl border border-amber-400/20 bg-amber-400/[0.06] p-4 text-sm text-amber-200">
            {staleResultNotice}
          </div>
        )}
        <div className="grid min-w-0 grid-cols-1 gap-6 lg:grid-cols-2">
          <div className="min-w-0 space-y-4">
            <div className="rounded-xl p-4 border border-white/[0.08] bg-[#12121f] space-y-3">
              <div className="text-xs font-mono uppercase tracking-widest text-gray-500">Repository entity</div>
              <div className="text-[11px] text-gray-600 break-words">
                Commit {analysis.coverage?.commit_id ?? "unavailable"}
                {" · "}{analysis.entity_graph.nodes.length} knowledge-graph entities
                {" · "}{analysis.entity_graph.edges.length} knowledge-graph relationships
              </div>
              <select
                value={entityTypeFilter}
                onChange={event => setEntityTypeFilter(event.target.value)}
                disabled={loading || entitiesLoading}
                className="w-full rounded-lg border border-white/[0.10] bg-[#0a0a0f] px-3 py-2 text-sm text-gray-200"
                aria-label="Filter entities by type"
              >
                <option value="all">All entity types</option>
                {[...new Set(entities.map(entity => entity.entity_type))].sort().map(type => (
                  <option key={type} value={type}>{type}</option>
                ))}
              </select>
              <input
                value={search}
                onChange={event => setSearch(event.target.value)}
                disabled={loading}
                placeholder="Search name or file path"
                className="w-full rounded-lg border border-white/[0.10] bg-[#0a0a0f] px-3 py-2 text-sm text-gray-200"
              />
              <select
                value={selectedId}
                onChange={event => {
                  setSelectedId(event.target.value)
                  markResultPrevious()
                }}
                disabled={entitiesLoading || loading || entities.length === 0}
                className="w-full rounded-lg border border-white/[0.10] bg-[#0a0a0f] px-3 py-2.5 text-sm text-gray-200"
              >
                {entities.length === 0 && <option value="">{entitiesLoading ? "Loading graph entities…" : "No supported graph entities"}</option>}
                {entities.length > 0 && filteredEntities.length === 0 && (
                  <option value="">No entities match the current search or type filter</option>
                )}
                {filteredEntities.map(entity => (
                  <option key={entity.id} value={entity.id}>
                    {entity.entity_type}: {entity.name}
                  </option>
                ))}
              </select>
              {selectedId && (
                <div className="text-xs text-gray-500 font-mono break-words">
                  {entities.find(entity => entity.id === selectedId)?.file_path ?? "File path unavailable"}
                </div>
              )}
              {!entitiesLoading && entities.length === 0 && (
                <p className="text-xs leading-relaxed text-gray-500">This analysis contains no supported graph entities. Repository files may still be available in the analysis overview.</p>
              )}
              {entitiesLoading && <div className="text-xs text-gray-500">Loading entities from the active repository analysis…</div>}
            </div>

            <div className="rounded-xl p-4 border border-white/[0.08] bg-[#12121f] space-y-3">
              <div className="text-xs font-mono uppercase tracking-widest text-gray-500">Change configuration</div>
              <select
                value={changeType}
                onChange={event => {
                  setChangeType(event.target.value as typeof changeType)
                  markResultPrevious()
                }}
                disabled={loading}
                className="w-full rounded-lg border border-white/[0.10] bg-[#0a0a0f] px-3 py-2.5 text-sm text-gray-200"
              >
                <option value="modify">Modify</option>
                <option value="delete">Delete</option>
                <option value="rename">Rename</option>
                <option value="dependency_change">Dependency change</option>
              </select>
              <textarea
                value={description}
                onChange={event => {
                  setDescription(event.target.value)
                  markResultPrevious()
                }}
                disabled={loading}
                placeholder="Describe the proposed change"
                className="w-full min-h-20 rounded-lg border border-white/[0.10] bg-[#0a0a0f] px-3 py-2 text-sm text-gray-200"
              />
              {changeType === "rename" && (
                <div>
                  <input
                    value={renameTo}
                    onChange={event => {
                      setRenameTo(event.target.value)
                      markResultPrevious()
                    }}
                    disabled={loading}
                    placeholder={["file", "module"].includes(entities.find(entity => entity.id === selectedId)?.entity_type ?? "") ? "New repository-relative file path" : "New symbol name"}
                    className="w-full rounded-lg border border-white/[0.10] bg-[#0a0a0f] px-3 py-2 text-sm text-gray-200"
                  />
                  <p className="mt-1 text-[11px] text-gray-500">Incoming references are shown as unresolved unless the proposed change updates them.</p>
                </div>
              )}
              {changeType === "dependency_change" && (
                <div className="grid grid-cols-2 gap-2">
                  <select value={dependencyAction} onChange={event => { setDependencyAction(event.target.value as "add" | "remove"); markResultPrevious() }} disabled={loading} className="col-span-2 w-full rounded-lg border border-white/[0.10] bg-[#0a0a0f] px-3 py-2 text-sm text-gray-200">
                    <option value="add">Add dependency</option>
                    <option value="remove">Remove dependency</option>
                  </select>
                  <input value={dependencySource} onChange={event => { setDependencySource(event.target.value); markResultPrevious() }} disabled={loading} placeholder="Source component (recovered name)" className="min-w-0 rounded-lg border border-white/[0.10] bg-[#0a0a0f] px-3 py-2 text-sm text-gray-200" />
                  <input value={dependencyTarget} onChange={event => { setDependencyTarget(event.target.value); markResultPrevious() }} disabled={loading} placeholder="Target component (recovered name)" className="min-w-0 rounded-lg border border-white/[0.10] bg-[#0a0a0f] px-3 py-2 text-sm text-gray-200" />
                  <input value={baselineId} onChange={event => { setBaselineId(event.target.value); markResultPrevious() }} disabled={loading} placeholder="Baseline ID (optional)" className="col-span-2 min-w-0 rounded-lg border border-white/[0.10] bg-[#0a0a0f] px-3 py-2 text-sm text-gray-200" />
                </div>
              )}
              <details className="rounded-lg border border-white/[0.08] px-3 py-2 text-xs text-gray-400">
                <summary className="cursor-pointer text-gray-400">Advanced options</summary>
                <div className="mt-3 grid grid-cols-1 gap-2 sm:grid-cols-2">
                  <label className="text-xs text-gray-500">
                    Depth
                    <input type="number" min={1} max={10} value={depth} onChange={event => { setDepth(Number(event.target.value)); markResultPrevious() }} disabled={loading} className="mt-1 w-full rounded-lg border border-white/[0.10] bg-[#0a0a0f] px-3 py-2 text-sm text-gray-200" />
                  </label>
                  <label className="text-xs text-gray-500">
                    Relationships
                    <input value={relationshipFilter} onChange={event => { setRelationshipFilter(event.target.value); markResultPrevious() }} disabled={loading} placeholder="calls,imports" className="mt-1 w-full rounded-lg border border-white/[0.10] bg-[#0a0a0f] px-3 py-2 text-sm text-gray-200" />
                  </label>
                </div>
              </details>
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
              <button onClick={() => void run(false)} disabled={loading || entitiesLoading || !selectedEntityIsVisible || retrySecondsRemaining > 0} className="rounded-xl border border-violet-400/30 bg-violet-400/10 px-3 py-3 text-sm text-violet-300 disabled:opacity-50">
                Analyze impact
              </button>
              <button onClick={() => void run(true)} disabled={loading || entitiesLoading || !selectedEntityIsVisible || retrySecondsRemaining > 0 || (changeType === "rename" && !renameTo.trim()) || (changeType === "dependency_change" && (!dependencySource.trim() || !dependencyTarget.trim()))} className="btn-primary rounded-xl px-3 py-3 text-sm text-white flex items-center justify-center gap-2 disabled:opacity-50">
                {loading ? <Loader2 size={15} className="animate-spin" /> : <Zap size={15} />} Simulate
              </button>
            </div>
          </div>

          <div className="contents">
            {error && (
              <div className="lg:col-span-2 rounded-xl border border-red-400/20 bg-red-400/[0.06] p-4 text-sm text-red-300">
                <p>{error}</p>
                {retrySecondsRemaining > 0 && (
                  <p className="mt-2 text-xs text-red-200/80">Retry is available in {retrySecondsRemaining}s. No automatic retry will be sent.</p>
                )}
              </div>
            )}
            {loading && (
              <div className="lg:col-start-2 rounded-xl border border-white/[0.08] bg-[#12121f] p-8 flex items-center justify-center gap-3 text-sm text-gray-400">
                <Loader2 size={16} className="animate-spin text-violet-400" /> Calculating graph-backed impact
              </div>
            )}
            {!loading && !result && selectedId && (
              <div className="lg:col-start-2 rounded-xl border border-white/[0.08] bg-[#12121f] p-5" aria-label="Selected target before simulation">
                <div className="text-xs font-mono uppercase tracking-widest text-gray-500">Selected target · before simulation</div>
                <div className="mt-2 text-base font-semibold text-white break-words">
                  {entities.find(entity => entity.id === selectedId)?.name ?? selectedId}
                </div>
                <div className="mt-1 break-all font-mono text-xs text-gray-500">
                  {entities.find(entity => entity.id === selectedId)?.file_path ?? "File path unavailable"}
                </div>
                <p className="mt-3 text-sm text-gray-400">
                  No affected neighborhood is inferred until you run Analyze impact or Simulate. The resulting graph will use the returned simulation evidence.
                </p>
              </div>
            )}
            {result && (
              <>
                <div className="lg:col-start-2 min-w-0 rounded-xl p-5 border border-white/[0.08] bg-[#12121f]">
                  <div className="flex flex-wrap items-center justify-between gap-4">
                    <div className="grid min-w-0 flex-1 grid-cols-1 gap-2 sm:grid-cols-3">
                      {[
                        ["Overall Change Impact", result.risk.overall_score ?? result.risk.score, result.risk.level],
                        ["System Breakage Risk", result.risk.system_breakage?.score ?? result.risk.score, result.risk.system_breakage?.level ?? result.risk.level],
                        ["Functionality Loss Impact", result.risk.functionality_loss?.score ?? 0, result.risk.functionality_loss?.level ?? "low"],
                      ].map(([label, score, level]) => (
                        <div key={String(label)} className="rounded-lg border border-white/[0.08] bg-[#0a0a0f] px-3 py-3">
                          <div className="text-[10px] font-mono uppercase tracking-wide text-gray-500">{label}</div>
                          <div className="mt-1 flex items-baseline gap-1">
                            <span className="font-black text-3xl" style={{ color: RISK_COLORS[String(level)] ?? "#94a3b8" }}>{String(score)}</span>
                            <span className="text-xs text-gray-600">/ 100</span>
                          </div>
                          <div className="text-xs text-gray-400">{String(level)}</div>
                        </div>
                      ))}
                    </div>
                    <button onClick={clearResult} className="text-xs text-gray-500 flex items-center gap-1"><RefreshCw size={12} /> Clear</button>
                  </div>
                  <div className="mt-3 text-xs text-gray-500">
                    Confidence: <span className="font-semibold text-gray-300">{result.risk.confidence}</span>
                  </div>
                  {(result.change_description || result.rename_to) && (
                    <p className="mt-2 break-words text-xs text-gray-400">
                      {result.change_description || "Proposed change"}
                      {result.rename_to && <> · Rename target: <span className="font-mono text-violet-300">{result.rename_to}</span></>}
                    </p>
                  )}
                  <p className="mt-3 text-xs leading-relaxed text-gray-400">{result.risk.explanation}</p>
                  <p className="mt-3 rounded-lg border border-white/[0.06] bg-[#0a0a0f] p-3 text-sm leading-relaxed text-gray-300">
                    {impactConclusion(result)}
                  </p>
                  <div className="mt-3 grid grid-cols-2 gap-2 sm:grid-cols-4">
                    {[
                      ["Direct files", result.direct_affected_files?.length ?? findingFileCount(result.direct_impact)],
                      ["Indirect files", result.transitive_affected_files?.length ?? findingFileCount(result.transitive_impact)],
                      ["Affected symbols", affectedSymbolCount(result)],
                      ["Potential tests", result.potentially_affected_tests.length],
                    ].map(([label, value]) => (
                      <div key={label} className="rounded-lg border border-white/[0.06] px-3 py-2">
                        <div className="text-lg font-semibold text-white">{value}</div>
                        <div className="text-[10px] uppercase tracking-wide text-gray-500">{label}</div>
                      </div>
                    ))}
                  </div>
                  <div data-testid="score-breakdown" className="mt-4 min-w-0">
                    <div className="mb-2 text-xs font-semibold text-gray-300">Score breakdown</div>
                    <div className="space-y-4">
                      {[
                        {
                          title: "System Breakage Risk",
                          contributions: result.risk.system_breakage?.contributions
                            ?? result.risk.contributions.filter(item => item.factor in SYSTEM_BREAKAGE_FACTOR_LABELS),
                          labels: SYSTEM_BREAKAGE_FACTOR_LABELS,
                          testId: "system-breakage",
                        },
                        {
                          title: "Functionality Loss Impact",
                          contributions: result.risk.functionality_loss?.contributions
                            ?? result.risk.contributions.filter(item => item.factor in FUNCTIONALITY_LOSS_FACTOR_LABELS),
                          labels: FUNCTIONALITY_LOSS_FACTOR_LABELS,
                          testId: "functionality-loss",
                        },
                      ].map(group => (
                        <section key={group.testId} className="min-w-0">
                          <h4 className="mb-2 text-[11px] font-semibold text-gray-400">{group.title}</h4>
                          <div
                            data-testid={`score-breakdown-grid-${group.testId}`}
                            className="grid min-w-0 grid-cols-1 gap-3 md:grid-cols-2 xl:grid-cols-3"
                          >
                            {group.contributions.map(contribution => (
                              <details
                                key={contribution.factor}
                                data-testid={`score-factor-${contribution.factor}`}
                                className="group min-w-0 rounded-lg border border-white/[0.08] bg-[#0a0a0f] p-3"
                              >
                                <summary className="flex min-w-0 cursor-pointer list-none items-start justify-between gap-3 [&::-webkit-details-marker]:hidden">
                                  <span className="min-w-0 flex-1">
                                    <span className="block break-words text-sm font-medium leading-snug text-gray-200 [overflow-wrap:anywhere]">
                                      {factorLabel(contribution.factor, group.labels)}
                                    </span>
                                    <span
                                      aria-label={`Awarded ${contribution.points} of ${contribution.cap} points`}
                                      className="mt-2 block whitespace-nowrap font-mono text-sm font-semibold text-violet-300"
                                    >
                                      +{contribution.points} / {contribution.cap} points
                                    </span>
                                  </span>
                                  <ChevronDown
                                    aria-hidden="true"
                                    size={16}
                                    className="mt-0.5 shrink-0 text-gray-500 transition-transform group-open:rotate-180"
                                  />
                                </summary>
                                <div className="mt-3 min-w-0 border-t border-white/[0.06] pt-3">
                                  <p className="break-words text-[11px] leading-relaxed text-gray-400 [overflow-wrap:anywhere]">
                                    {contribution.rationale}
                                  </p>
                                  {contribution.evidence.length > 0
                                    ? (
                                      <ul className="mt-2 min-w-0 space-y-1">
                                        {contribution.evidence.map(item => (
                                          <li
                                            key={item}
                                            className="break-words font-mono text-[10px] leading-relaxed text-gray-500 [overflow-wrap:anywhere]"
                                          >
                                            {item}
                                          </li>
                                        ))}
                                      </ul>
                                    )
                                    : (
                                      <p className="mt-2 break-words text-[10px] text-gray-500 [overflow-wrap:anywhere]">
                                        No supporting evidence contributed to this factor.
                                      </p>
                                    )}
                                </div>
                              </details>
                            ))}
                          </div>
                        </section>
                      ))}
                    </div>
                  </div>
                  <details className="mt-3 rounded-lg border border-white/[0.06] px-3 py-2">
                    <summary className="cursor-pointer text-xs text-gray-400">Scoring formula and limitations</summary>
                    <p className="mt-2 break-words text-xs leading-relaxed text-gray-500">{result.risk.formula}</p>
                    {result.risk.limitations.map(item => <p key={item} className="mt-2 text-xs text-gray-500">{item}</p>)}
                  </details>
                </div>

                <div className="lg:col-span-2 min-w-0 rounded-xl p-5 border border-white/[0.08] bg-[#12121f]">
                  <div className="mb-3 flex min-w-0 items-center justify-between gap-3">
                    <div className="min-w-0 flex-1">
                      <div className="text-sm font-semibold text-white">Hypothetical impact graph</div>
                      <div className="break-words text-xs text-gray-500">Evidence-backed dependencies; the simulation does not modify the repository.</div>
                    </div>
                    <span className="rounded-full border border-violet-400/20 bg-violet-400/[0.06] px-2 py-1 text-[10px] font-mono text-violet-300">{result.change_type}</span>
                  </div>
                  <ImpactGraph
                    result={result}
                    onExpand={expandImpact}
                    canExpand={resultOrigin === "current" && depth < 10 && !loading}
                  />
                  {result.paths.length > 0 && (
                    <div className="mt-3 space-y-1">
                      {result.paths.slice(0, 8).map((path, index) => (
                        <div key={`${path.join("->")}-${index}`} className="rounded border border-white/[0.06] px-3 py-2 text-xs text-gray-400">
                          {path.map((entityId, entityIndex) => (
                            <span key={`${entityId}-${entityIndex}`} className="break-words [overflow-wrap:anywhere]">
                              {entityIndex > 0 ? " → " : ""}
                              {relationshipEntityLabel(entityId, null, relationshipEntityIndex(result))}
                            </span>
                          ))}
                        </div>
                      ))}
                    </div>
                  )}
                </div>

                {result.signature_compatibility.length > 0 && (
                  <div className="rounded-xl p-5 border border-white/[0.08] bg-[#12121f]">
                    <div className="text-sm font-semibold text-white mb-3">Signature compatibility</div>
                    <div className="space-y-2">
                      {result.signature_compatibility.map(finding => (
                        <div key={finding.id} className="rounded-lg border border-white/[0.06] p-3">
                          <div className="flex items-center justify-between gap-3">
                            <div className="text-sm text-gray-300">{finding.description}</div>
                            <span className="text-xs font-mono text-amber-300">{finding.status}</span>
                          </div>
                          <div className="mt-2 text-xs text-gray-500">
                            Confidence: {finding.confidence} · Caller: {finding.caller_name}
                            {finding.call_line ? ` · line ${finding.call_line}` : ""}
                          </div>
                          {finding.evidence.length > 0 && (
                            <div className="mt-2 flex flex-wrap gap-2">
                              {finding.evidence.map(item => <span key={item} className="rounded border border-white/[0.08] px-2 py-1 text-xs text-gray-500">{item}</span>)}
                            </div>
                          )}
                        </div>
                      ))}
                    </div>
                  </div>
                )}

                {result.dependency_simulation && (
                  <div className="rounded-xl p-5 border border-white/[0.08] bg-[#12121f]">
                    <div className="text-sm font-semibold text-white mb-3">Temporary dependency change</div>
                    <div className="break-words text-xs text-gray-400">
                      {result.dependency_simulation.source_file ?? result.dependency_simulation.source_component}
                      {" → "}{result.dependency_simulation.target_file ?? result.dependency_simulation.target_component}
                      {" "}({humanizeRelationshipType(result.dependency_simulation.relationship_type)})
                    </div>
                    <div className="mt-2 grid gap-2 sm:grid-cols-2 text-xs text-gray-500">
                      <div>Already exists: {result.dependency_simulation.already_exists ? "yes" : "no"}</div>
                      <div>Coupling change: {result.dependency_simulation.coupling_change}</div>
                      <div>Introduced cycle: {result.dependency_simulation.introduced_cycle ? "yes" : "no"}</div>
                      <div>
                        Dependency graph edges: {result.dependency_simulation.original_dependency_edge_count}
                        {" → "}{result.dependency_simulation.simulated_dependency_edge_count}
                      </div>
                    </div>
                    {result.introduced_cycle_paths.map(path => (
                      <div key={path.join("->")} className="mt-2 rounded-lg border border-red-400/20 bg-red-400/[0.05] px-3 py-2 text-xs text-red-300">
                        Cycle: {path.map((entityId, index) => (
                          <span key={`${entityId}-${index}`}>
                            {index > 0 ? " → " : ""}
                            {relationshipEntityLabel(entityId, null, relationshipEntityIndex(result))}
                          </span>
                        ))}
                      </div>
                    ))}
                  </div>
                )}

                <div className="lg:col-span-2 grid min-w-0 gap-4 md:grid-cols-2">
                  <div className="rounded-xl p-5 border border-white/[0.08] bg-[#12121f]">
                    <div className="text-sm font-semibold text-white mb-3">Direct impact ({result.direct_impact.length})</div>
                    <div className="space-y-2">
                      {result.direct_impact.length > 0
                        ? result.direct_impact.map(finding => <FindingCard key={finding.id} finding={finding} />)
                        : <p className="text-xs leading-relaxed text-gray-500">No direct dependents were found in the recovered graph.</p>}
                    </div>
                  </div>
                  <div className="rounded-xl p-5 border border-white/[0.08] bg-[#12121f]">
                    <div className="text-sm font-semibold text-white mb-3">Transitive impact ({result.transitive_impact.length})</div>
                    <div className="space-y-2">
                      {result.transitive_impact.length > 0
                        ? result.transitive_impact.map(finding => <FindingCard key={finding.id} finding={finding} />)
                        : <p className="text-xs leading-relaxed text-gray-500">No transitive dependents were found at the analyzed depth.</p>}
                    </div>
                  </div>
                </div>

                {(result.affected_symbols.length > 0 || result.owned_entities.length > 0) && (
                  <div className="lg:col-span-2 grid min-w-0 gap-4 md:grid-cols-2">
                    {result.affected_symbols.length > 0 && (
                      <div className="min-w-0 rounded-xl border border-white/[0.08] bg-[#12121f] p-5">
                        <div className="mb-3 text-sm font-semibold text-white">Affected source symbols ({result.affected_symbols.length})</div>
                        <div className="space-y-2">
                          {result.affected_symbols.map(finding => <FindingCard key={finding.id} finding={finding} />)}
                        </div>
                      </div>
                    )}
                    {result.owned_entities.length > 0 && (
                      <div className="min-w-0 rounded-xl border border-white/[0.08] bg-[#12121f] p-5">
                        <div className="mb-3 text-sm font-semibold text-white">Owned entities ({result.owned_entities.length})</div>
                        <p className="mb-3 text-xs leading-relaxed text-gray-500">These definitions belong to the selected file or class. Structural ownership is not counted as a caller dependency.</p>
                        <div className="max-h-80 space-y-2 overflow-auto">
                          {result.owned_entities.map(entity => (
                            <div key={entity.id} className="min-w-0 rounded-lg border border-white/[0.06] px-3 py-2">
                              <div className="break-words text-sm text-gray-200">{entity.name}</div>
                              <div className="mt-1 break-all font-mono text-[11px] text-gray-500">
                                {entity.entity_type} · {entity.file_path ?? "path unavailable"}
                                {entity.line_start ? `:${entity.line_start}` : " · line unavailable"}
                              </div>
                            </div>
                          ))}
                        </div>
                      </div>
                    )}
                  </div>
                )}

                {result.outgoing_dependencies.length > 0 && (
                  <div className="lg:col-span-2 rounded-xl border border-white/[0.08] bg-[#12121f] p-5">
                    <div className="mb-3 text-sm font-semibold text-white">Outgoing dependencies ({result.outgoing_dependencies.length})</div>
                    <p className="mb-3 text-xs text-gray-500">These are dependencies used by the selected entity; they are shown separately and do not count as incoming dependents.</p>
                    <div className="grid min-w-0 gap-2 md:grid-cols-2">
                      {result.outgoing_dependencies.map(relationship => (
                        <RelationshipEvidenceCard
                          key={relationship.id}
                          relationship={relationship}
                          result={result}
                          action="Outgoing dependency, not an incoming dependent"
                        />
                      ))}
                    </div>
                  </div>
                )}

                <div className="rounded-xl p-5 border border-white/[0.08] bg-[#12121f]">
                  <div className="flex items-center gap-2 text-sm font-semibold text-white mb-3"><AlertTriangle size={14} className="text-amber-400" /> Evidence and coverage</div>
                  <div className="grid gap-3 sm:grid-cols-2 text-xs text-gray-500">
                    <div>Analyzed source files: {result.coverage.analyzed_source_files}</div>
                    <div>AST files: {result.coverage.ast_analyzed_files}</div>
                    <div>Runtime configuration files: {result.coverage.runtime_config_files}</div>
                    <div>Dependency edges: {result.coverage.dependency_edges}</div>
                    <div>Graph relationships: {result.coverage.entity_relationships}</div>
                    <div>Graph coverage: {result.coverage.graph_coverage_percent == null ? "unavailable" : `${Math.round(result.coverage.graph_coverage_percent)}%`}</div>
                    <div>AST coverage: {result.coverage.ast_coverage_percent == null ? "unavailable" : `${Math.round(result.coverage.ast_coverage_percent)}%`}</div>
                    <div>Total impact graph: {result.coverage.impact_entity_count} entities · {result.coverage.impact_relationship_count} relationships</div>
                  </div>
                  {result.potentially_affected_tests.length > 0 && (
                    <div className="mt-3 text-xs text-gray-400">Potentially affected tests: {result.potentially_affected_tests.join(", ")}</div>
                  )}
                  {result.coverage.limitations.map(limit => <p key={limit} className="mt-2 text-xs text-gray-500">{limit}</p>)}
                  <div className="mt-3 rounded-lg border border-white/[0.06] px-3 py-3">
                    <div className="text-xs font-semibold text-gray-300">Startup assessment</div>
                    {result.startup_impact ? (
                      <>
                        <p className="mt-1 text-xs text-gray-400">
                          {result.startup_impact.role} · {result.startup_impact.status} · {result.startup_impact.confidence} confidence
                          {" · "}{result.startup_impact.significance_points} risk points
                        </p>
                        {result.startup_impact.evidence.map(item => <p key={item} className="mt-1 break-words text-xs text-gray-500">{item}</p>)}
                        {result.startup_impact.limitations.map(item => <p key={item} className="mt-1 text-xs text-amber-300">{item}</p>)}
                      </>
                    ) : (
                      <p className="mt-1 text-xs text-gray-500">Startup-role evidence is unavailable in this stored result.</p>
                    )}
                  </div>
                  {result.recommendations.map(recommendation => <p key={recommendation} className="mt-2 text-xs text-gray-400">• {recommendation}</p>)}
                  {result.architecture_consequences.map(item => <p key={item} className="mt-2 text-xs text-amber-300">{item}</p>)}
                </div>

                {result.simulation_graph && (
                  <div className="rounded-xl p-5 border border-white/[0.08] bg-[#12121f]">
                    <div className="text-sm font-semibold text-white mb-3">Simulation graph delta</div>
                    <div className="grid gap-2 sm:grid-cols-2 text-xs text-gray-500">
                      <div>Original graph: {result.simulation_graph.original_entity_count} entities · {result.simulation_graph.original_relationship_count} relationships</div>
                      <div>Simulated graph: {result.simulation_graph.simulated_entity_count} entities · {result.simulation_graph.simulated_relationship_count} relationships</div>
                      <div>Removed relationships: {result.simulation_graph.removed_relationships.length}</div>
                      <div>Removed entities: {result.simulation_graph.removed_entities?.length ?? "unavailable"}</div>
                      <div>Changed relationships: {result.simulation_graph.changed_relationships.length}</div>
                      <div>Newly unresolved references: {result.simulation_graph.newly_unresolved_references.length}</div>
                    </div>
                    {result.simulation_graph.removed_relationships.map((relationship, index) => (
                      <RelationshipEvidenceCard
                        key={`${relationship.id}-${index}`}
                        relationship={relationship}
                        result={result}
                        action="Removed by the simulated change"
                        tone="removed"
                      />
                    ))}
                    {(result.simulation_graph.removed_entities ?? []).slice(0, 12).map(entity => (
                      <div key={entity.id} className="mt-2 rounded border border-red-400/20 px-3 py-2 text-xs text-red-200 break-all">
                        Removed entity: {entity.entity_type} · {entity.file_path ?? "path unavailable"} · {entity.name}
                      </div>
                    ))}
                    {result.simulation_graph.newly_unresolved_references.map((relationship, index) => (
                      <RelationshipEvidenceCard
                        key={`${relationship.id}-${index}`}
                        relationship={relationship}
                        result={result}
                        action="Would be unresolved after the simulated change"
                        tone="unresolved"
                      />
                    ))}
                    {result.simulation_graph.changed_relationships.map((relationship, index) => (
                      <RelationshipEvidenceCard
                        key={`${relationship.id}-${index}`}
                        relationship={relationship}
                        result={result}
                        action="Hypothetical relationship change"
                        tone="hypothetical"
                      />
                    ))}
                  </div>
                )}
              </>
            )}
          </div>
        </div>
      </div>
    </div>
  )
}
