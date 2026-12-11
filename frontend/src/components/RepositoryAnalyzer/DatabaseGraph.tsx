import {
  useEffect,
  useMemo,
  useRef,
  useState,
  type PointerEvent as ReactPointerEvent,
} from "react"

import {
  AlertTriangle,
  ChevronDown,
  ChevronRight,
  Database,
  FileCode2,
  Loader2,
  RefreshCw,
  Search,
} from "lucide-react"

import type { RepositoryAnalysis } from "@/services/analysisApi"

import {
  analyzeDatabaseGraph,
  DatabaseGraphApiError,
  type DatabaseEdge,
  type DatabaseEvidence,
  type DatabaseGraphApiResponse,
  type DatabaseGraphResult,
  type DatabaseNode,
} from "@/services/databaseGraphApi"

const TABLE_WIDTH = 480

const TABLE_HEADER_HEIGHT = 92

const COLUMN_ROW_HEIGHT = 48

const ENTITY_WIDTH = 236

const ENTITY_HEIGHT = 108

const LAYER_GAP = 144

const CARD_GAP = 72

const COLORS: Record<string, string> = {
  DatabaseSystem: "#a78bfa",

  DatabaseInstance: "#818cf8",

  Schema: "#60a5fa",

  Table: "#38bdf8",

  View: "#22d3ee",

  Column: "#67e8f9",

  Collection: "#34d399",

  Document: "#4ade80",

  Field: "#86efac",

  EmbeddedDocument: "#a3e635",

  Entity: "#34d399",

  NodeLabel: "#c084fc",

  GraphNode: "#a78bfa",

  KeyPattern: "#fbbf24",

  Keyspace: "#f472b6",

  Measurement: "#fb7185",

  Index: "#f59e0b",

  Constraint: "#fb923c",

  Enum: "#2dd4bf",

  RepositoryModule: "#94a3b8",

  ApplicationService: "#cbd5e1",
}

const SENSITIVE_KEY =
  /(?:password|pwd|secret|token|api[_-]?key|access[_-]?key|private[_-]?key|client[_-]?secret|database[_-]?(?:url|uri)|connection[_-]?string)/i

const SENSITIVE_ASSIGNMENT =
  /\b(?:password|pwd|secret|token|api[_-]?key|access[_-]?key|private[_-]?key|client[_-]?secret|database[_-]?(?:url|uri)|connection[_-]?string)\b\s*[:=]\s*(?:"[^"]*"|'[^']*'|[^\s,;]+)/gi

const SENSITIVE_SQL_DEFAULT =
  /\b(?:password|pwd|secret|token|api[_-]?key|access[_-]?key|private[_-]?key|client[_-]?secret)\b\s+[a-z][a-z0-9_]*(?:\s*\([^)]*\))?\s+DEFAULT\s+(?:"[^"]*"|'[^']*'|[^\s,;]+)/gi

const CONNECTION_URI =
  /\b(?:mongodb(?:\+srv)?|postgres(?:ql)?|mysql|mariadb|mssql|oracle|redis(?:s)?|cockroachdb):\/\/[^\s"'<>]+/gi

const PRIVATE_PEM =
  /-----BEGIN (?:(?:RSA |EC |OPENSSH )?PRIVATE KEY|ENCRYPTED PRIVATE KEY|CERTIFICATE)-----[\s\S]*?(?:-----END (?:(?:RSA |EC |OPENSSH )?PRIVATE KEY|ENCRYPTED PRIVATE KEY|CERTIFICATE)-----|$)/gi

function displayText(value: string): string {
  return value

    .replace(PRIVATE_PEM, "<redacted PEM content>")

    .replace(SENSITIVE_ASSIGNMENT, "<redacted>")

    .replace(SENSITIVE_SQL_DEFAULT, "<redacted>")

    .replace(CONNECTION_URI, "<redacted connection string>")
}

function safePropertyValue(value: unknown): unknown {
  if (typeof value === "string") return displayText(value)

  if (Array.isArray(value)) return value.map(safePropertyValue)

  if (value && typeof value === "object") {
    return Object.fromEntries(
      Object.entries(value).map(([key, child]) => [
        key,

        SENSITIVE_KEY.test(key) ? "<redacted>" : safePropertyValue(child),
      ]),
    )
  }

  return value
}

function displayProperty(key: string, value: unknown): string {
  if (SENSITIVE_KEY.test(key)) return "<redacted>"

  if (typeof value !== "object" || value === null)
    return displayText(String(value))

  try {
    return displayText(JSON.stringify(safePropertyValue(value)))
  } catch {
    return "[value unavailable]"
  }
}

function visualColumnLabel(column: DatabaseNode): string {
  const label = displayText(column.label)
  const separator = label.lastIndexOf(".")
  return separator >= 0 ? label.slice(separator + 1) : label
}

function nodeColor(node: DatabaseNode): string {
  return (
    COLORS[node.node_type] ??
    (/mongo|firestore|document/i.test(node.technology)
      ? "#34d399"
      : /neo4j|graph|neptune/i.test(node.technology)
        ? "#c084fc"
        : /redis|key.?value/i.test(node.technology)
          ? "#fbbf24"
          : /cassandra|scylla|wide.?column/i.test(node.technology)
            ? "#f472b6"
            : /elastic|opensearch|influx|timescale/i.test(node.technology)
              ? "#fb7185"
              : "#7dd3fc")
  )
}

function isPartialCoverage(result: DatabaseGraphResult): boolean {
  const { coverage } = result

  return (
    coverage.status !== "completed" ||
    coverage.artifacts_parse_failed > 0 ||
    coverage.unsupported_patterns.length > 0 ||
    coverage.limitations.length > 0 ||
    result.capabilities.some(
      (capability) =>
        coverage.technologies_detected.includes(capability.technology) &&
        capability.limitations.length > 0,
    )
  )
}

function relationshipStatus(status: string): string {
  return status === "inferred" ? "Inferred · not confirmed" : status
}

function evidenceLines(evidence: DatabaseEvidence): string {
  if (evidence.line_start === null) return evidence.source_file

  return `${evidence.source_file}:${evidence.line_start}${
    evidence.line_end && evidence.line_end !== evidence.line_start
      ? `-${evidence.line_end}`
      : ""
  }`
}

type GraphView = "erd" | "details"

interface GraphCard {
  node: DatabaseNode

  columns: DatabaseNode[]
}

interface GraphEdgeRoute {
  edge: DatabaseEdge

  sourceId: string

  targetId: string
}

interface GraphPosition {
  x: number
  y: number
  width: number
  height: number
}

interface GraphLayout {
  positions: Map<string, GraphPosition>
  width: number
  height: number
}

const CONTEXT_NODE_TYPES = new Set([
  "DatabaseSystem",
  "DatabaseInstance",
  "Schema",
])

const CONTAINMENT_RELATIONSHIPS = new Set([
  "HAS_COLUMN",
  "PRIMARY_KEY",
  "UNIQUE",
])

function isContainmentRelationship(edge: DatabaseEdge): boolean {
  return CONTAINMENT_RELATIONSHIPS.has(edge.relationship_type.toUpperCase())
}

function isForeignKeyRelationship(edge: DatabaseEdge): boolean {
  return (
    edge.evidence_status === "declared" &&
    (/foreign.?key|references/i.test(edge.relationship_type) ||
      edge.evidence.some(
        (item) =>
          item.declared && /foreign.?key|references/i.test(item.evidence_type),
      ))
  )
}

function getColumnParents(
  nodes: DatabaseNode[],
  edges: DatabaseEdge[],
): Map<string, string> {
  const nodesById = new Map(nodes.map((node) => [node.id, node]))

  const parents = new Map<string, string>()

  for (const edge of edges) {
    if (edge.relationship_type.toUpperCase() !== "HAS_COLUMN") continue

    const source = nodesById.get(edge.source)

    const target = nodesById.get(edge.target)

    if (source?.node_type === "Table" && target?.node_type === "Column") {
      parents.set(target.id, source.id)
    } else if (
      target?.node_type === "Table" &&
      source?.node_type === "Column"
    ) {
      parents.set(source.id, target.id)
    }
  }

  return parents
}

function layoutGraphCards(
  cards: GraphCard[],

  edges: GraphEdgeRoute[],

  collapsedTableIds: Set<string>,
): GraphLayout {
  if (cards.length === 0) {
    return { positions: new Map(), width: 900, height: 560 }
  }

  const cardIds = new Set(cards.map((card) => card.node.id))

  const indegree = new Map(cards.map((card) => [card.node.id, 0]))

  const outgoing = new Map(cards.map((card) => [card.node.id, [] as string[]]))

  for (const edge of edges) {
    if (
      !cardIds.has(edge.sourceId) ||
      !cardIds.has(edge.targetId) ||
      edge.sourceId === edge.targetId
    )
      continue

    outgoing.get(edge.sourceId)?.push(edge.targetId)

    indegree.set(edge.targetId, (indegree.get(edge.targetId) ?? 0) + 1)
  }

  const ranks = new Map(cards.map((card) => [card.node.id, 0]))

  const ready = cards

    .filter((card) => indegree.get(card.node.id) === 0)

    .map((card) => card.node.id)

    .sort()

  const processed = new Set<string>()

  while (ready.length > 0) {
    const sourceId = ready.shift()!

    if (processed.has(sourceId)) continue

    processed.add(sourceId)

    for (const targetId of outgoing.get(sourceId) ?? []) {
      ranks.set(
        targetId,
        Math.max(ranks.get(targetId) ?? 0, (ranks.get(sourceId) ?? 0) + 1),
      )

      const nextIndegree = (indegree.get(targetId) ?? 0) - 1

      indegree.set(targetId, nextIndegree)

      if (nextIndegree === 0) {
        ready.push(targetId)

        ready.sort()
      }
    }
  }

  const cardsById = new Map(cards.map((card) => [card.node.id, card]))

  const layers = new Map<number, GraphCard[]>()

  for (const card of cards) {
    const rank = processed.has(card.node.id)
      ? (ranks.get(card.node.id) ?? 0)
      : 0

    const layer = layers.get(rank) ?? []

    layer.push(card)

    layers.set(rank, layer)
  }

  const positions = new Map<string, GraphPosition>()

  let xOffset = 32

  let canvasHeight = 560

  for (const rank of [...layers.keys()].sort((a, b) => a - b)) {
    const layer = (layers.get(rank) ?? []).sort((a, b) =>
      a.node.label.localeCompare(b.node.label),
    )

    const columns = Math.min(3, layer.length)

    const rows = Math.ceil(layer.length / columns)

    const rowHeights = Array.from({ length: rows }, (_, row) => {
      return Math.max(
        ...layer.slice(row * columns, (row + 1) * columns).map((card) => {
          if (card.node.node_type !== "Table") return ENTITY_HEIGHT

          const expanded = !collapsedTableIds.has(card.node.id)

          return (
            TABLE_HEADER_HEIGHT +
            (expanded ? card.columns.length * COLUMN_ROW_HEIGHT : 0) +
            24
          )
        }),
      )
    })

    let yOffset = 32

    for (let row = 0; row < rows; row += 1) {
      const rowCards = layer.slice(row * columns, (row + 1) * columns)

      rowCards.forEach((card, column) => {
        const width =
          card.node.node_type === "Table" ? TABLE_WIDTH : ENTITY_WIDTH

        const height =
          card.node.node_type === "Table"
            ? TABLE_HEADER_HEIGHT +
              (!collapsedTableIds.has(card.node.id)
                ? card.columns.length * COLUMN_ROW_HEIGHT
                : 0) +
              24
            : ENTITY_HEIGHT

        positions.set(card.node.id, {
          x: xOffset + column * (TABLE_WIDTH + CARD_GAP),

          y: yOffset,

          width,

          height,
        })
      })

      yOffset += rowHeights[row] + CARD_GAP
    }

    canvasHeight = Math.max(canvasHeight, yOffset + 16)

    xOffset += columns * (TABLE_WIDTH + CARD_GAP) + LAYER_GAP - CARD_GAP
  }

  return {
    positions,

    width: Math.max(900, xOffset + 16),

    height: canvasHeight,
  }
}

function makeErrorState(error: unknown): string {
  if (error instanceof DatabaseGraphApiError) return error.message

  if (error instanceof Error && error.name !== "AbortError")
    return displayText(error.message)

  return "Database Graph could not be loaded. Retry the request."
}

function NodeDetails({
  node,

  edges,

  nodesById,

  onSelectEdge,
}: {
  node: DatabaseNode

  edges: DatabaseEdge[]

  nodesById: Map<string, DatabaseNode>

  onSelectEdge: (edge: DatabaseEdge) => void
}) {
  const related = edges.filter(
    (edge) => edge.source === node.id || edge.target === node.id,
  )

  const directChildren = related

    .filter((edge) => edge.source === node.id)

    .map((edge) => nodesById.get(edge.target))

    .filter((child): child is DatabaseNode => child !== undefined)

  const properties = Object.entries(node.properties).slice(0, 12)

  return (
    <div className="space-y-4">
      <div>
        <div
          className="text-[10px] font-mono uppercase tracking-[0.16em]"
          style={{ color: nodeColor(node) }}
        >
          {displayText(node.node_type)} · {displayText(node.technology)}
        </div>
        <h3 className="mt-2 break-words text-xl font-semibold text-white">
          {displayText(node.label)}
        </h3>
        <p className="mt-1 text-[11px] text-gray-500">
          {[
            node.instance_name && `Instance ${node.instance_name}`,

            node.database_name && `Database ${node.database_name}`,

            node.schema_name && `Schema ${node.schema_name}`,
          ]
            .filter((value): value is string => Boolean(value))
            .map(displayText)
            .join(" · ") || "Database identity not specified"}
        </p>
      </div>

      <div className="grid grid-cols-2 gap-3 text-xs">
        <div className="text-gray-500">
          Evidence status
          <strong className="block capitalize text-gray-200">
            {displayText(relationshipStatus(node.evidence_status))}
          </strong>
        </div>
        <div className="text-gray-500">
          Confidence
          <strong className="block capitalize text-gray-200">
            {displayText(node.evidence[0]?.confidence ?? "unknown")}
          </strong>
        </div>
        <div className="text-gray-500">
          Data type
          <strong className="block text-gray-200">
            {node.data_type ? displayText(node.data_type) : "—"}
          </strong>
        </div>
        <div className="text-gray-500">
          Required
          <strong className="block text-gray-200">
            {node.required === null ? "—" : node.required ? "Yes" : "No"}
          </strong>
        </div>
      </div>

      {(node.is_primary_key ||
        node.is_partition_key ||
        node.is_clustering_key ||
        node.is_unique) && (
        <div className="flex flex-wrap gap-1.5">
          {node.is_primary_key && (
            <span className="rounded border border-cyan-400/20 bg-cyan-400/[0.06] px-2 py-1 text-[10px] text-cyan-200">
              Primary key
            </span>
          )}
          {node.is_partition_key && (
            <span className="rounded border border-violet-400/20 bg-violet-400/[0.06] px-2 py-1 text-[10px] text-violet-200">
              Partition key
            </span>
          )}
          {node.is_clustering_key && (
            <span className="rounded border border-pink-400/20 bg-pink-400/[0.06] px-2 py-1 text-[10px] text-pink-200">
              Clustering key
            </span>
          )}
          {node.is_unique && (
            <span className="rounded border border-amber-400/20 bg-amber-400/[0.06] px-2 py-1 text-[10px] text-amber-200">
              Unique
            </span>
          )}
        </div>
      )}

      {directChildren.length > 0 && (
        <section>
          <h4 className="mb-2 text-[10px] font-mono uppercase tracking-widest text-cyan-300">
            Contained structures
          </h4>
          <div className="space-y-1">
            {directChildren.slice(0, 20).map((child) => (
              <div
                key={child.id}
                className="flex items-center justify-between gap-2 rounded-md border border-white/[0.05] px-2.5 py-1.5 text-xs"
              >
                <span className="break-all text-gray-200">
                  {displayText(child.label)}
                </span>
                <span className="shrink-0 text-[10px] text-gray-500">
                  {displayText(child.node_type)}
                  {child.data_type ? ` · ${displayText(child.data_type)}` : ""}
                </span>
              </div>
            ))}
            {directChildren.length > 20 && (
              <p className="text-[10px] text-gray-500">
                Showing 20 of {directChildren.length} contained entities.
              </p>
            )}
          </div>
        </section>
      )}

      {properties.length > 0 && (
        <section>
          <h4 className="mb-2 text-[10px] font-mono uppercase tracking-widest text-cyan-300">
            Properties
          </h4>
          <dl className="space-y-1.5">
            {properties.map(([key, value]) => (
              <div
                key={key}
                className="grid grid-cols-[minmax(0,1fr)_minmax(0,1.3fr)] gap-2 text-xs"
              >
                <dt className="break-all text-gray-500">{displayText(key)}</dt>
                <dd className="break-all text-gray-300">
                  {displayProperty(key, value)}
                </dd>
              </div>
            ))}
          </dl>
        </section>
      )}

      {related.length > 0 && (
        <section>
          <h4 className="mb-2 text-[10px] font-mono uppercase tracking-widest text-cyan-300">
            Relationships
          </h4>
          <div className="space-y-1.5">
            {related.slice(0, 12).map((edge) => {
              const outgoing = edge.source === node.id

              const other = nodesById.get(outgoing ? edge.target : edge.source)

              return (
                <button
                  type="button"
                  key={edge.id}
                  onClick={() => onSelectEdge(edge)}
                  className="block w-full rounded-md border border-white/[0.06] px-2.5 py-2 text-left hover:border-cyan-400/25"
                >
                  <span className="block text-xs text-gray-200">
                    {outgoing ? "→" : "←"} {displayText(edge.relationship_type)}
                  </span>
                  <span className="mt-1 block break-all text-[10px] text-gray-500">
                    {displayText(other?.label ?? "Unresolved endpoint")}
                  </span>
                  {edge.evidence_status === "inferred" && (
                    <span className="mt-1 inline-block text-[9px] text-amber-300">
                      Inferred · not confirmed
                    </span>
                  )}
                </button>
              )
            })}
          </div>
        </section>
      )}

      <EvidenceList evidence={node.evidence} />
    </div>
  )
}

function EvidenceList({ evidence }: { evidence: DatabaseEvidence[] }) {
  return (
    <section aria-label="Source evidence">
      <h4 className="mb-2 text-[10px] font-mono uppercase tracking-widest text-cyan-300">
        Source evidence
      </h4>
      {evidence.length === 0 ? (
        <p className="text-xs text-gray-500">
          No source evidence was returned.
        </p>
      ) : (
        <div className="space-y-2">
          {evidence.map((item, index) => (
            <div
              key={`${item.source_file}-${item.line_start}-${index}`}
              className="rounded-lg border border-white/[0.06] bg-white/[0.02] p-2.5"
            >
              <div className="flex items-start gap-2 text-[10px] text-cyan-200">
                <FileCode2 size={12} className="mt-0.5 shrink-0" />
                <span className="break-all">
                  {displayText(evidenceLines(item))}
                </span>
              </div>
              <div className="mt-1 text-[10px] text-gray-500">
                {displayText(item.evidence_type)} ·{" "}
                {displayText(item.detection_method)} ·{" "}
                {displayText(item.confidence)}
                {item.declared ? " · declared" : " · inferred"}
              </div>
              {item.excerpt && (
                <pre className="mt-2 max-h-32 overflow-auto whitespace-pre-wrap break-words rounded bg-black/20 p-2 text-[10px] leading-relaxed text-gray-400">
                  {displayText(item.excerpt)}
                </pre>
              )}
            </div>
          ))}
        </div>
      )}
    </section>
  )
}

function EdgeDetails({
  edge,
  nodesById,
}: {
  edge: DatabaseEdge
  nodesById: Map<string, DatabaseNode>
}) {
  const source = nodesById.get(edge.source)

  const target = nodesById.get(edge.target)

  return (
    <div className="space-y-4">
      <div>
        <div className="text-[10px] font-mono uppercase tracking-[0.16em] text-cyan-300">
          Relationship · {displayText(edge.technology)}
        </div>
        <h3 className="mt-2 break-words text-lg font-semibold text-white">
          {displayText(edge.relationship_type)}
        </h3>
      </div>
      <div className="rounded-lg border border-white/[0.06] bg-white/[0.02] p-3 text-xs">
        <div className="text-gray-500">Directed from</div>
        <div className="mt-1 break-all text-gray-100">
          {displayText(source?.label ?? edge.source)}
        </div>
        <div className="my-2 text-cyan-300">
          ↓{" "}
          {edge.cardinality
            ? displayText(edge.cardinality)
            : "direction from evidence"}{" "}
          ↓
        </div>
        <div className="text-gray-500">Directed to</div>
        <div className="mt-1 break-all text-gray-100">
          {displayText(target?.label ?? edge.target)}
        </div>
      </div>
      <div className="grid grid-cols-2 gap-3 text-xs">
        <div className="text-gray-500">
          Evidence status
          <strong className="block capitalize text-gray-200">
            {displayText(relationshipStatus(edge.evidence_status))}
          </strong>
        </div>
        <div className="text-gray-500">
          Confidence
          <strong className="block text-gray-200">
            {displayText(edge.evidence[0]?.confidence ?? "unknown")}
          </strong>
        </div>
      </div>
      {Object.keys(edge.properties).length > 0 && (
        <dl className="space-y-1.5">
          {Object.entries(edge.properties)
            .slice(0, 12)
            .map(([key, value]) => (
              <div key={key} className="grid grid-cols-2 gap-2 text-xs">
                <dt className="break-all text-gray-500">{displayText(key)}</dt>
                <dd className="break-all text-gray-300">
                  {displayProperty(key, value)}
                </dd>
              </div>
            ))}
        </dl>
      )}
      <EvidenceList evidence={edge.evidence} />
    </div>
  )
}

function PropertyList({ properties }: { properties: Record<string, unknown> }) {
  const entries = Object.entries(properties)

  if (entries.length === 0)
    return (
      <p className="text-xs text-gray-500">
        No additional metadata was extracted.
      </p>
    )

  return (
    <dl className="space-y-1.5">
      {entries.map(([key, value]) => (
        <div
          key={key}
          className="grid grid-cols-[minmax(0,1fr)_minmax(0,1.3fr)] gap-2 text-xs"
        >
          <dt className="break-all text-gray-500">{displayText(key)}</dt>
          <dd className="break-all text-gray-300">
            {displayProperty(key, value)}
          </dd>
        </div>
      ))}
    </dl>
  )
}

function TableDetails({
  table,

  columns,

  edges,

  nodesById,

  onSelectEdge,
}: {
  table: DatabaseNode

  columns: DatabaseNode[]

  edges: DatabaseEdge[]

  nodesById: Map<string, DatabaseNode>

  onSelectEdge: (edge: DatabaseEdge) => void
}) {
  const columnIds = new Set(columns.map((column) => column.id))

  const foreignKeyEdges = edges.filter(
    (edge) =>
      isForeignKeyRelationship(edge) &&
      (columnIds.has(edge.source) || columnIds.has(edge.target)),
  )

  const foreignKeyColumnIds = new Set(
    foreignKeyEdges.flatMap((edge) => [edge.source, edge.target]),
  )

  const relatedEdges = edges.filter(
    (edge) =>
      !isContainmentRelationship(edge) &&
      (edge.source === table.id ||
        edge.target === table.id ||
        columnIds.has(edge.source) ||
        columnIds.has(edge.target)),
  )

  return (
    <div className="space-y-5">
      <div>
        <div
          className="text-[10px] font-mono uppercase tracking-[0.16em]"
          style={{ color: nodeColor(table) }}
        >
          {displayText(table.technology)} · {displayText(table.node_type)}
        </div>
        <h3 className="mt-2 break-words text-lg font-semibold text-white">
          {displayText(table.label)}
        </h3>
        <p className="mt-1 break-words text-[11px] text-gray-500">
          {[
            table.instance_name && `Instance ${table.instance_name}`,
            table.database_name && `Database ${table.database_name}`,
            table.schema_name && `Schema ${table.schema_name}`,
          ]

            .filter((value): value is string => Boolean(value))

            .map(displayText)

            .join(" · ") || "Database identity not specified"}
        </p>
      </div>

      <div className="grid grid-cols-2 gap-3 text-xs">
        <div className="text-gray-500">
          Evidence status
          <strong className="block capitalize text-gray-200">
            {displayText(table.evidence_status)}
          </strong>
        </div>
        <div className="text-gray-500">
          Confidence
          <strong className="block capitalize text-gray-200">
            {displayText(table.evidence[0]?.confidence ?? "unknown")}
          </strong>
        </div>
      </div>

      <section>
        <h4 className="mb-2 flex items-center justify-between text-[10px] font-mono uppercase tracking-widest text-cyan-300">
          <span>Columns</span>
          <span className="text-gray-500">{columns.length} extracted</span>
        </h4>
        {columns.length === 0 ? (
          <p className="text-xs text-gray-500">
            No columns were extracted for this table.
          </p>
        ) : (
          <div className="max-h-56 space-y-1 overflow-y-auto pr-1">
            {columns.map((column) => (
              <div
                key={column.id}
                className="flex min-w-0 items-center gap-2 rounded-md border border-white/[0.05] px-3 py-2.5"
                title={`${displayText(column.label)} · ${displayText(column.data_type ?? "Type not extracted")}`}
              >
                <span className="min-w-0 flex-1 break-words text-[15px] leading-5 text-gray-100">
                  {visualColumnLabel(column)}
                </span>
                <span className="shrink-0 font-mono text-[12px] text-gray-300">
                  {column.data_type ? displayText(column.data_type) : "—"}
                </span>
                {column.is_primary_key && (
                  <span className="rounded border border-cyan-300/20 px-1 py-0.5 text-[8px] text-cyan-200">
                    PK
                  </span>
                )}
                {foreignKeyColumnIds.has(column.id) && (
                  <span className="rounded border border-violet-300/20 px-1 py-0.5 text-[8px] text-violet-200">
                    FK
                  </span>
                )}
              </div>
            ))}
          </div>
        )}
      </section>

      {Object.keys(table.properties).length > 0 && (
        <section>
          <h4 className="mb-2 text-[10px] font-mono uppercase tracking-widest text-cyan-300">
            Indexes & constraints
          </h4>
          <PropertyList properties={table.properties} />
        </section>
      )}

      {relatedEdges.length > 0 && (
        <section>
          <h4 className="mb-2 text-[10px] font-mono uppercase tracking-widest text-cyan-300">
            Relationships
          </h4>
          <div className="space-y-1.5">
            {relatedEdges.map((edge) => {
              const source = nodesById.get(edge.source)

              const target = nodesById.get(edge.target)

              return (
                <button
                  type="button"
                  key={edge.id}
                  onClick={() => onSelectEdge(edge)}
                  className="block w-full rounded-md border border-white/[0.06] px-2.5 py-2 text-left hover:border-cyan-400/25"
                >
                  <span className="block break-words text-xs text-gray-200">
                    {displayText(edge.relationship_type)}
                    {edge.cardinality
                      ? ` · ${displayText(edge.cardinality)}`
                      : ""}
                  </span>
                  <span className="mt-1 block break-all text-[10px] text-gray-500">
                    {displayText(source?.label ?? edge.source)} →{" "}
                    {displayText(target?.label ?? edge.target)}
                  </span>
                  <span
                    className={`mt-1 block text-[9px] ${
                      edge.evidence_status === "inferred"
                        ? "text-amber-300"
                        : "text-gray-500"
                    }`}
                  >
                    {displayText(relationshipStatus(edge.evidence_status))}
                  </span>
                </button>
              )
            })}
          </div>
        </section>
      )}

      <EvidenceList evidence={table.evidence} />
    </div>
  )
}

function TableColumnGraph({
  table,
  columns,
  selectedColumnId,
  foreignKeyColumnIds,
  onSelectColumn,
}: {
  table: DatabaseNode
  columns: DatabaseNode[]
  selectedColumnId: string | null
  foreignKeyColumnIds: Set<string>
  onSelectColumn: (column: DatabaseNode | null) => void
}) {
  const viewportRef = useRef<HTMLDivElement>(null)
  const dragging = useRef(false)
  const lastPointer = useRef({ x: 0, y: 0 })
  const [viewportWidth, setViewportWidth] = useState(900)
  const [viewportHeight, setViewportHeight] = useState(420)
  const [zoom, setZoom] = useState(1)
  const [pan, setPan] = useState({ x: 0, y: 0 })
  const graphWidth = Math.max(1200, viewportWidth)
  const graphHeight = Math.max(760, viewportHeight)
  const columnWidth = 220
  const columnHeight = 78
  const tableWidth = 260
  const tableHeight = 82
  const centerX = graphWidth / 2
  const centerY = graphHeight / 2
  const ringCount =
    columns.length <= 8 ? 1 : columns.length <= 18 ? 2 : 3
  const ringCapacity = Math.ceil(columns.length / ringCount)
  const ringCounts = Array.from({ length: ringCount }, (_, ring) =>
    ring === ringCount - 1
      ? columns.length - ring * ringCapacity
      : Math.min(ringCapacity, columns.length - ring * ringCapacity),
  )
  const columnPositions = columns.map((column, index) => {
    let ring = 0
    let ringIndex = index
    let ringStart = 0
    for (let candidate = 0; candidate < ringCount; candidate += 1) {
      if (ringIndex < ringCounts[candidate]) {
        ring = candidate
        break
      }
      ringIndex -= ringCounts[candidate]
      ringStart += ringCounts[candidate]
    }
    const ringItems = ringCounts[ring]
    const angle = -Math.PI / 2 + (ringIndex * Math.PI * 2) / Math.max(1, ringItems)
    const ringStep = ringCount === 1 ? 0 : 110
    const ringX = Math.min(
      graphWidth * 0.44,
      330 + ring * ringStep,
    )
    const ringY = Math.min(
      graphHeight * 0.42,
      220 + ring * 82,
    )
    return {
      column,
      x: centerX + Math.cos(angle) * ringX - columnWidth / 2,
      y: centerY + Math.sin(angle) * ringY - columnHeight / 2,
    }
  })

  useEffect(() => {
    const viewport = viewportRef.current
    if (!viewport) return

    const updateSize = () => {
      const width = viewport.clientWidth
      if (width > 0) setViewportWidth(width)
      const height = viewport.clientHeight
      if (height > 0) setViewportHeight(height)
    }
    updateSize()
    const observer =
      typeof ResizeObserver === "undefined"
        ? null
        : new ResizeObserver(updateSize)
    observer?.observe(viewport)
    return () => observer?.disconnect()
  }, [])

  useEffect(() => {
    setZoom(1)
    setPan({ x: 0, y: 0 })
    dragging.current = false
  }, [table.id])

  const fitToView = () => {
    const viewport = viewportRef.current
    const width = viewport?.clientWidth ?? 900
    const height = viewport?.clientHeight ?? 440
    const bounds = columnPositions.reduce(
      (current, position) => ({
        left: Math.min(current.left, position.x),
        top: Math.min(current.top, position.y),
        right: Math.max(current.right, position.x + columnWidth),
        bottom: Math.max(current.bottom, position.y + columnHeight),
      }),
      {
        left: centerX - tableWidth / 2,
        top: centerY - tableHeight / 2,
        right: centerX + tableWidth / 2,
        bottom: centerY + tableHeight / 2,
      },
    )
    const boundsWidth = Math.max(1, bounds.right - bounds.left)
    const boundsHeight = Math.max(1, bounds.bottom - bounds.top)
    const nextZoomValue = Math.max(
      0.08,
      Math.min(1.2, (width - 48) / boundsWidth, (height - 48) / boundsHeight),
    )
    setZoom(nextZoomValue)
    const boundsCenterX = (bounds.left + bounds.right) / 2
    const boundsCenterY = (bounds.top + bounds.bottom) / 2
    setPan({
      x: width / 2 - boundsCenterX * nextZoomValue,
      y: height / 2 - boundsCenterY * nextZoomValue,
    })
  }

  const resetView = () => {
    fitToView()
  }

  useEffect(() => {
    fitToView()
  }, [table.id, viewportWidth, viewportHeight, columns.length])

  const zoomAroundViewportCenter = (factor: number) => {
    const viewport = viewportRef.current
    if (!viewport) {
      setZoom((value) => Math.max(0.08, Math.min(4, value * factor)))
      return
    }
    const pointX = viewport.clientWidth / 2
    const pointY = viewport.clientHeight / 2
    setZoom((current) => {
      const next = Math.max(0.08, Math.min(4, current * factor))
      setPan((currentPan) => ({
        x: pointX - (pointX - currentPan.x) * (next / current),
        y: pointY - (pointY - currentPan.y) * (next / current),
      }))
      return next
    })
  }

  const panStart = (event: ReactPointerEvent<HTMLDivElement>) => {
    if (
      event.button !== 0 ||
      (event.target as Element).closest("[data-table-graph-interactive]")
    ) {
      return
    }
    dragging.current = true
    lastPointer.current = { x: event.clientX, y: event.clientY }
    event.currentTarget.setPointerCapture?.(event.pointerId)
  }

  const panMove = (event: ReactPointerEvent<HTMLDivElement>) => {
    if (!dragging.current) return

    const deltaX = event.clientX - lastPointer.current.x
    const deltaY = event.clientY - lastPointer.current.y
    lastPointer.current = { x: event.clientX, y: event.clientY }

    setPan((current) => ({
      x: current.x + deltaX,
      y: current.y + deltaY,
    }))
  }

  return (
    <div
      ref={viewportRef}
      className="relative h-[520px] min-w-0 touch-none overflow-hidden rounded-xl border border-white/[0.07] bg-[#070a12] sm:h-[620px] xl:h-[680px]"
      aria-label={`Table columns graph for ${displayText(table.label)}`}
      onPointerDown={panStart}
      onPointerMove={panMove}
      onPointerUp={() => {
        dragging.current = false
      }}
      onPointerCancel={() => {
        dragging.current = false
      }}
    >
      <div
        className="absolute left-0 top-0 origin-top-left"
        data-table-graph="true"
        style={{
          width: graphWidth,
          height: graphHeight,
          transform: `translate3d(${pan.x}px, ${pan.y}px, 0) scale(${zoom})`,
        }}
      >
        <svg
          className="absolute inset-0 z-0"
          width={graphWidth}
          height={graphHeight}
          aria-hidden="true"
        >
          <circle cx={centerX} cy={centerY} r={3} fill="#67e8f9" opacity=".8" />
          {columnPositions.map(({ column, x, y }) => {
            const nodeCenterX = x + columnWidth / 2
            const nodeCenterY = y + columnHeight / 2
            const dx = nodeCenterX - centerX
            const dy = nodeCenterY - centerY
            const distance = Math.max(1, Math.sqrt(dx * dx + dy * dy))
            const startX = centerX + (dx / distance) * (tableWidth / 2)
            const startY = centerY + (dy / distance) * (tableHeight / 2)
            const endX = nodeCenterX - (dx / distance) * (columnWidth / 2)
            const endY = nodeCenterY - (dy / distance) * (columnHeight / 2)
            const bendX = startX + dx * 0.18
            const bendY = startY + dy * 0.18
            return (
              <path
                key={`${column.id}-link`}
                data-table-column-edge={column.id}
                d={`M ${startX} ${startY} Q ${bendX} ${bendY} ${endX} ${endY}`}
                fill="none"
                stroke="#67e8f9"
                strokeOpacity=".62"
                strokeWidth="1.25"
              />
            )
          })}
        </svg>
        <button
          type="button"
          data-table-graph-interactive="true"
          data-table-graph-table={table.id}
          onClick={() => onSelectColumn(null)}
          className="absolute z-10 rounded-full border-2 border-cyan-300/50 bg-[#101a28] px-4 py-3 text-center shadow-[0_0_28px_rgba(34,211,238,.12)]"
          style={{
            left: centerX - tableWidth / 2,
            top: centerY - tableHeight / 2,
            width: tableWidth,
            height: tableHeight,
          }}
        >
          <span className="block text-[12px] font-mono uppercase tracking-wider text-cyan-200">
            Table · {displayText(table.technology)}
          </span>
          <span className="mt-1 block break-words text-xl font-semibold text-white">
            {displayText(table.label)}
          </span>
        </button>
        {columnPositions.map(({ column, x, y }) => (
          <button
            type="button"
            key={column.id}
            data-table-graph-interactive="true"
            data-table-graph-column={column.id}
            aria-pressed={selectedColumnId === column.id}
            onClick={() => onSelectColumn(column)}
            title={`${displayText(column.label)} · ${displayText(column.data_type ?? "Type not extracted")}`}
            className={`absolute z-10 flex min-w-0 items-center gap-2 rounded-lg border px-3 py-2 text-left transition ${
              selectedColumnId === column.id
                ? "border-cyan-300/70 bg-cyan-300/[0.08]"
                : "border-white/[0.1] bg-[#0c101b] hover:border-cyan-300/40"
            }`}
            style={{ left: x, top: y, width: columnWidth, minHeight: columnHeight }}
          >
            <span className="min-w-0 flex-1">
              <span className="block break-words text-[15px] font-medium leading-5 text-gray-100">
                {visualColumnLabel(column)}
              </span>
              <span className="mt-1 block break-words font-mono text-[12px] text-gray-300">
                {column.data_type ? displayText(column.data_type) : "Type unknown"}
              </span>
            </span>
            <span className="flex shrink-0 gap-1">
              {column.is_primary_key && (
                <span className="rounded border border-cyan-300/20 px-1 py-0.5 text-[8px] text-cyan-200">
                  PK
                </span>
              )}
              {foreignKeyColumnIds.has(column.id) && (
                <span className="rounded border border-violet-300/20 px-1 py-0.5 text-[8px] text-violet-200">
                  FK
                </span>
              )}
            </span>
          </button>
        ))}
        {columns.length === 0 && (
          <p className="absolute left-6 right-6 top-36 text-center text-xs text-gray-500">
            No columns were extracted for this table.
          </p>
        )}
      </div>
    </div>
  )
}

function TableColumnDetails({
  table,
  column,
}: {
  table: DatabaseNode
  column: DatabaseNode | null
}) {
  if (!column) {
    return (
      <div className="space-y-4">
        <div>
          <p className="text-[12px] font-mono uppercase tracking-wider text-cyan-300">
            Table details
          </p>
          <h3 className="mt-2 break-words text-xl font-semibold text-white">
            {displayText(table.label)}
          </h3>
          <p className="mt-1 text-[12px] leading-5 text-gray-400">
            Select a column node to inspect its evidence and properties.
          </p>
        </div>
        {Object.keys(table.properties).length > 0 && (
          <section>
            <h4 className="mb-2 text-[10px] font-mono uppercase tracking-widest text-cyan-300">
              Indexes & constraints
            </h4>
            <PropertyList properties={table.properties} />
          </section>
        )}
        <EvidenceList evidence={table.evidence} />
      </div>
    )
  }

  return (
    <div className="space-y-4">
      <div>
        <p className="text-[12px] font-mono uppercase tracking-wider text-cyan-300">
          Column · {displayText(column.technology)}
        </p>
        <h3 className="mt-2 break-words text-xl font-semibold text-white">
          {visualColumnLabel(column)}
        </h3>
        <p className="mt-1 break-words text-[12px] leading-5 text-gray-400">
          {displayText(table.label)}
          {column.data_type ? ` · ${displayText(column.data_type)}` : ""}
        </p>
      </div>
      <div className="grid grid-cols-2 gap-3 text-xs">
        <div className="text-gray-500">
          Evidence status
          <strong className="block capitalize text-gray-200">
            {displayText(column.evidence_status)}
          </strong>
        </div>
        <div className="text-gray-500">
          Confidence
          <strong className="block text-gray-200">
            {displayText(column.evidence[0]?.confidence ?? "unknown")}
          </strong>
        </div>
        <div className="text-gray-500">
          Required
          <strong className="block text-gray-200">
            {column.required === null ? "Unknown" : column.required ? "Yes" : "No"}
          </strong>
        </div>
        <div className="text-gray-500">
          Key status
          <strong className="block text-gray-200">
            {column.is_primary_key ? "Primary key" : "Not declared"}
          </strong>
        </div>
      </div>
      {Object.keys(column.properties).length > 0 && (
        <section>
          <h4 className="mb-2 text-[10px] font-mono uppercase tracking-widest text-cyan-300">
            Defaults & constraints
          </h4>
          <PropertyList properties={column.properties} />
        </section>
      )}
      <EvidenceList evidence={column.evidence} />
    </div>
  )
}

function TableCard({
  card,

  position,

  selected,

  columnsCollapsed,

  foreignKeyColumnIds,

  matchingNodeIds,

  onSelect,

  onToggleColumns,
}: {
  card: GraphCard

  position: GraphPosition

  selected: boolean

  columnsCollapsed: boolean

  foreignKeyColumnIds: Set<string>

  matchingNodeIds: Set<string>

  onSelect: () => void

  onToggleColumns: () => void
}) {
  const table = card.node

  return (
    <article
      data-database-node="true"
      data-node-type="Table"
      data-erd-table={table.id}
      data-erd-interactive="true"
      role="button"
      tabIndex={0}
      aria-label={`${displayText(table.label)}, table, ${displayText(table.technology)}`}
      title={`${displayText(table.label)} · ${displayText(table.technology)} · ${card.columns.length} columns`}
      onClick={onSelect}
      onKeyDown={(event) => {
        if (event.key === "Enter" || event.key === " ") {
          event.preventDefault()

          onSelect()
        }
      }}
      className={`absolute overflow-hidden rounded-xl border bg-[#0c101b] shadow-[0_16px_46px_rgba(0,0,0,.32)] transition-colors ${
        selected
          ? "border-cyan-300/70 ring-1 ring-cyan-300/20"
          : "border-white/[0.1] hover:border-cyan-300/40"
      }`}
      style={{
        left: position.x,
        top: position.y,
        width: position.width,
        minHeight: position.height,
      }}
    >
      <header className="border-b border-white/[0.07] bg-gradient-to-r from-cyan-400/[0.08] to-violet-400/[0.04] px-5 py-4">
        <div className="flex items-start justify-between gap-3">
          <div className="min-w-0">
            <h3 className="break-words text-xl font-semibold leading-7 text-white">
              {displayText(table.label)}
            </h3>
            <p className="mt-1 break-words font-mono text-[12px] leading-5 text-gray-300">
              {[table.schema_name, table.database_name, table.instance_name]

                .filter((value): value is string => Boolean(value))

                .map(displayText)

                .join(" · ") ||
                `${displayText(table.node_type)} · ${displayText(table.technology)}`}
            </p>
          </div>
          <span className="shrink-0 rounded border border-cyan-300/20 px-2 py-1 text-[12px] font-mono text-cyan-200">
            TABLE
          </span>
        </div>
      </header>
      {!columnsCollapsed && (
        <div className="divide-y divide-white/[0.045]">
          {card.columns.length === 0 ? (
            <p className="px-5 py-4 text-[12px] text-gray-400">
              No columns extracted
            </p>
          ) : (
            card.columns.map((column) => (
              <div
                key={column.id}
                data-erd-column={column.id}
                title={`${displayText(column.label)}${
                  column.data_type ? ` · ${displayText(column.data_type)}` : ""
                }`}
                className={`flex min-h-[48px] items-center gap-3 px-5 py-2.5 ${
                  matchingNodeIds.has(column.id) ? "bg-violet-400/[0.09]" : ""
                }`}
              >
                <span className="min-w-0 flex-1 break-words text-[15px] leading-6 text-gray-100">
                  {visualColumnLabel(column)}
                </span>
                <span className="max-w-[120px] shrink-0 break-words text-right font-mono text-[12px] text-gray-300">
                  {column.data_type ? displayText(column.data_type) : "—"}
                </span>
                <span className="flex min-w-[35px] justify-end gap-1">
                  {column.is_primary_key && (
                    <span
                      className="rounded border border-cyan-300/20 bg-cyan-300/[0.07] px-1 py-0.5 text-[8px] font-semibold text-cyan-200"
                      title="Primary key"
                    >
                      PK
                    </span>
                  )}
                  {foreignKeyColumnIds.has(column.id) && (
                    <span
                      className="rounded border border-violet-300/20 bg-violet-300/[0.07] px-1 py-0.5 text-[8px] font-semibold text-violet-200"
                      title="Declared foreign key"
                    >
                      FK
                    </span>
                  )}
                  {column.is_partition_key && (
                    <span
                      className="rounded border border-amber-300/20 bg-amber-300/[0.07] px-1 py-0.5 text-[8px] font-semibold text-amber-200"
                      title="Partition key"
                    >
                      P
                    </span>
                  )}
                  {column.is_clustering_key && (
                    <span
                      className="rounded border border-pink-300/20 bg-pink-300/[0.07] px-1 py-0.5 text-[8px] font-semibold text-pink-200"
                      title="Clustering key"
                    >
                      C
                    </span>
                  )}
                </span>
              </div>
            ))
          )}
        </div>
      )}
      <button
        type="button"
        data-erd-interactive="true"
        aria-label={`${
          columnsCollapsed ? "Expand" : "Collapse"
        } columns for ${displayText(table.label)}`}
        aria-expanded={!columnsCollapsed}
        onClick={(event) => {
          event.stopPropagation()

          onToggleColumns()
        }}
        className="flex w-full items-center justify-between border-t border-white/[0.06] px-5 py-3 text-[12px] text-gray-300 transition hover:bg-white/[0.035] hover:text-gray-100"
      >
        <span>
          {columnsCollapsed
            ? `Show ${card.columns.length} columns`
            : "Collapse columns"}
        </span>
        {columnsCollapsed ? (
          <ChevronRight size={12} />
        ) : (
          <ChevronDown size={12} />
        )}
      </button>
    </article>
  )
}

function EntityCard({
  node,

  position,

  selected,

  onSelect,
}: {
  node: DatabaseNode

  position: GraphPosition

  selected: boolean

  onSelect: () => void
}) {
  const color = nodeColor(node)

  return (
    <article
      data-database-node="true"
      data-node-type={node.node_type}
      data-erd-entity={node.id}
      data-erd-interactive="true"
      role="button"
      tabIndex={0}
      aria-label={`${displayText(node.label)}, ${displayText(node.node_type)}, ${displayText(node.technology)}`}
      title={`${displayText(node.label)} · ${displayText(node.node_type)} · ${displayText(node.technology)}`}
      onClick={onSelect}
      onKeyDown={(event) => {
        if (event.key === "Enter" || event.key === " ") {
          event.preventDefault()

          onSelect()
        }
      }}
      className={`absolute rounded-xl border bg-[#0c101b] p-4 shadow-[0_14px_38px_rgba(0,0,0,.28)] transition-colors ${
        selected
          ? "border-cyan-300/70 ring-1 ring-cyan-300/20"
          : "border-white/[0.1] hover:border-cyan-300/40"
      }`}
      style={{
        left: position.x,
        top: position.y,
        width: position.width,
        minHeight: position.height,
      }}
    >
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <h3 className="break-words text-sm font-semibold text-white">
            {displayText(node.label)}
          </h3>
          <p className="mt-1 break-words font-mono text-[9px] text-gray-500">
            {displayText(node.node_type)} · {displayText(node.technology)}
          </p>
        </div>
        <span
          className="h-2.5 w-2.5 shrink-0 rounded-sm"
          style={{ backgroundColor: color }}
        />
      </div>
      {node.data_type && (
        <p className="mt-3 break-words font-mono text-[10px] text-gray-400">
          {displayText(node.data_type)}
        </p>
      )}
      {(node.is_primary_key ||
        node.is_partition_key ||
        node.is_clustering_key ||
        node.is_unique) && (
        <div className="mt-3 flex flex-wrap gap-1">
          {node.is_primary_key && (
            <span className="rounded border border-cyan-300/20 px-1.5 py-0.5 text-[8px] text-cyan-200">
              PK
            </span>
          )}
          {node.is_partition_key && (
            <span className="rounded border border-amber-300/20 px-1.5 py-0.5 text-[8px] text-amber-200">
              Partition
            </span>
          )}
          {node.is_clustering_key && (
            <span className="rounded border border-pink-300/20 px-1.5 py-0.5 text-[8px] text-pink-200">
              Clustering
            </span>
          )}
          {node.is_unique && (
            <span className="rounded border border-emerald-300/20 px-1.5 py-0.5 text-[8px] text-emerald-200">
              Unique
            </span>
          )}
        </div>
      )}
    </article>
  )
}

function CoveragePanel({ result }: { result: DatabaseGraphResult }) {
  const partial = isPartialCoverage(result)

  return (
    <section
      className="rounded-xl border border-white/[0.07] bg-[#0b0b14] p-4"
      aria-label="Database Graph coverage"
    >
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h3 className="text-xs font-semibold text-gray-200">
            Coverage & warnings
          </h3>
          <p className="mt-1 text-[10px] text-gray-500">
            {displayText(result.repository)} · {displayText(result.branch)} ·{" "}
            {result.coverage.files_discovered} files discovered ·{" "}
            {result.coverage.artifacts_analyzed} artifacts analyzed
          </p>
        </div>
        <span
          className={`rounded border px-2 py-1 text-[10px] ${
            partial
              ? "border-amber-400/20 bg-amber-400/[0.06] text-amber-200"
              : "border-emerald-400/20 bg-emerald-400/[0.06] text-emerald-200"
          }`}
        >
          {partial ? "Partial coverage reported" : "Analysis completed"}
        </span>
      </div>

      <div className="mt-3 flex flex-wrap gap-1.5">
        {result.coverage.technologies_detected.length > 0 ? (
          result.coverage.technologies_detected.map((technology) => (
            <span
              key={technology}
              className="rounded-full border border-violet-400/20 bg-violet-400/[0.05] px-2.5 py-1 text-[10px] text-violet-200"
            >
              {displayText(technology)}
            </span>
          ))
        ) : (
          <span className="text-[10px] text-gray-500">
            No database technologies detected.
          </span>
        )}
      </div>

      <div className="mt-3 grid grid-cols-2 gap-2 sm:grid-cols-4">
        {[
          ["Entities", result.graph.nodes.length],
          ["Relationships", result.graph.edges.length],
          ["Conflicts", result.coverage.conflicts],
        ].map(([label, count]) => (
          <div
            key={label}
            className="rounded-lg border border-white/[0.05] px-3 py-2 text-[10px] text-gray-500"
          >
            {label}
            <strong className="mt-1 block font-mono text-sm text-gray-200">
              {count}
            </strong>
          </div>
        ))}
      </div>

      {Object.keys(result.coverage.per_technology).length > 0 && (
        <div className="mt-3 overflow-x-auto">
          <table className="w-full min-w-[380px] text-left text-[10px]">
            <thead className="text-gray-500">
              <tr>
                <th className="py-1.5 pr-3 font-medium">Technology</th>
                <th className="py-1.5 pr-3 font-medium">Entities</th>
                <th className="py-1.5 pr-3 font-medium">Relationships</th>
                <th className="py-1.5 font-medium">Confidence</th>
              </tr>
            </thead>
            <tbody>
              {Object.entries(result.coverage.per_technology).map(
                ([technology, metrics]) => (
                  <tr
                    key={technology}
                    className="border-t border-white/[0.05] text-gray-300"
                  >
                    <td className="py-2 pr-3">{displayText(technology)}</td>
                    <td className="py-2 pr-3">
                      {String(metrics.node_count ?? "—")}
                    </td>
                    <td className="py-2 pr-3">
                      {String(metrics.edge_count ?? "—")}
                    </td>
                    <td className="py-2">
                      {displayText(String(metrics.confidence ?? "unknown"))}
                    </td>
                  </tr>
                ),
              )}
            </tbody>
          </table>
        </div>
      )}

      {result.conflicts.length > 0 && (
        <div className="mt-3">
            <div>
              <h4 className="text-[10px] font-semibold text-amber-200">
                Conflicting declarations
              </h4>
              <ul className="mt-1 space-y-1 text-[10px] text-gray-400">
                {result.conflicts.slice(0, 8).map((conflict, index) => (
                  <li
                    key={`${conflict.kind}-${conflict.name}-${index}`}
                    className="break-words"
                  >
                    {displayText(conflict.kind)}: {displayText(conflict.name)} —{" "}
                    {displayText(conflict.description)}
                  </li>
                ))}
              </ul>
            </div>
        </div>
      )}

      {(result.coverage.artifacts_parse_failed > 0 ||
        result.coverage.unsupported_patterns.length > 0 ||
        result.coverage.limitations.some(
          (limitation) => !/dynamic database names|dynamic names/i.test(limitation),
        ) ||
        result.capabilities.some(
          (capability) =>
            result.coverage.technologies_detected.includes(
              capability.technology,
            ) &&
            capability.limitations.some(
              (limitation) =>
                !/dynamic database names|dynamic names/i.test(limitation),
            ),
        )) && (
        <div className="mt-3 flex items-start gap-2 rounded-lg border border-amber-400/15 bg-amber-400/[0.035] p-2.5 text-[10px] text-amber-100/80">
          <AlertTriangle size={13} className="mt-0.5 shrink-0 text-amber-300" />
          <div className="space-y-1">
            {[
              ...new Set([
                ...result.coverage.unsupported_patterns,

                ...result.coverage.limitations,

                ...result.capabilities

                  .filter((capability) =>
                    result.coverage.technologies_detected.includes(
                      capability.technology,
                    ),
                  )

                  .flatMap((capability) => capability.limitations),
              ]),
            ]
              .slice(0, 8)
              .filter(
                (limitation) =>
                  !/dynamic database names|dynamic names/i.test(limitation),
              )
              .map((limitation, index) => (
                <p key={`${limitation}-${index}`}>{displayText(limitation)}</p>
              ))}
            {result.coverage.artifacts_parse_failed > 0 && (
              <p>
                {result.coverage.artifacts_parse_failed} artifact(s) could not
                be parsed.
              </p>
            )}
          </div>
        </div>
      )}
    </section>
  )
}

export default function DatabaseGraph({
  analysis,
}: {
  analysis: RepositoryAnalysis
}) {
  const contextKey = JSON.stringify([
    analysis.analysis_id ?? null,

    `${analysis.owner}/${analysis.name}`.toLocaleLowerCase(),

    analysis.coverage?.branch || analysis.default_branch,

    analysis.coverage?.commit_id ?? null,
  ])

  const [requestState, setRequestState] = useState<{
    contextKey: string

    status: "loading" | "success" | "error"

    response?: DatabaseGraphApiResponse

    error?: string
  } | null>(null)

  const [retryToken, setRetryToken] = useState(0)

  const [query, setQuery] = useState("")

  const [technologyFilters, setTechnologyFilters] = useState<string[]>([])
  const [selectedNodeId, setSelectedNodeId] = useState<string | null>(null)
  const [selectedEdgeId, setSelectedEdgeId] = useState<string | null>(null)
  const [selectedColumnId, setSelectedColumnId] = useState<string | null>(null)

  const [viewMode, setViewMode] = useState<GraphView>("erd")
  const [collapsedTableIds, setCollapsedTableIds] = useState<Set<string>>(
    new Set(),
  )
  const [zoom, setZoom] = useState(1)
  const [pan, setPan] = useState({ x: 0, y: 0 })
  const [viewportSize, setViewportSize] = useState({ width: 0, height: 0 })

  const viewportRef = useRef<HTMLDivElement>(null)

  const dragging = useRef(false)

  const lastPointer = useRef({ x: 0, y: 0 })
  const lastAutoFitKey = useRef<string | null>(null)

  useEffect(() => {
    const controller = new AbortController()

    let active = true

    setSelectedNodeId(null)
    setSelectedEdgeId(null)
    setSelectedColumnId(null)
    setQuery("")

    setTechnologyFilters([])

    setViewMode("erd")

    setCollapsedTableIds(new Set())

    setZoom(1)
    setPan({ x: 0, y: 0 })
    setViewportSize({ width: 0, height: 0 })

    if (!analysis.analysis_id) {
      setRequestState({
        contextKey,

        status: "error",

        error:
          "The active analysis has no analysis ID. Run repository analysis again.",
      })

      return () => {
        active = false

        controller.abort()
      }
    }

    setRequestState({ contextKey, status: "loading" })

    void analyzeDatabaseGraph(analysis, controller.signal)

      .then((response) => {
        if (active) setRequestState({ contextKey, status: "success", response })
      })

      .catch((error) => {
        if (
          active &&
          !(error instanceof DOMException && error.name === "AbortError")
        ) {
          setRequestState({
            contextKey,
            status: "error",
            error: makeErrorState(error),
          })
        }
      })

    return () => {
      active = false

      controller.abort()
    }
  }, [analysis, contextKey, retryToken])

  const currentRequestState =
    requestState?.contextKey === contextKey ? requestState : null

  const status = currentRequestState?.status ?? "loading"

  const result =
    status === "success"
      ? (currentRequestState?.response?.result ?? null)
      : null

  const allNodes = result?.graph.nodes ?? []

  const allEdges = result?.graph.edges ?? []

  const technologies = [
    ...new Set(allNodes.map((node) => node.technology)),
  ].sort()

  const nodesById = useMemo(
    () => new Map(allNodes.map((node) => [node.id, node])),
    [allNodes],
  )

  const columnParentById = useMemo(
    () => getColumnParents(allNodes, allEdges),
    [allEdges, allNodes],
  )

  const filteredNodes = useMemo(() => {
    const normalizedQuery = query.trim().toLocaleLowerCase()

    return allNodes.filter((node) => {
      const matchesTechnology =
        technologyFilters.length === 0 ||
        technologyFilters.includes(node.technology)

      const searchable = [
        node.label,

        node.node_type,

        node.technology,

        node.database_name ?? "",

        node.instance_name ?? "",

        node.schema_name ?? "",

        JSON.stringify(node.properties),
      ]
        .join(" ")
        .toLocaleLowerCase()

      return (
        matchesTechnology && searchable.includes(normalizedQuery)
      )
    })
  }, [allNodes, query, technologyFilters])

  const filteredIds = useMemo(
    () => new Set(filteredNodes.map((node) => node.id)),
    [filteredNodes],
  )

  const tableCards = useMemo(() => {
    const allColumnsByTable = new Map<string, DatabaseNode[]>()

    for (const [columnId, tableId] of columnParentById) {
      const column = nodesById.get(columnId)

      if (!column) continue

      const columns = allColumnsByTable.get(tableId) ?? []

      columns.push(column)

      allColumnsByTable.set(tableId, columns)
    }

    return allNodes

      .filter((node) => node.node_type === "Table")

      .flatMap((table) => {
        const columns = (allColumnsByTable.get(table.id) ?? []).sort((a, b) =>
          a.label.localeCompare(b.label),
        )

        const tableMatches = filteredIds.has(table.id)

        const matchingColumns = columns.filter((column) =>
          filteredIds.has(column.id),
        )

        if (!tableMatches && matchingColumns.length === 0) return []

        return [{ node: table, columns }]
      })
  }, [allNodes, columnParentById, filteredIds, nodesById])

  const standaloneNodes = useMemo(
    () =>
      filteredNodes.filter(
        (node) =>
          node.node_type !== "Table" &&
          !columnParentById.has(node.id) &&
          !CONTEXT_NODE_TYPES.has(node.node_type),
      ),
    [columnParentById, filteredNodes],
  )

  const graphCards = useMemo<GraphCard[]>(
    () => [
      ...tableCards,

      ...standaloneNodes.map((node) => ({ node, columns: [] })),
    ],
    [standaloneNodes, tableCards],
  )

  const cardIds = useMemo(
    () => new Set(graphCards.map((card) => card.node.id)),
    [graphCards],
  )

  const graphEdges = useMemo<GraphEdgeRoute[]>(() => {
    const resolveCardId = (nodeId: string) =>
      columnParentById.get(nodeId) ?? nodeId

    return allEdges.flatMap((edge) => {
      if (isContainmentRelationship(edge)) return []

      const sourceId = resolveCardId(edge.source)

      const targetId = resolveCardId(edge.target)

      if (!cardIds.has(sourceId) || !cardIds.has(targetId)) return []

      return [{ edge, sourceId, targetId }]
    })
  }, [allEdges, cardIds, columnParentById])

  const layout = useMemo(
    () => layoutGraphCards(graphCards, graphEdges, collapsedTableIds),

    [collapsedTableIds, graphCards, graphEdges],
  )

  const positions = layout.positions

  const visibleNodeIds = useMemo(
    () =>
      new Set([
        ...graphCards.map((card) => card.node.id),

        ...graphCards.flatMap((card) =>
          card.columns.map((column) => column.id),
        ),
      ]),
    [graphCards],
  )

  const visibleForeignKeyColumnIds = useMemo(
    () =>
      new Set(
        allEdges

          .filter(isForeignKeyRelationship)

          .flatMap((edge) => [edge.source, edge.target])

          .filter((nodeId) => nodesById.get(nodeId)?.node_type === "Column"),
      ),
    [allEdges, nodesById],
  )

  const selectedNode = selectedNodeId
    ? (nodesById.get(selectedNodeId) ?? null)
    : null

  const selectedEdge =
    graphEdges.find((route) => route.edge.id === selectedEdgeId)?.edge ?? null

  const selectedNodeCardId = selectedNodeId
    ? (columnParentById.get(selectedNodeId) ?? selectedNodeId)
    : null

  const selectedTable =
    selectedNode?.node_type === "Table" ? selectedNode : null

  const selectedTableColumns = selectedTable
    ? allNodes

        .filter((node) => columnParentById.get(node.id) === selectedTable.id)

        .sort((a, b) => a.label.localeCompare(b.label))
    : []

  const activeEndpoints = selectedEdgeId
    ? new Set(
        graphEdges

          .filter((route) => route.edge.id === selectedEdgeId)

          .flatMap((route) => [route.sourceId, route.targetId]),
      )
    : selectedNodeCardId
      ? new Set([
          selectedNodeCardId,

          ...graphEdges.flatMap((route) =>
            route.sourceId === selectedNodeCardId
              ? [route.targetId]
              : route.targetId === selectedNodeCardId
                ? [route.sourceId]
                : [],
          ),
        ])
      : null

  const legendNodes = [
    ...new Map(
      graphCards.map((card) => [card.node.node_type, card.node]),
    ).values(),
  ].slice(0, 10)

  useEffect(() => {
    if (selectedNodeId && !visibleNodeIds.has(selectedNodeId))
      setSelectedNodeId(null)
    if (selectedColumnId && !visibleNodeIds.has(selectedColumnId))
      setSelectedColumnId(null)

    if (
      selectedEdgeId &&
      !graphEdges.some((route) => route.edge.id === selectedEdgeId)
    )
      setSelectedEdgeId(null)
  }, [
    graphEdges,
    selectedColumnId,
    selectedEdgeId,
    selectedNodeId,
    visibleNodeIds,
  ])

  const fitToView = () => {
    const bounds = viewportRef.current?.getBoundingClientRect()

    const width = bounds?.width || 900

    const height = bounds?.height || 560

    const nextZoom = Math.max(
      0.01,
      Math.min(
        1.2,
        (width - 48) / Math.max(1, layout.width),
        (height - 48) / Math.max(1, layout.height),
      ),
    )

    setZoom(nextZoom)

    setPan({
      x: (width - layout.width * nextZoom) / 2,
      y: (height - layout.height * nextZoom) / 2,
    })
  }

  const autoFitKey = JSON.stringify([
    contextKey,
    query,
    technologyFilters,
    viewMode,
    layout.width,
    layout.height,
    viewportSize.width,
    viewportSize.height,
  ])

  useEffect(() => {
    if (
      status === "success" &&
      viewMode === "erd" &&
      lastAutoFitKey.current !== autoFitKey
    ) {
      lastAutoFitKey.current = autoFitKey
      fitToView()
    }
  }, [autoFitKey, status, viewMode])

  useEffect(() => {
    const viewport = viewportRef.current
    if (!viewport || viewMode !== "erd") return

    const updateSize = () => {
      const bounds = viewport.getBoundingClientRect()
      setViewportSize({ width: bounds.width, height: bounds.height })
    }

    updateSize()
    const observer =
      typeof ResizeObserver === "undefined"
        ? null
        : new ResizeObserver(updateSize)
    observer?.observe(viewport)
    window.addEventListener("resize", updateSize)

    return () => {
      observer?.disconnect()
      window.removeEventListener("resize", updateSize)
    }
  }, [status, viewMode])

  const resetView = () => {
    setZoom(1)
    setPan({ x: 0, y: 0 })
  }

  const zoomAroundViewportCenter = (factor: number) => {
    const viewport = viewportRef.current
    const pointX = viewport?.clientWidth ? viewport.clientWidth / 2 : 450
    const pointY = viewport?.clientHeight ? viewport.clientHeight / 2 : 280
    setZoom((current) => {
      const next = Math.max(0.03, Math.min(4, current * factor))
      setPan((currentPan) => ({
        x: pointX - (pointX - currentPan.x) * (next / current),
        y: pointY - (pointY - currentPan.y) * (next / current),
      }))
      return next
    })
  }

  const toggleColumns = (tableId: string) => {
    setCollapsedTableIds((current) => {
      const next = new Set(current)

      if (next.has(tableId)) next.delete(tableId)
      else next.add(tableId)

      return next
    })
  }

  const panStart = (event: ReactPointerEvent<HTMLDivElement>) => {
    if (
      event.button !== 0 ||
      (event.target as Element).closest("[data-erd-interactive]")
    )
      return

    dragging.current = true

    lastPointer.current = { x: event.clientX, y: event.clientY }

    event.currentTarget.setPointerCapture?.(event.pointerId)
  }

  const panMove = (event: ReactPointerEvent<HTMLDivElement>) => {
    if (!dragging.current) return

    const deltaX = event.clientX - lastPointer.current.x
    const deltaY = event.clientY - lastPointer.current.y
    lastPointer.current = { x: event.clientX, y: event.clientY }

    setPan((current) => ({
      x: current.x + deltaX,
      y: current.y + deltaY,
    }))
  }

  const toggleFilter = (
    value: string,

    current: string[],

    update: (next: string[]) => void,
  ) => {
    update(
      current.includes(value)
        ? current.filter((item) => item !== value)
        : [...current, value],
    )

    setSelectedNodeId(null)

    setSelectedEdgeId(null)
    setSelectedColumnId(null)
  }

  if (status === "loading") {
    return (
      <div
        className="flex min-h-[420px] items-center justify-center rounded-xl border border-white/[0.06] bg-[#07070e]"
        role="status"
        aria-live="polite"
      >
        <div className="flex items-center gap-3 text-sm text-gray-400">
          <Loader2 size={18} className="animate-spin text-violet-400" />
          Analyzing database artifacts…
        </div>
      </div>
    )
  }

  if (status === "error") {
    const error =
      currentRequestState?.error ??
      "Loading the active repository Database Graph…"

    const expired = error?.toLocaleLowerCase().includes("expired")

    return (
      <div
        className="rounded-xl border border-amber-400/15 bg-[#0b0b14] p-6"
        role="alert"
      >
        <div className="flex items-start gap-3">
          <AlertTriangle size={18} className="mt-0.5 shrink-0 text-amber-300" />
          <div>
            <h2 className="text-sm font-semibold text-white">
              {expired
                ? "Analysis snapshot expired"
                : "Database Graph unavailable"}
            </h2>
            <p className="mt-1 text-xs leading-relaxed text-gray-400">
              {error}
            </p>
            {expired ? (
              <p className="mt-2 text-xs text-gray-500">
                Run repository analysis again to create a fresh snapshot.
              </p>
            ) : (
              <button
                type="button"
                onClick={() => setRetryToken((value) => value + 1)}
                className="mt-4 inline-flex items-center gap-2 rounded-lg border border-amber-400/20 px-3 py-2 text-xs text-amber-100 hover:bg-amber-400/[0.06]"
              >
                <RefreshCw size={13} />
                Retry
              </button>
            )}
          </div>
        </div>
      </div>
    )
  }

  if (!result) return null

  if (result.graph.nodes.length === 0) {
    return (
      <div className="space-y-4">
        <CoveragePanel result={result} />
        <div className="flex min-h-[320px] flex-col items-center justify-center rounded-xl border border-white/[0.06] bg-[#07070e] px-6 text-center">
          <Database size={26} className="text-gray-600" />
          <h2 className="mt-3 text-sm font-semibold text-gray-300">
            No database graph entities found
          </h2>
          <p className="mt-1 max-w-md text-xs leading-relaxed text-gray-500">
            The repository snapshot was analyzed, but no supported database
            structures could be extracted from the available evidence.
          </p>
          <button
            type="button"
            onClick={() => setRetryToken((value) => value + 1)}
            className="mt-4 inline-flex items-center gap-2 rounded-lg border border-white/[0.08] px-3 py-2 text-xs text-gray-300 hover:bg-white/[0.04]"
          >
            <RefreshCw size={13} />
            Retry
          </button>
        </div>
      </div>
    )
  }

  const visibleEntityCount = graphCards.reduce(
    (count, card) => count + 1 + card.columns.length,
    0,
  )

  const detailNode = selectedNode ?? graphCards[0]?.node ?? null

  const detailTable = detailNode?.node_type === "Table" ? detailNode : null

  const detailTableColumns = detailTable
    ? allNodes

        .filter((node) => columnParentById.get(node.id) === detailTable.id)

        .sort((a, b) => a.label.localeCompare(b.label))
    : []
  const selectedDetailColumn =
    detailTable &&
    selectedColumnId &&
    columnParentById.get(selectedColumnId) === detailTable.id
      ? (nodesById.get(selectedColumnId) ?? null)
      : null
  const detailTables = graphCards.filter(
    (card) => card.node.node_type === "Table",
  )

  return (
    <div
      className="w-full min-w-0 space-y-4 overflow-hidden"
      data-database-graph-context={contextKey}
    >
      <CoveragePanel result={result} />
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs font-mono text-gray-500">
          <span className="text-sm font-semibold text-gray-200">
            Database Graph
          </span>
          <span>
            {result.graph.nodes.length} entities · {result.graph.edges.length}{" "}
            extracted relationships
          </span>
          <span>
            Showing {visibleEntityCount} entities · {graphEdges.length} visual
            relationships
          </span>
          <span>Commit: {result.source_commit_id ?? "unknown"}</span>
        </div>
        <div
          className="flex flex-wrap gap-1 rounded-lg border border-white/[0.07] bg-[#0b0b14] p-1"
          role="group"
          aria-label="Database graph viewing modes"
        >
          {([
            ["erd", "ER Diagram"],
            ["details", "Table Details"],
          ] as const).map(([mode, label]) => (
            <button
              type="button"
              key={mode}
              aria-pressed={viewMode === mode}
              onClick={() => {
                setViewMode(mode)
                setSelectedEdgeId(null)
                setSelectedColumnId(null)
              }}
              className={`rounded-md px-3 py-2 text-[11px] transition ${
                viewMode === mode
                  ? "bg-violet-500/15 text-violet-200 ring-1 ring-violet-400/20"
                  : "text-gray-500 hover:text-gray-200"
              }`}
            >
              {label}
            </button>
          ))}
        </div>
      </div>

      <div className="flex flex-wrap items-center gap-2">
        <label className="relative min-w-[190px] flex-1">
          <Search
            size={14}
            className="absolute left-3 top-1/2 -translate-y-1/2 text-gray-500"
          />
          <input
            type="search"
            aria-label="Search database graph"
            value={query}
            onChange={(event) => {
              setQuery(event.target.value)
              setSelectedNodeId(null)
              setSelectedEdgeId(null)
              setSelectedColumnId(null)
            }}
            placeholder="Search entities, fields, schemas…"
            className="w-full rounded-lg border border-white/[0.07] bg-white/[0.04] py-2 pl-9 pr-3 text-xs text-gray-300 outline-none placeholder:text-gray-600"
          />
        </label>
        <span className="text-[10px] uppercase tracking-wider text-gray-500">
          Technology
        </span>
        <button
          type="button"
          aria-pressed={technologyFilters.length === 0}
          onClick={() => setTechnologyFilters([])}
          className={`rounded-md border px-2.5 py-2 text-xs ${
            technologyFilters.length === 0
              ? "border-violet-500/40 bg-violet-500/10 text-violet-300"
              : "border-white/[0.07] text-gray-500"
          }`}
        >
          All
        </button>
        {technologies.map((technology) => (
          <button
            type="button"
            key={technology}
            aria-pressed={technologyFilters.includes(technology)}
            onClick={() =>
              toggleFilter(technology, technologyFilters, setTechnologyFilters)
            }
            className={`rounded-md border px-2.5 py-2 text-xs ${
              technologyFilters.includes(technology)
                ? "border-violet-500/40 bg-violet-500/10 text-violet-300"
                : "border-white/[0.07] text-gray-500"
            }`}
          >
            {displayText(technology)}
          </button>
        ))}
      </div>

      {viewMode === "details" ? (
        <div
          className="grid min-w-0 gap-3 lg:grid-cols-[160px_minmax(520px,1fr)_280px]"
          aria-label="Database table details view"
        >
          <aside
            className="min-w-0 rounded-xl border border-white/[0.07] bg-[#0b0b14] p-3 lg:max-h-[680px] lg:overflow-y-auto"
            aria-label="Database tables"
          >
            <h3 className="px-2 py-2 text-[10px] font-mono uppercase tracking-widest text-gray-500">
              Tables · {detailTables.length}
            </h3>
            <div className="flex gap-1 overflow-x-auto xl:flex-col xl:overflow-x-hidden">
              {detailTables.map((card) => (
                <button
                  type="button"
                  key={card.node.id}
                  aria-pressed={detailNode?.id === card.node.id}
                  data-table-selector={card.node.id}
                  onClick={() => {
                    setSelectedNodeId(card.node.id)
                    setSelectedEdgeId(null)
                    setSelectedColumnId(null)
                  }}
                  className={`min-w-[150px] rounded-lg border px-3 py-2.5 text-left transition xl:min-w-0 xl:w-full ${
                    detailNode?.id === card.node.id
                      ? "border-violet-400/25 bg-violet-400/[0.07]"
                      : "border-transparent hover:bg-white/[0.035]"
                  }`}
                >
                  <span className="block break-words text-[15px] font-medium leading-5 text-gray-100">
                    {displayText(card.node.label)}
                  </span>
                  <span className="mt-1 block text-[12px] text-gray-400">
                    {card.columns.length} columns
                  </span>
                </button>
              ))}
              {detailTables.length === 0 && (
                <p className="px-2 py-3 text-xs text-gray-500">
                  No tables match these filters.
                </p>
              )}
            </div>
          </aside>
          {detailTable ? (
            <>
              <TableColumnGraph
                table={detailTable}
                columns={detailTableColumns}
                selectedColumnId={selectedDetailColumn?.id ?? null}
                foreignKeyColumnIds={visibleForeignKeyColumnIds}
                onSelectColumn={(column) => {
                  setSelectedColumnId(column?.id ?? null)
                }}
              />
              <aside
                className="min-w-0 max-h-[680px] overflow-y-auto rounded-xl border border-white/[0.07] bg-[#0b0b14] p-4"
                aria-label="Selected column details"
              >
                <TableColumnDetails
                  table={detailTable}
                  column={selectedDetailColumn}
                />
              </aside>
            </>
          ) : detailNode ? (
            <aside className="min-w-0 max-h-[460px] overflow-y-auto rounded-xl border border-white/[0.07] bg-[#0b0b14] p-4">
              <NodeDetails
                node={detailNode}
                edges={allEdges}
                nodesById={nodesById}
                onSelectEdge={(edge) => {
                  setSelectedEdgeId(edge.id)
                  setSelectedNodeId(null)
                }}
              />
            </aside>
          ) : (
            <p className="py-12 text-center text-xs text-gray-500 xl:col-span-2">
              No database entities match the current search and filters.
            </p>
          )}
        </div>
      ) : (
        <>
          <div
            className="flex flex-wrap items-center justify-between gap-3"
            aria-label="Database Graph legend"
          >
            <div className="flex flex-wrap items-center gap-x-4 gap-y-2 text-[10px] text-gray-500">
              <span className="font-mono uppercase tracking-wider text-gray-400">
                Legend
              </span>
              {legendNodes.map((node) => (
                <span
                  key={node.node_type}
                  className="inline-flex items-center gap-1.5"
                >
                  <i
                    className="h-2.5 w-2.5 rounded-sm"
                    style={{ backgroundColor: nodeColor(node) }}
                  />
                  {displayText(node.node_type)}
                </span>
              ))}
              <span className="inline-flex items-center gap-1.5">
                <i className="h-px w-4 bg-cyan-300" />
                Declared relationship
              </span>
              <span className="inline-flex items-center gap-1.5">
                <i className="h-px w-4 border-t border-dashed border-amber-300" />
                Inferred · not confirmed
              </span>
            </div>
          </div>

          <div className="grid min-w-0 gap-3 xl:grid-cols-[minmax(0,1fr)_320px]">
            <div
              ref={viewportRef}
              className="relative h-[440px] min-w-0 touch-none overflow-hidden overscroll-contain rounded-xl border border-white/[0.07] bg-[#070a12] sm:h-[520px] xl:h-[600px]"
              onPointerDown={panStart}
              onPointerMove={panMove}
              onPointerUp={() => {
                dragging.current = false
              }}
              onPointerCancel={() => {
                dragging.current = false
              }}
              onLostPointerCapture={() => {
                dragging.current = false
              }}
              aria-label="ER diagram canvas"
            >
              {!graphEdges.some((route) =>
                isForeignKeyRelationship(route.edge),
              ) && (
                <div
                  className="absolute left-3 top-14 z-20 rounded-md border border-white/[0.08] bg-[#0b0b14]/90 px-2.5 py-1.5 text-[10px] text-gray-400"
                  aria-label="Foreign key relationship status"
                >
                  No declared foreign-key relationships found.
                </div>
              )}
              {graphCards.length === 0 ? (
                <div className="flex h-full items-center justify-center px-6 text-center text-sm text-gray-500">
                  No database entities match the current search and filters.
                </div>
              ) : (
                <div
                  className="absolute left-0 top-0 origin-top-left"
                  style={{
                    width: layout.width,

                    height: layout.height,

                    transform: `translate3d(${pan.x}px, ${pan.y}px, 0) scale(${zoom})`,
                  }}
                  data-erd-graph="true"
                >
                  <svg
                    className="absolute left-0 top-0 z-0"
                    width={layout.width}
                    height={layout.height}
                    role="img"
                    aria-label="Database relationship connectors"
                  >
                    <defs>
                      <pattern
                        id="database-graph-grid"
                        width="28"
                        height="28"
                        patternUnits="userSpaceOnUse"
                      >
                        <path
                          d="M28 0H0V28"
                          fill="none"
                          stroke="rgba(124,58,237,.055)"
                        />
                      </pattern>
                      <marker
                        id="database-graph-arrow"
                        markerWidth="8"
                        markerHeight="8"
                        refX="7"
                        refY="3"
                        orient="auto"
                      >
                        <path d="M0 0L8 3L0 6Z" fill="#67e8f9" />
                      </marker>
                    </defs>
                    <rect
                      width={layout.width}
                      height={layout.height}
                      fill="url(#database-graph-grid)"
                    />
                    {graphEdges.map((route, index) => {
                      const source = positions.get(route.sourceId)

                      const target = positions.get(route.targetId)

                      if (!source || !target) return null

                      const sourceNode = nodesById.get(route.edge.source)

                      const targetNode = nodesById.get(route.edge.target)

                      const forward = target.x >= source.x + source.width

                      const backward = source.x >= target.x + target.width

                      const x1 = forward
                        ? source.x + source.width
                        : backward
                          ? source.x
                          : source.x + source.width / 2

                      const y1 =
                        forward || backward
                          ? source.y + source.height / 2
                          : source.y + source.height

                      const x2 = forward
                        ? target.x
                        : backward
                          ? target.x + target.width
                          : target.x + target.width / 2

                      const y2 =
                        forward || backward
                          ? target.y + target.height / 2
                          : target.y

                      const midX = (x1 + x2) / 2 + ((index % 3) - 1) * 12

                      const midY = (y1 + y2) / 2

                      const path =
                        forward || backward
                          ? `M ${x1} ${y1} H ${midX} V ${y2} H ${x2}`
                          : `M ${x1} ${y1} V ${midY} H ${x2} V ${y2}`

                      const label = displayText(
                        `${route.edge.relationship_type}${
                          route.edge.cardinality
                            ? ` · ${route.edge.cardinality}`
                            : ""
                        }`,
                      )

                      const active = selectedEdgeId === route.edge.id

                      const dim = Boolean(
                        activeEndpoints &&
                          !activeEndpoints.has(route.sourceId) &&
                          !activeEndpoints.has(route.targetId),
                      )

                      return (
                        <g
                          key={route.edge.id}
                          data-database-edge="true"
                          data-relationship-type={route.edge.relationship_type}
                          role="button"
                          tabIndex={0}
                          aria-label={`${label}: ${displayText(sourceNode?.label ?? route.edge.source)} to ${displayText(targetNode?.label ?? route.edge.target)}`}
                          onPointerDown={(event) => event.stopPropagation()}
                          onClick={(event) => {
                            event.stopPropagation()

                            setSelectedEdgeId(route.edge.id)

                            setSelectedNodeId(null)
                          }}
                          onKeyDown={(event) => {
                            if (event.key === "Enter" || event.key === " ") {
                              event.preventDefault()

                              setSelectedEdgeId(route.edge.id)

                              setSelectedNodeId(null)
                            }
                          }}
                          style={{ cursor: "pointer", opacity: dim ? 0.22 : 1 }}
                        >
                          <title>{`${label} · ${displayText(relationshipStatus(route.edge.evidence_status))} · ${displayText(sourceNode?.label ?? route.edge.source)} → ${displayText(targetNode?.label ?? route.edge.target)}`}</title>
                          <path
                            d={path}
                            fill="none"
                            stroke={
                              active
                                ? "#fff"
                                : route.edge.evidence_status === "inferred"
                                  ? "#fbbf24"
                                  : "#67e8f9"
                            }
                            strokeWidth={active ? 2.6 : 1.6}
                            strokeDasharray={
                              route.edge.evidence_status === "inferred"
                                ? "6 4"
                                : undefined
                            }
                            markerEnd="url(#database-graph-arrow)"
                          />
                          <path
                            d={path}
                            fill="none"
                            stroke="transparent"
                            strokeWidth="14"
                          />
                          <text
                            x={forward || backward ? midX : (x1 + x2) / 2}
                            y={forward || backward ? midY - 5 : midY}
                            textAnchor="middle"
                            fill={
                              route.edge.evidence_status === "inferred"
                                ? "#fcd34d"
                                : "#a5f3fc"
                            }
                            stroke="#070a12"
                            strokeWidth="5"
                            paintOrder="stroke"
                            fontSize="14"
                            fontFamily="JetBrains Mono"
                            pointerEvents="none"
                          >
                            {label}
                          </text>
                        </g>
                      )
                    })}
                  </svg>
                  {graphCards.map((card) => {
                    const position = positions.get(card.node.id)

                    if (!position) return null

                    const selected = selectedNodeCardId === card.node.id

                    if (card.node.node_type === "Table") {
                      return (
                        <TableCard
                          key={card.node.id}
                          card={card}
                          position={position}
                          selected={selected}
                          columnsCollapsed={collapsedTableIds.has(card.node.id)}
                          foreignKeyColumnIds={visibleForeignKeyColumnIds}
                          matchingNodeIds={filteredIds}
                          onSelect={() => {
                            setSelectedNodeId(card.node.id)
                            setSelectedEdgeId(null)
                          }}
                          onToggleColumns={() => toggleColumns(card.node.id)}
                        />
                      )
                    }

                    return (
                      <EntityCard
                        key={card.node.id}
                        node={card.node}
                        position={position}
                        selected={selected}
                        onSelect={() => {
                          setSelectedNodeId(card.node.id)
                          setSelectedEdgeId(null)
                        }}
                      />
                    )
                  })}
                </div>
              )}
            </div>

            <aside
              className="min-w-0 max-h-[660px] overflow-y-auto rounded-xl border border-white/[0.07] bg-[#0b0b14] p-4"
              aria-label="Database Graph details"
            >
              {selectedEdge ? (
                <EdgeDetails edge={selectedEdge} nodesById={nodesById} />
              ) : selectedTable ? (
                <TableDetails
                  table={selectedTable}
                  columns={selectedTableColumns}
                  edges={allEdges}
                  nodesById={nodesById}
                  onSelectEdge={(edge) => {
                    setSelectedEdgeId(edge.id)
                    setSelectedNodeId(null)
                  }}
                />
              ) : selectedNode ? (
                <NodeDetails
                  node={selectedNode}
                  edges={allEdges}
                  nodesById={nodesById}
                  onSelectEdge={(edge) => {
                    setSelectedEdgeId(edge.id)
                    setSelectedNodeId(null)
                  }}
                />
              ) : (
                <div className="flex min-h-48 flex-col items-center justify-center text-center">
                  <Database size={20} className="text-gray-600" />
                  <h3 className="mt-3 text-xs font-semibold text-gray-300">
                    Select a table or relationship
                  </h3>
                  <p className="mt-1 text-[10px] leading-relaxed text-gray-500">
                    Inspect verified columns, declared relationships, source
                    evidence, and confidence without assuming unsupported keys
                    or cardinality.
                  </p>
                </div>
              )}
            </aside>
          </div>
        </>
      )}
    </div>
  )
}
