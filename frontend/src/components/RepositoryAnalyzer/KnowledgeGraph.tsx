import { useEffect, useMemo, useRef, useState } from "react"
import type { EntityGraph, GraphEdge, GraphNode, RepositoryAnalysis, SourceFile } from "@/services/analysisApi"

type Depth = "1" | "2" | "all"
interface EntityView extends GraphNode { type: string; degree: number; x: number; y: number }
interface EdgeView extends GraphEdge { label: string }
interface EdgeGroup { source: string; target: string; edges: EdgeView[]; label: string }
const NODE_WIDTH = 184
const NODE_HEIGHT = 72
const NODE_GAP_X = 38
const NODE_GAP_Y = 34
const OVERVIEW_LIMIT = 16
const NEIGHBORHOOD_LIMIT = 20
const SEARCH_LIMIT = 32
type RepositoryGraphContext = Pick<RepositoryAnalysis, "owner" | "name" | "source_files" | "ast_analysis"> & Partial<Pick<RepositoryAnalysis, "analysis_id">>

const TYPE_LABELS: Record<string, string> = { class: "Classes", module: "Modules", function: "Functions", interface: "Interfaces", file: "Files", method: "Methods" }
const TYPE_COLORS: Record<string, string> = { file: "#06b6d4", module: "#8b5cf6", class: "#f59e0b", function: "#22c55e", method: "#a78bfa", interface: "#f472b6" }
const EDGE_COLORS: Record<string, string> = { contains: "#64748b", defines: "#22c55e", imports: "#8b5cf6", calls: "#06b6d4", uses: "#f59e0b", has_method: "#f59e0b", depends_on: "#06b6d4" }

function normalize(graph?: EntityGraph | null): { nodes: EntityView[]; edges: EdgeView[] } {
  const rawNodes = graph?.nodes ?? []
  const rawEdges = graph?.edges ?? []
  const degree = new Map<string, number>()
  rawEdges.forEach(edge => {
    degree.set(edge.source, (degree.get(edge.source) ?? 0) + 1)
    degree.set(edge.target, (degree.get(edge.target) ?? 0) + 1)
  })
  return {
    nodes: rawNodes.map(node => ({ ...node, type: node.node_type.toLowerCase(), degree: degree.get(node.id) ?? 0, x: 0, y: 0 })),
    edges: rawEdges.map(edge => ({ ...edge, label: edge.relationship })),
  }
}

function typeLabel(type: string) {
  return TYPE_LABELS[type] ?? `${type.charAt(0).toUpperCase()}${type.slice(1)}`
}

function collectNeighborhood(nodes: EntityView[], edges: EdgeView[], root: string, depth: Depth, limit = NEIGHBORHOOD_LIMIT) {
  if (depth === "all") return new Set(nodes.map(node => node.id))
  const selected = new Set([root])
  let frontier = new Set([root])
  for (let hop = 0; hop < Number(depth) && selected.size < limit; hop += 1) {
    const candidates = edges
      .filter(edge => frontier.has(edge.source) || frontier.has(edge.target))
      .map(edge => ({ edge, next: frontier.has(edge.source) ? edge.target : edge.source }))
      .filter(candidate => !selected.has(candidate.next))
      .sort((left, right) => (nodes.find(node => right.next === node.id)?.degree ?? 0) - (nodes.find(node => left.next === node.id)?.degree ?? 0)
        || left.edge.relationship.localeCompare(right.edge.relationship)
        || left.next.localeCompare(right.next))
    const nextFrontier = new Set<string>()
    candidates.forEach(({ next }) => {
      if (selected.size >= limit || selected.has(next)) return
      selected.add(next)
      nextFrontier.add(next)
    })
    frontier = nextFrontier
  }
  return selected
}

function layout(nodes: EntityView[], edges: EdgeView[], preferredRoot: string | null, maxColumns = 7, minWidth = 420) {
  if (nodes.length === 0) return { nodes: [] as EntityView[], width: 420, height: 300 }
  const byId = new Map(nodes.map(node => [node.id, node]))
  const root = (preferredRoot && byId.has(preferredRoot) ? byId.get(preferredRoot) : null)
    ?? [...nodes].sort((left, right) => right.degree - left.degree || left.label.localeCompare(right.label))[0]
  if (!root) return { nodes: [] as EntityView[], width: 420, height: 300 }

  const neighbors = new Map<string, Set<string>>()
  edges.forEach(edge => {
    if (!byId.has(edge.source) || !byId.has(edge.target)) return
    if (!neighbors.has(edge.source)) neighbors.set(edge.source, new Set())
    if (!neighbors.has(edge.target)) neighbors.set(edge.target, new Set())
    neighbors.get(edge.source)?.add(edge.target)
    neighbors.get(edge.target)?.add(edge.source)
  })
  const levels = new Map<string, number>([[root.id, 0]])
  const queue = [root.id]
  while (queue.length > 0) {
    const current = queue.shift()!
    for (const next of neighbors.get(current) ?? []) {
      if (levels.has(next)) continue
      levels.set(next, (levels.get(current) ?? 0) + 1)
      queue.push(next)
    }
  }

  const grouped = new Map<number, EntityView[]>()
  nodes.forEach(node => {
    const level = levels.get(node.id) ?? 0
    grouped.set(level, [...(grouped.get(level) ?? []), node])
  })
  const columnCount = Math.min(maxColumns, Math.max(1, Math.ceil(Math.sqrt(nodes.length))))
  const width = Math.max(minWidth, columnCount * (NODE_WIDTH + NODE_GAP_X) + 52)
  const positioned: EntityView[] = []
  let nextY = 28
  ;[...grouped.keys()].sort((left, right) => left - right).forEach(level => {
    const levelNodes = grouped.get(level) ?? []
    levelNodes.sort((left, right) => left.id === root.id ? -1 : right.id === root.id ? 1 : right.degree - left.degree || left.label.localeCompare(right.label))
    for (let offset = 0; offset < levelNodes.length; offset += columnCount) {
      const row = levelNodes.slice(offset, offset + columnCount)
      const rowWidth = row.length * NODE_WIDTH + Math.max(0, row.length - 1) * NODE_GAP_X
      const startX = Math.max(26, (width - rowWidth) / 2)
      row.forEach((node, index) => positioned.push({
        ...node,
        x: startX + index * (NODE_WIDTH + NODE_GAP_X),
        y: nextY,
      }))
      nextY += NODE_HEIGHT + NODE_GAP_Y
    }
    nextY += 24
  })
  return { nodes: positioned, width, height: Math.max(300, nextY + 10) }
}

function groupEdges(edges: EdgeView[]): EdgeGroup[] {
  const grouped = new Map<string, EdgeView[]>()
  edges.forEach(edge => {
    const key = `${edge.source}\u0000${edge.target}`
    grouped.set(key, [...(grouped.get(key) ?? []), edge])
  })
  return [...grouped.entries()].map(([key, group]) => {
    const [source, target] = key.split("\u0000")
    const relationships = [...new Set(group.map(edge => edge.relationship))]
    return { source, target, edges: group, label: relationships.join(" · ") }
  })
}

function filePathFor(node: EntityView, repository?: RepositoryGraphContext | null) {
  const candidates = [
    ...(repository?.source_files ?? []).map(file => file.path),
    ...(repository?.ast_analysis ?? []).map(file => file.path),
  ].filter((path, index, paths) => paths.indexOf(path) === index)
  const exact = candidates.filter(path => node.id.includes(path)).sort((left, right) => right.length - left.length)[0]
  if (exact) return exact
  if (node.type === "module") {
    const moduleId = node.id.slice("module:".length).toLowerCase()
    const normalizedMatch = candidates.find(path => path
      .replace(/\\/g, "/")
      .replace(/\.(?:[cm]?[jt]sx?|py)$/i, "")
      .replace(/\//g, ".")
      .toLowerCase() === moduleId)
    if (normalizedMatch) return normalizedMatch
    const moduleName = moduleId.split(".").pop()
    const basenameMatches = candidates.filter(path => path
      .replace(/\\/g, "/")
      .split("/")
      .pop()
      ?.replace(/\.(?:[cm]?[jt]sx?|py)$/i, "")
      .toLowerCase() === moduleName)
    if (basenameMatches.length === 1) return basenameMatches[0]
  }
  const prefix = `${node.type}:`
  if (node.id.startsWith(prefix)) {
    const suffix = node.id.slice(prefix.length)
    if (node.type === "file" || node.type === "module") return suffix
    const parts = suffix.split(":")
    return parts.length > 2 ? parts.slice(0, -2).join(":") : suffix
  }
  return node.id
}

function getSourceExcerpt(source?: SourceFile) {
  if (!source?.content) return null
  const leading = source.content.split(/\r?\n/).slice(0, 20)
  const excerpt: string[] = []
  let started = false
  for (const line of leading) {
    const trimmed = line.trim()
    if (!trimmed && !started) continue
    const isDocumentation = /^(#|\/\/|\/\*|\*|"""|''')/.test(trimmed)
    if (!isDocumentation && !started) break
    if (!isDocumentation && started) break
    started = true
    excerpt.push(trimmed)
    if (excerpt.length === 4) break
  }
  return excerpt.length > 0 ? excerpt.join(" ") : null
}

function explanationFor(node: EntityView, repository: RepositoryGraphContext | null | undefined) {
  const path = filePathFor(node, repository)
  const ast = repository?.ast_analysis?.find(item => item.path === path)
  if (node.type === "function") {
    const fn = ast?.function_details?.find(item => item.name === node.label)
    if (fn) return `Defines the “${fn.name}” function in this file${fn.parameters.length ? `; the parser recorded ${fn.parameters.length} input parameter(s)` : ""}.`
    return `The parser recovered a function named “${node.label}” in this file.`
  }
  if (node.type === "class") {
    const cls = ast?.class_details?.find(item => item.name === node.label)
    if (cls) return `Defines the “${cls.name}” class in this file${cls.methods.length ? `, with ${cls.methods.length} parser-recovered method(s)` : ""}.`
    return `The parser recovered a class named “${node.label}” in this file.`
  }
  if (node.type === "file") {
    const source = repository?.source_files?.find(item => item.path === path)
    return source ? `A ${source.language} source file included in this repository analysis.` : "A file represented in the extracted repository graph."
  }
  if (node.type === "module") {
    const sourceFile = repository?.source_files?.find(item => item.path === path)
    return ast
      ? `An analyzed ${ast.language} module at ${path}; the parser recovered ${ast.imports.length} imports, ${ast.functions.length} functions, and ${ast.classes.length} classes.`
      : sourceFile
        ? `An analyzed ${sourceFile.language} module at ${path}, represented in the extracted repository graph.`
        : `A module represented by ${path} in the extracted repository graph.`
  }
  return `A ${typeLabel(node.type).toLowerCase().replace(/s$/, "")} named “${node.label}” recovered from this repository.`
}

function relationshipText(edge: EdgeView, selectedId: string, nodeById: Map<string, EntityView>) {
  const outgoing = edge.source === selectedId
  const other = nodeById.get(outgoing ? edge.target : edge.source)
  return `${outgoing ? "Outgoing" : "Incoming"} · ${edge.label} · ${other?.label ?? (outgoing ? edge.target : edge.source)}`
}

export default function KnowledgeGraph({ graph, repository }: { graph?: EntityGraph | null; repository?: RepositoryGraphContext | null }) {
  const { nodes, edges } = useMemo(() => normalize(graph), [graph])
  const [query, setQuery] = useState("")
  const [typeFilter, setTypeFilter] = useState("all")
  const [depth, setDepth] = useState<Depth>("2")
  const [selectedId, setSelectedId] = useState<string | null>(null)
  const [hoveredId, setHoveredId] = useState<string | null>(null)
  const [zoom, setZoom] = useState(1)
  const [pan, setPan] = useState({ x: 0, y: 0 })
  const [viewportWidth, setViewportWidth] = useState(() => typeof window === "undefined" ? 1024 : window.innerWidth)
  const graphViewport = useRef<HTMLDivElement>(null)
  const dragging = useRef(false)
  const last = useRef({ x: 0, y: 0 })
  const overviewLimit = viewportWidth < 480 ? 4 : viewportWidth < 1024 ? 10 : OVERVIEW_LIMIT
  const neighborhoodLimit = viewportWidth < 480 ? 8 : viewportWidth < 1024 ? 14 : NEIGHBORHOOD_LIMIT
  const searchLimit = viewportWidth < 480 ? 12 : viewportWidth < 1024 ? 24 : SEARCH_LIMIT
  const availableTypes = [...new Set(nodes.map(node => node.type))].sort()
  const selected = nodes.find(node => node.id === selectedId) ?? null
  const filterMatches = nodes.filter(node =>
    (typeFilter === "all" || node.type === typeFilter)
    && node.label.toLowerCase().includes(query.trim().toLowerCase()),
  )
  const connectedMatches = filterMatches.filter(node => node.degree > 0)
  const initialRoot = [...connectedMatches].sort((left, right) => right.degree - left.degree || left.label.localeCompare(right.label))[0]
    ?? filterMatches[0]
    ?? nodes[0]
    ?? null

  let visibleIds = new Set<string>()
  if (selectedId) {
    visibleIds = collectNeighborhood(nodes, edges, selectedId, depth, neighborhoodLimit)
  } else if (query.trim() || typeFilter !== "all") {
    connectedMatches.forEach(match => {
      if (visibleIds.size >= searchLimit) return
      collectNeighborhood(nodes, edges, match.id, depth === "all" ? "1" : depth, searchLimit)
        .forEach(id => { if (visibleIds.size < searchLimit) visibleIds.add(id) })
    })
  } else if (depth === "all") {
    visibleIds = new Set(nodes.filter(node => node.degree > 0).map(node => node.id))
  } else if (initialRoot) {
    visibleIds = collectNeighborhood(nodes, edges, initialRoot.id, depth, overviewLimit)
  }
  const visibleNodes = nodes.filter(node => visibleIds.has(node.id) && node.degree > 0)
  const visibleEdges = edges.filter(edge => visibleIds.has(edge.source) && visibleIds.has(edge.target))
  const { nodes: laidOut, width: graphWidth, height: graphHeight } = layout(
    visibleNodes,
    visibleEdges,
    selectedId ?? initialRoot?.id ?? null,
    viewportWidth < 480 ? 1 : 7,
    viewportWidth < 480 ? 300 : 420,
  )
  const nodeById = new Map(laidOut.map(node => [node.id, node]))
  const groupedEdges = groupEdges(visibleEdges)
  const activeId = hoveredId ?? selectedId
  const connectedIds = activeId
    ? visibleEdges.flatMap(edge => edge.source === activeId ? [edge.target] : edge.target === activeId ? [edge.source] : [])
    : []
  const related = selectedId ? edges.filter(edge => edge.source === selectedId || edge.target === selectedId) : []
  const filteredOutCount = nodes.length - filterMatches.length
  const displayedMatchesCount = visibleNodes.filter(node => filterMatches.some(match => match.id === node.id)).length
  const matchingOutsideView = Math.max(0, connectedMatches.length - displayedMatchesCount)
  const isolatedMatches = filterMatches.filter(node => node.degree === 0)
  const selectedSource = selected ? repository?.source_files?.find(file => file.path === filePathFor(selected, repository)) : undefined
  const sourceExcerpt = selected ? getSourceExcerpt(selectedSource) : null
  const selectedAst = selected ? repository?.ast_analysis?.find(item => item.path === filePathFor(selected, repository)) : undefined

  useEffect(() => {
    setSelectedId(null)
    setHoveredId(null)
    setQuery("")
    setTypeFilter("all")
    setDepth("2")
    setZoom(1)
    setPan({ x: 0, y: 0 })
  }, [graph, repository?.analysis_id])

  useEffect(() => {
    const observedViewport = graphViewport.current
    const updateWidth = () => setViewportWidth(window.innerWidth)
    updateWidth()
    window.addEventListener("resize", updateWidth)
    const observer = observedViewport && typeof ResizeObserver !== "undefined"
      ? new ResizeObserver(updateWidth)
      : null
    if (observedViewport) observer?.observe(observedViewport)
    return () => {
      window.removeEventListener("resize", updateWidth)
      observer?.disconnect()
    }
  }, [])

  if (nodes.length === 0) {
    return <div className="relative flex h-[460px] items-center justify-center rounded-xl border border-white/[0.06] bg-[#07070e] text-sm text-gray-600">No knowledge graph entities available.</div>
  }

  const isolatedCount = nodes.filter(node => node.degree === 0).length
  const visibleEntityIds = new Set(laidOut.map(node => node.id))
  const canShowMore = depth !== "all" && !selectedId && !query.trim() && typeFilter === "all" && nodes.some(node => node.degree > 0 && !visibleEntityIds.has(node.id))

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs font-mono text-gray-500">
        <span className="text-sm text-gray-300">Knowledge Graph</span>
        <span>Total: {nodes.length} entities · {edges.length} relationships</span>
        <span>Showing: {laidOut.length} entities · {visibleEdges.length} relationships</span>
        <span>Filtered out: {filteredOutCount}</span>
        {matchingOutsideView > 0 && <span>Outside this view: {matchingOutsideView} connected entities</span>}
        {isolatedCount > 0 && <span>Isolated (not drawn): {isolatedCount}</span>}
      </div>
      <div className="flex flex-wrap items-center gap-2">
        <input value={query} onChange={event => { setQuery(event.target.value); setSelectedId(null) }} placeholder="Search all entities..." className="min-w-[190px] flex-1 rounded-lg border border-white/[0.07] bg-white/[0.04] px-3 py-2 text-xs text-gray-300 outline-none placeholder:text-gray-600" />
        <button type="button" onClick={() => { setTypeFilter("all"); setSelectedId(null) }} className={`rounded-md border px-2.5 py-2 text-xs ${typeFilter === "all" ? "border-violet-500/40 bg-violet-500/10 text-violet-300" : "border-white/[0.07] text-gray-500"}`}>All types</button>
        {availableTypes.map(type => <button type="button" key={type} onClick={() => { setTypeFilter(type); setSelectedId(null) }} className={`rounded-md border px-2.5 py-2 text-xs ${typeFilter === type ? "border-violet-500/40 bg-violet-500/10 text-violet-300" : "border-white/[0.07] text-gray-500"}`}>{typeLabel(type)}</button>)}
        <span className="ml-1 text-xs text-gray-600">Neighborhood:</span>
        {(["1", "2", "all"] as const).map(value => <button type="button" key={value} onClick={() => { setDepth(value); setSelectedId(null) }} className={`rounded-md border px-2.5 py-2 text-xs ${depth === value ? "border-cyan-500/40 bg-cyan-500/10 text-cyan-300" : "border-white/[0.07] text-gray-500"}`}>{value === "all" ? "All connected" : `${value} hop`}</button>)}
      </div>
      {canShowMore && (
        <p className="text-xs text-gray-500">Repository overview shows the most-connected area first. Search or choose “All connected” to explore the remaining entities.</p>
      )}
      {visibleNodes.length === 0 && (
        <div className="rounded-lg border border-cyan-400/15 bg-cyan-400/[0.04] px-4 py-3 text-xs text-gray-400">
          No connected entities match this view. {isolatedMatches.length > 0 ? `${isolatedMatches.length} matching isolated entities are available in the overview panel.` : "Try another search, entity type, or neighborhood depth."}
        </div>
      )}
      <div className="grid min-w-0 gap-4 lg:grid-cols-[minmax(0,1fr)_300px]">
        <div ref={graphViewport} className={`relative min-w-0 h-[600px] rounded-xl border border-white/[0.06] bg-[#07070e] ${viewportWidth < 480 ? "overflow-auto" : "overflow-hidden"}`}>
          <div className="absolute right-3 top-3 z-10 flex gap-1.5">
            <button type="button" aria-label="Zoom in" onClick={() => setZoom(value => Math.min(3, value * 1.2))} className="h-8 w-8 rounded-md border border-white/[0.1] bg-white/[0.06] text-gray-300">+</button>
            <button type="button" aria-label="Zoom out" onClick={() => setZoom(value => Math.max(.35, value / 1.2))} className="h-8 w-8 rounded-md border border-white/[0.1] bg-white/[0.06] text-gray-300">−</button>
            <button type="button" onClick={() => { setPan({ x: 0, y: 0 }); setZoom(1); if (graphViewport.current) { graphViewport.current.scrollLeft = 0; graphViewport.current.scrollTop = 0 } }} className="h-8 rounded-md border border-white/[0.1] bg-white/[0.06] px-2 text-xs text-gray-300">Fit to view</button>
          </div>
          <svg
            className="h-full w-full cursor-grab active:cursor-grabbing"
            style={viewportWidth < 480 ? { width: graphWidth, height: Math.max(600, graphHeight) } : undefined}
            viewBox={`0 0 ${graphWidth} ${graphHeight}`}
            preserveAspectRatio="xMidYMid meet"
            role="img"
            aria-label="Repository knowledge graph"
            onPointerDown={event => {
              if (viewportWidth < 480) return
              const target = event.target as Element
              if (!target.closest("[data-graph-background]")) return
              dragging.current = true
              last.current = { x: event.clientX, y: event.clientY }
              event.currentTarget.setPointerCapture?.(event.pointerId)
            }}
            onPointerMove={event => {
              if (!dragging.current) return
              const bounds = event.currentTarget.getBoundingClientRect()
              const scaleX = graphWidth / Math.max(1, bounds.width) / zoom
              const scaleY = graphHeight / Math.max(1, bounds.height) / zoom
              setPan(value => ({ x: value.x + (event.clientX - last.current.x) * scaleX, y: value.y + (event.clientY - last.current.y) * scaleY }))
              last.current = { x: event.clientX, y: event.clientY }
            }}
            onPointerUp={() => { dragging.current = false }}
            onPointerCancel={() => { dragging.current = false }}
            onWheel={event => { event.preventDefault(); setZoom(value => Math.max(.35, Math.min(3, value - event.deltaY * .001))) }}
          >
            <defs>
              <marker id="knowledge-arrow" markerWidth="8" markerHeight="8" refX="7" refY="3" orient="auto"><path d="M0,0 L8,3 L0,6 Z" fill="#64748b" /></marker>
              <pattern id="knowledge-grid" width="24" height="24" patternUnits="userSpaceOnUse"><path d="M24 0 L0 0 0 24" fill="none" stroke="rgba(124,58,237,.04)" /></pattern>
            </defs>
            <g transform={`translate(${pan.x},${pan.y}) scale(${zoom})`}>
              <rect data-graph-background="true" x="0" y="0" width={graphWidth} height={graphHeight} fill="url(#knowledge-grid)" />
              {groupedEdges.map((group, index) => {
                const source = nodeById.get(group.source)
                const target = nodeById.get(group.target)
                if (!source || !target) return null
                const active = activeId === group.source || activeId === group.target
                const dim = Boolean(activeId && !active)
                const color = EDGE_COLORS[group.edges[0].relationship] ?? "#64748b"
                const startX = source.x + NODE_WIDTH / 2
                const startY = source.y + NODE_HEIGHT / 2
                const endX = target.x + NODE_WIDTH / 2
                const endY = target.y + NODE_HEIGHT / 2
                const midX = (startX + endX) / 2
                const midY = (startY + endY) / 2
                const offset = index % 2 === 0 ? -12 : 12
                const labelVisible = groupedEdges.length <= 24 || active
                const labelWidth = Math.min(180, Math.max(42, group.label.length * 6 + 14))
                return (
                  <g data-entity-edge="true" key={`${group.source}-${group.target}`} opacity={dim ? .12 : 1}>
                    <path d={`M${startX},${startY} Q${midX + offset},${midY - offset} ${endX},${endY}`} fill="none" stroke={active ? color : "rgba(148,163,184,.48)"} strokeWidth={active ? 2.4 : 1.5} markerEnd="url(#knowledge-arrow)" />
                    {labelVisible && <g aria-label={`Relationship: ${group.label}`}>
                      <rect x={midX - labelWidth / 2} y={midY - 12} width={labelWidth} height="20" rx="5" fill="#080812" stroke="rgba(148,163,184,.25)" />
                      <text x={midX} y={midY + 2} textAnchor="middle" fill={active ? color : "#cbd5e1"} fontSize="9" fontFamily="JetBrains Mono">{group.label.length > 26 ? `${group.label.slice(0, 23)}...` : group.label}</text>
                    </g>}
                  </g>
                )
              })}
              {laidOut.map(node => {
                const active = node.id === activeId
                const connected = connectedIds.includes(node.id)
                const dim = Boolean(activeId && !active && !connected)
                const color = TYPE_COLORS[node.type] ?? "#94a3b8"
                const label = node.label.length > 27 ? `${node.label.slice(0, 24)}...` : node.label
                return (
                  <g
                    key={node.id}
                    data-entity-node="true"
                    transform={`translate(${node.x},${node.y})`}
                    onMouseEnter={() => setHoveredId(node.id)}
                    onMouseLeave={() => setHoveredId(null)}
                    onClick={() => {
                      if (selectedId === node.id) setSelectedId(null)
                      else {
                        setSelectedId(node.id)
                        if (depth === "all") setDepth("1")
                      }
                    }}
                    onKeyDown={event => {
                      if (event.key === "Enter" || event.key === " ") {
                        event.preventDefault()
                        setSelectedId(node.id === selectedId ? null : node.id)
                      }
                    }}
                    role="button"
                    tabIndex={0}
                    aria-label={`${node.label}, ${typeLabel(node.type)}, ${node.degree} relationships`}
                    style={{ cursor: "pointer", opacity: dim ? .2 : 1 }}
                  >
                    <title>{`${node.label} · ${node.type} · ${filePathFor(node, repository)}`}</title>
                    <rect width={NODE_WIDTH} height={NODE_HEIGHT} rx="8" fill="#0c0c17" stroke={active ? "#fff" : color} strokeWidth={active ? 2.5 : 1.3} />
                    <rect width={NODE_WIDTH} height="4" rx="3" fill={color} />
                    <text x="12" y="27" fill="white" fontSize="12" fontFamily="Inter" fontWeight="600">{label}</text>
                    <text x="12" y="48" fill={color} fontSize="10" fontFamily="JetBrains Mono">{typeLabel(node.type)} · {node.degree} links</text>
                    <text x="12" y="63" fill="#9ca3af" fontSize="9" fontFamily="JetBrains Mono">{filePathFor(node, repository).split("/").slice(-2).join("/")}</text>
                  </g>
                )
              })}
            </g>
          </svg>
        </div>
        <aside className="min-w-0 max-h-[600px] overflow-y-auto rounded-xl border border-white/[0.06] bg-[#0b0b14] p-4">
          {selected ? (
            <>
              <div className="text-[10px] font-mono uppercase tracking-[0.16em]" style={{ color: TYPE_COLORS[selected.type] ?? "#94a3b8" }}>{typeLabel(selected.type)}</div>
              <h2 className="mt-2 break-words text-lg font-semibold text-white">{selected.label}</h2>
              <div className="mt-3 break-all text-xs text-gray-500">Location<strong className="mt-1 block text-gray-200">{filePathFor(selected, repository)}</strong></div>
              <div className="mt-4 rounded-lg border border-white/[0.06] bg-white/[0.02] p-3">
                <div className="text-[10px] font-mono uppercase tracking-widest text-cyan-300">What this item is</div>
                <p className="mt-2 text-xs leading-relaxed text-gray-300">{explanationFor(selected, repository)}</p>
                <span className="mt-2 inline-block text-[10px] text-gray-600">Inferred from extracted parser and graph data.</span>
              </div>
              <div className="mt-3 grid grid-cols-2 gap-3 text-xs">
                <div className="text-gray-500">Incoming<strong className="block text-gray-200">{related.filter(edge => edge.target === selected.id).length}</strong></div>
                <div className="text-gray-500">Outgoing<strong className="block text-gray-200">{related.filter(edge => edge.source === selected.id).length}</strong></div>
                <div className="text-gray-500">Connected items<strong className="block text-gray-200">{new Set(related.map(edge => edge.source === selected.id ? edge.target : edge.source)).size}</strong></div>
                <div className="text-gray-500">Evidence links<strong className="block text-gray-200">{related.length}</strong></div>
              </div>
              <div className="mt-4 rounded-lg border border-white/[0.06] bg-white/[0.02] p-3">
                <div className="text-[10px] font-mono uppercase tracking-widest text-cyan-300">Why it matters</div>
                <p className="mt-2 text-xs leading-relaxed text-gray-400">{related.length > 0
                  ? `The extracted graph links this item to ${new Set(related.map(edge => edge.source === selected.id ? edge.target : edge.source)).size} other analyzed item(s) through ${related.length} recorded relationship(s). These links make it part of the repository's recovered dependency map.`
                  : "No relationships were recovered for this item, so its role in the repository cannot be established from graph evidence."}</p>
              </div>
              <div className="mt-4 text-[10px] font-mono uppercase tracking-[0.14em] text-gray-500">What it connects to</div>
              <div className="mt-2 space-y-2">{related.slice(0, 12).map((edge, index) => <div key={`${edge.source}-${edge.target}-${edge.relationship}-${index}`} className="break-words border-l border-white/10 pl-2 text-xs text-gray-300">{relationshipText(edge, selected.id, new Map(nodes.map(node => [node.id, node])))}</div>)}</div>
              {related.length > 12 && <p className="mt-2 text-[10px] text-gray-600">{related.length - 12} additional relationships available in the graph.</p>}
              {selectedAst && <div className="mt-4 text-xs text-gray-500">Parser evidence: {selectedAst.functions.length} functions · {selectedAst.classes.length} classes · {selectedAst.imports.length} imports.</div>}
              {sourceExcerpt
                ? <div className="mt-4 rounded-lg border border-white/[0.06] bg-black/20 p-3"><div className="text-[10px] font-mono uppercase tracking-widest text-gray-600">Source documentation</div><p className="mt-2 break-words text-xs leading-relaxed text-gray-400">{sourceExcerpt}</p></div>
                : <p className="mt-4 text-[10px] leading-relaxed text-gray-600">No source documentation excerpt was returned; the explanation above is based on parser and relationship evidence.</p>}
              {related.length === 0 && <p className="mt-3 text-xs text-gray-500">No relationship evidence is available for this isolated entity. It is not drawn as a connected graph node.</p>}
            </>
          ) : (
            <>
              <div className="text-[10px] font-mono uppercase tracking-[0.16em] text-cyan-400">Repository overview</div>
              <h2 className="mt-2 break-words text-lg font-semibold text-white">{repository?.owner && repository.name ? `${repository.owner}/${repository.name}` : "Connected entities"}</h2>
              <p className="mt-3 text-xs leading-relaxed text-gray-400">The graph is arranged by recovered relationships. Select a node to inspect its local neighborhood and evidence; search and type filters include the full extracted graph.</p>
              <div className="mt-4 grid grid-cols-2 gap-3 text-xs text-gray-500">
                <div>Total entities<strong className="block text-gray-200">{nodes.length}</strong></div>
                <div>Total relationships<strong className="block text-gray-200">{edges.length}</strong></div>
                <div>Matching entities<strong className="block text-gray-200">{filterMatches.length}</strong></div>
                <div>Displayed<strong className="block text-gray-200">{laidOut.length}</strong></div>
              </div>
              <div className="mt-4 text-[10px] font-mono uppercase tracking-[0.14em] text-gray-500">Entity types</div>
              <div className="mt-2 space-y-2 text-xs">{availableTypes.map(type => <div key={type} className="flex items-center justify-between"><span style={{ color: TYPE_COLORS[type] ?? "#94a3b8" }}>{typeLabel(type)}</span><span className="text-gray-400">{nodes.filter(node => node.type === type).length}</span></div>)}</div>
              {isolatedMatches.length > 0 && (
                <details className="mt-4 rounded-lg border border-white/[0.06] p-3">
                  <summary className="cursor-pointer text-xs text-gray-400">Inspect {isolatedMatches.length} isolated matching item(s)</summary>
                  <div className="mt-2 max-h-48 space-y-1 overflow-y-auto">{isolatedMatches.map(node => <button type="button" key={node.id} onClick={() => setSelectedId(node.id)} className="block w-full break-words rounded px-2 py-1 text-left text-xs text-gray-500 hover:bg-white/[0.04] hover:text-gray-200">{node.label} · {typeLabel(node.type)} · {filePathFor(node, repository)}</button>)}</div>
                </details>
              )}
            </>
          )}
        </aside>
      </div>
    </div>
  )
}
