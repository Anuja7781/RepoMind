import { useEffect, useMemo, useRef, useState } from "react"
import type { ArchitectureAnalysis, ArchitectureComponent, ArchitectureRelationship, RepositoryAnalysis, SourceFile } from "@/services/analysisApi"

type ArchitectureNode = ArchitectureComponent & { dependencies: number; dependents: number; x: number; y: number }
type PositionedRelationship = ArchitectureRelationship & { id: string; sourceNode: ArchitectureNode; targetNode: ArchitectureNode }

const COLORS: Record<string, string> = { Presentation: "#8b5cf6", Application: "#06b6d4", API: "#a78bfa", Services: "#22c55e", "ML / Processing": "#f59e0b", Data: "#0ea5e9", Configuration: "#f472b6", Package: "#64748b", Documentation: "#c084fc", Tests: "#94a3b8", Algorithms: "#fb923c", Utilities: "#22d3ee", Core: "#a78bfa", "Business Logic": "#34d399" }
const NODE_WIDTH = 220
const NODE_HEIGHT = 100
const LEVEL_GAP = 72
const NODE_GAP = 28
const MAX_NODES_PER_ROW = 3

function componentColor(type: string) { return COLORS[type] ?? "#94a3b8" }

function documentationExcerpt(files: SourceFile[], componentFiles: string[]) {
  for (const file of files) {
    if (!componentFiles.includes(file.path) || !file.content) continue
    const excerpt: string[] = []
    let started = false
    for (const line of file.content.split(/\r?\n/).slice(0, 20)) {
      const trimmed = line.trim()
      if (!trimmed && !started) continue
      const isDocumentation = /^(#|\/\/|\/\*|\*|"""|''')/.test(trimmed)
      if (!isDocumentation && !started) break
      if (!isDocumentation) break
      started = true
      excerpt.push(trimmed)
      if (excerpt.length === 4) break
    }
    if (excerpt.length > 0) return { path: file.path, text: excerpt.join(" ") }
  }
  return null
}

function buildNodes(analysis?: ArchitectureAnalysis | null, maxNodesPerRow = MAX_NODES_PER_ROW): ArchitectureNode[] {
  const components = (analysis?.components ?? []).map(component => ({
    ...component,
    files: component.files ?? [],
    source_file_count: component.source_file_count ?? 0,
  }))
  const relationships = analysis?.relationships ?? []
  const incoming = new Map(components.map(component => [component.name, 0]))
  const outgoing = new Map(components.map(component => [component.name, 0]))
  relationships.forEach(relationship => {
    outgoing.set(relationship.source_component, (outgoing.get(relationship.source_component) ?? 0) + 1)
    incoming.set(relationship.target_component, (incoming.get(relationship.target_component) ?? 0) + 1)
  })
  const levels = new Map<string, number>()
  const remaining = new Map(incoming)
  const queue = components.filter(component => !remaining.get(component.name)).map(component => component.name)
  queue.forEach(name => levels.set(name, 0))
  while (queue.length) {
    const source = queue.shift()!
    relationships.filter(edge => edge.source_component === source).forEach(edge => {
      levels.set(edge.target_component, Math.max(levels.get(edge.target_component) ?? 0, (levels.get(source) ?? 0) + 1))
      remaining.set(edge.target_component, (remaining.get(edge.target_component) ?? 1) - 1)
      if (remaining.get(edge.target_component) === 0) queue.push(edge.target_component)
    })
  }
  components.forEach(component => {
    if (!levels.has(component.name)) levels.set(component.name, 0)
  })
  const rows = new Map<number, ArchitectureComponent[]>()
  components.forEach(component => rows.set(levels.get(component.name)!, [...(rows.get(levels.get(component.name)!) ?? []), component]))
  const levelY = new Map<number, number>()
  let nextY = 24
  ;[...rows.keys()].sort((left, right) => left - right).forEach(level => {
    levelY.set(level, nextY)
    nextY += Math.ceil((rows.get(level)?.length ?? 1) / maxNodesPerRow) * (NODE_HEIGHT + LEVEL_GAP)
  })
  return components.map(component => {
    const row = rows.get(levels.get(component.name)!) ?? []
    const index = row.findIndex(item => item.name === component.name)
    return {
      ...component,
      dependencies: outgoing.get(component.name) ?? 0,
      dependents: incoming.get(component.name) ?? 0,
      x: 32 + (index % maxNodesPerRow) * (NODE_WIDTH + NODE_GAP),
      y: (levelY.get(levels.get(component.name)!) ?? 24) + Math.floor(index / maxNodesPerRow) * (NODE_HEIGHT + LEVEL_GAP),
    }
  })
}

function edgePath(source: ArchitectureNode, target: ArchitectureNode) {
  const startX = source.x + NODE_WIDTH / 2
  const startY = source.y + NODE_HEIGHT
  const endX = target.x + NODE_WIDTH / 2
  const endY = target.y
  if (Math.abs(startX - endX) < 3) return `M ${startX} ${startY} L ${endX} ${endY}`
  const bendY = startY + (endY - startY) / 2
  return `M ${startX} ${startY} C ${startX} ${bendY}, ${endX} ${bendY}, ${endX} ${endY}`
}

export default function ArchitectureGraph({ analysis, repository }: { analysis?: ArchitectureAnalysis | null; repository?: Pick<RepositoryAnalysis, "source_files"> | null }) {
  const [query, setQuery] = useState("")
  const [componentType, setComponentType] = useState("all")
  const [selectedName, setSelectedName] = useState<string | null>(null)
  const [selectedEdge, setSelectedEdge] = useState<PositionedRelationship | null>(null)
  const [zoom, setZoom] = useState(1)
  const [pan, setPan] = useState({ x: 0, y: 0 })
  const [viewportWidth, setViewportWidth] = useState(() => typeof window === "undefined" ? 1024 : window.innerWidth)
  const graphViewport = useRef<HTMLDivElement>(null)
  const dragging = useRef(false)
  const last = useRef({ x: 0, y: 0 })
  const components = analysis?.components ?? []
  const availableTypes = [...new Set(components.map(component => component.component_type))]
  const filteredComponents = useMemo(() => components.filter(component =>
    (componentType === "all" || component.component_type === componentType)
    && `${component.name} ${component.representative_path ?? ""} ${component.files.join(" ")}`
      .toLocaleLowerCase()
      .includes(query.trim().toLocaleLowerCase()),
  ), [components, componentType, query])
  const filteredNames = useMemo(
    () => new Set(filteredComponents.map(component => component.name)),
    [filteredComponents],
  )
  const visibleAnalysis = useMemo(() => analysis
    ? {
        ...analysis,
        components: filteredComponents,
        relationships: (analysis.relationships ?? []).filter(relationship =>
          filteredNames.has(relationship.source_component)
          && filteredNames.has(relationship.target_component),
        ),
      }
    : null, [analysis, filteredComponents, filteredNames])
  const relationships = visibleAnalysis?.relationships ?? []
  const evidenceSignals = analysis?.evidence ?? []
  const nodes = useMemo(() => buildNodes(visibleAnalysis, viewportWidth < 640 ? 1 : MAX_NODES_PER_ROW), [visibleAnalysis, viewportWidth])
  const selected = nodes.find(node => node.name === selectedName) ?? null
  const selectedEvidenceRelationships = selected
    ? (analysis?.relationships ?? []).filter(relationship => relationship.source_component === selected.name || relationship.target_component === selected.name)
    : []
  const selectedDocumentation = selected
    ? documentationExcerpt(repository?.source_files ?? [], selected.files)
    : null
  const byName = new Map(nodes.map(node => [node.name, node]))
  const positionedEdges = relationships.flatMap((relationship, index) => {
    const sourceNode = byName.get(relationship.source_component)
    const targetNode = byName.get(relationship.target_component)
    return sourceNode && targetNode ? [{ ...relationship, id: `architecture-edge-${index}`, sourceNode, targetNode }] : []
  })
  const activeName = selectedName
  const maxX = Math.max(viewportWidth < 640 ? NODE_WIDTH + 64 : 360, ...nodes.map(node => node.x + NODE_WIDTH + 32))
  const maxY = Math.max(240, ...nodes.map(node => node.y + NODE_HEIGHT + 32))
  const groups = [...new Set(nodes.map(node => node.component_type))]
  const connectedToSelected = (edge: PositionedRelationship) => !activeName || edge.source_component === activeName || edge.target_component === activeName

  useEffect(() => {
    setSelectedName(null)
    setSelectedEdge(null)
    setZoom(1)
    setPan({ x: 0, y: 0 })
    if (graphViewport.current) {
      graphViewport.current.scrollLeft = 0
      graphViewport.current.scrollTop = 0
    }
  }, [analysis])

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

  if (!analysis) return <div className="rounded-xl border border-white/[0.06] bg-[#07070e] p-6 text-center text-sm text-gray-500">Architecture analysis unavailable.</div>

  return <div className="space-y-4">
    <div className="flex flex-wrap items-center gap-4 text-xs font-mono text-gray-500">
      <span>Components: <strong className="text-gray-300">{components.length}</strong></span>
      <span>Relationships: <strong className="text-gray-300">{analysis.relationships.length}</strong></span>
      <span>Showing: <strong className="text-gray-300">{nodes.length} components · {relationships.length} relationships</strong></span>
      <span>Rendered connections: <strong className="text-gray-300">{positionedEdges.length}</strong></span>
    </div>

    <div className="flex flex-wrap items-center gap-2">
      <input value={query} onChange={event => { setQuery(event.target.value); setSelectedName(null); setSelectedEdge(null) }} placeholder="Search components or paths..." className="min-w-[190px] flex-1 rounded-lg border border-white/[0.07] bg-white/[0.04] px-3 py-2 text-xs text-gray-300 outline-none placeholder:text-gray-600" />
      <button onClick={() => { setComponentType("all"); setSelectedName(null); setSelectedEdge(null) }} className={`rounded-md border px-2.5 py-2 text-xs ${componentType === "all" ? "border-violet-500/40 bg-violet-500/10 text-violet-300" : "border-white/[0.07] text-gray-500"}`}>All types</button>
      {availableTypes.map(type => <button key={type} onClick={() => { setComponentType(type); setSelectedName(null); setSelectedEdge(null) }} className={`rounded-md border px-2.5 py-2 text-xs ${componentType === type ? "border-violet-500/40 bg-violet-500/10 text-violet-300" : "border-white/[0.07] text-gray-500"}`}>{type}</button>)}
    </div>

    <div className="grid min-w-0 gap-4 lg:grid-cols-[minmax(0,1fr)_280px]">
      <div ref={graphViewport} className={`relative min-w-0 h-[520px] rounded-xl border border-white/[0.06] bg-[#07070e] ${viewportWidth < 640 ? "overflow-auto" : "overflow-hidden"}`}>
        <div className="absolute right-3 top-3 z-10 flex gap-1.5">
          <button aria-label="Zoom in" onClick={() => setZoom(value => Math.min(3, value * 1.2))} className="h-7 w-7 rounded-md border border-white/[0.1] bg-[#0b0b14] text-gray-400">+</button>
          <button aria-label="Zoom out" onClick={() => setZoom(value => Math.max(.35, value / 1.2))} className="h-7 w-7 rounded-md border border-white/[0.1] bg-[#0b0b14] text-gray-400">−</button>
          <button onClick={() => { setPan({ x: 0, y: 0 }); setZoom(1); if (graphViewport.current) { graphViewport.current.scrollLeft = 0; graphViewport.current.scrollTop = 0 } }} className="h-7 rounded-md border border-white/[0.1] bg-[#0b0b14] px-2 text-xs text-gray-400">Fit to view</button>
        </div>
        {relationships.length === 0 && <div className="absolute left-4 right-4 top-12 z-10 rounded-lg border border-cyan-400/20 bg-[#0b1220]/95 px-4 py-3"><p className="text-xs font-medium text-cyan-200">Architecture components recovered, but no evidence-backed dependency relationships were found.</p><p className="mt-1 text-[11px] text-gray-500">No arrows are drawn because no reliable connection was recovered.</p></div>}
        {nodes.length === 0 ? (
          <div className="flex h-full items-center justify-center px-6 text-center text-sm text-gray-500">No architecture components match the current search and type filters.</div>
        ) : <svg
          className="h-full w-full cursor-grab active:cursor-grabbing"
          style={viewportWidth < 640 ? { width: maxX, height: Math.max(520, maxY) } : undefined}
          viewBox={`0 0 ${maxX} ${maxY}`}
          preserveAspectRatio="xMidYMid meet"
          role="img"
          aria-label="Recovered software architecture diagram"
          onMouseDown={event => { if (viewportWidth < 640) return; dragging.current = true; last.current = { x: event.clientX, y: event.clientY } }}
          onMouseMove={event => { if (!dragging.current) return; setPan(value => ({ x: value.x + event.clientX - last.current.x, y: value.y + event.clientY - last.current.y })); last.current = { x: event.clientX, y: event.clientY } }}
          onMouseUp={() => { dragging.current = false }}
          onMouseLeave={() => { dragging.current = false }}
          onWheel={event => { event.preventDefault(); setZoom(value => Math.max(.35, Math.min(3, value - event.deltaY * .001))) }}
        >
          <defs><pattern id="architecture-grid" width="28" height="28" patternUnits="userSpaceOnUse"><path d="M28 0H0V28" fill="none" stroke="rgba(124,58,237,.055)" /></pattern><marker id="architecture-arrow" markerWidth="9" markerHeight="9" refX="8" refY="4" orient="auto"><path d="M0 0L9 4L0 8Z" fill="#67e8f9" /></marker></defs>
          <g transform={`translate(${pan.x},${pan.y}) scale(${zoom})`}>
          <rect width={maxX} height={maxY} fill="url(#architecture-grid)" />
          {positionedEdges.map(edge => { const active = connectedToSelected(edge); const midX = (edge.sourceNode.x + edge.targetNode.x) / 2 + NODE_WIDTH / 2; const midY = (edge.sourceNode.y + edge.targetNode.y) / 2 + NODE_HEIGHT / 2; return <g data-architecture-edge="true" key={edge.id} onClick={() => setSelectedEdge(edge)} style={{ cursor: "pointer", opacity: active ? 1 : .16 }}><path d={edgePath(edge.sourceNode, edge.targetNode)} fill="none" stroke={selectedEdge?.id === edge.id ? "#fff" : "#67e8f9"} strokeWidth={selectedEdge?.id === edge.id ? 3 : 1.8} markerEnd="url(#architecture-arrow)" /><rect x={midX - 52} y={midY - 11} width="104" height="22" rx="5" fill="#07070e" stroke="rgba(103,232,249,.25)" /><text x={midX} y={midY + 4} textAnchor="middle" fill="#a5f3fc" fontSize="10" fontFamily="JetBrains Mono">{edge.label}</text></g> })}
          {nodes.map(node => {
            const color = componentColor(node.component_type)
            const active = selectedName === node.name
            const dim = Boolean(activeName && activeName !== node.name && !positionedEdges.some(edge => (edge.source_component === activeName && edge.target_component === node.name) || (edge.target_component === activeName && edge.source_component === node.name)))
            const representativePath = node.representative_path ?? node.files[0] ?? "repository evidence"
            return <g key={node.name} data-architecture-node="true" transform={`translate(${node.x} ${node.y})`} onClick={() => { setSelectedName(active ? null : node.name); setSelectedEdge(null) }} style={{ cursor: "pointer", opacity: dim ? .28 : 1 }}><rect width={NODE_WIDTH} height={NODE_HEIGHT} rx="8" fill="#0b0b14" stroke={active ? "#fff" : color} strokeWidth={active ? 2.5 : 1.5} /><rect width={NODE_WIDTH} height="5" rx="3" fill={color} /><text x="16" y="28" fill="#fff" fontSize="15" fontFamily="Inter" fontWeight="700">{node.name.length > 24 ? `${node.name.slice(0, 22)}...` : node.name}</text><text x="16" y="47" fill={color} fontSize="10" fontFamily="JetBrains Mono">{node.component_type} · {node.confidence}</text><text x="16" y="66" fill="#9ca3af" fontSize="10" fontFamily="JetBrains Mono">{representativePath.length > 32 ? `${representativePath.slice(0, 29)}...` : representativePath}</text><text x="16" y="84" fill="#6b7280" fontSize="10" fontFamily="JetBrains Mono">{node.files.length} files · {node.source_file_count} source · {node.dependencies} deps</text></g>
          })}
          </g>
        </svg>}
      </div>

      <aside className="min-w-0 max-h-[520px] overflow-y-auto rounded-xl border border-white/[0.06] bg-[#0b0b14] p-4">
        {selected ? (
          <>
            <div className="text-[10px] font-mono uppercase tracking-[0.16em]" style={{ color: componentColor(selected.component_type) }}>Selected component · inferred grouping</div>
            <h2 className="mt-2 break-words text-lg font-semibold text-white">{selected.name}</h2>
            <div className="mt-2 break-all text-xs text-gray-500">Type: <strong className="text-gray-300">{selected.component_type}</strong></div>
            <div className="mt-2 break-all text-xs text-gray-500">Files: <strong className="text-gray-300">{selected.files.join(", ") || "No file paths returned"}</strong></div>
            <div className="mt-4 rounded-lg border border-white/[0.06] bg-white/[0.02] p-3">
              <div className="text-[10px] font-mono uppercase tracking-widest text-cyan-300">What this group represents</div>
              <p className="mt-2 text-xs leading-relaxed text-gray-300">The analysis grouped {selected.files.length} file path(s) under “{selected.component_type}”. This category is inferred from recovered repository structure and is not a manually confirmed design layer.</p>
            </div>
            <div className="mt-3 grid grid-cols-2 gap-3 text-xs">
              <span className="text-gray-500">Confidence<strong className="block text-gray-200">{selected.confidence}</strong></span>
              <span className="text-gray-500">Source files<strong className="block text-gray-200">{selected.source_file_count}</strong></span>
              <span className="text-gray-500">Incoming links<strong className="block text-gray-200">{selectedEvidenceRelationships.filter(edge => edge.target_component === selected.name).length}</strong></span>
              <span className="text-gray-500">Outgoing links<strong className="block text-gray-200">{selectedEvidenceRelationships.filter(edge => edge.source_component === selected.name).length}</strong></span>
            </div>
            <p className="mt-4 text-xs leading-relaxed text-gray-400">Why it matters: the recovered relationships show how this group connects to other analyzed components. They do not prove a specific runtime role beyond the evidence shown.</p>
            <div className="mt-4 text-[10px] font-mono uppercase tracking-[0.14em] text-gray-500">Connections and evidence</div>
            <div className="mt-2 space-y-3">
              {selectedEvidenceRelationships.slice(0, 8).map((relationship, index) => {
                const outgoing = relationship.source_component === selected.name
                return <div key={`${relationship.source_component}-${relationship.target_component}-${index}`} className="break-words border-l border-white/10 pl-2 text-xs text-gray-400">
                  <strong className="text-gray-200">{outgoing ? "Outgoing to" : "Incoming from"} {outgoing ? relationship.target_component : relationship.source_component}</strong>
                  <div className="mt-1">{relationship.label} · {relationship.relationship_type} · {relationship.confidence} confidence · {relationship.evidence_count} evidence item(s)</div>
                  <div className="mt-1 break-all text-gray-600">{relationship.supporting_files?.join(", ") || "Supporting file paths unavailable."}</div>
                </div>
              })}
              {selectedEvidenceRelationships.length === 0 && <p className="text-xs text-gray-500">No evidence-backed component relationships were recovered.</p>}
              {selectedEvidenceRelationships.length > 8 && <p className="text-[10px] text-gray-600">{selectedEvidenceRelationships.length - 8} more recovered relationships.</p>}
            </div>
            {(selected.evidence ?? []).length > 0 && <div className="mt-4 space-y-1"><div className="text-[10px] font-mono uppercase tracking-widest text-gray-600">Classification evidence</div>{(selected.evidence ?? []).slice(0, 6).map(item => <div key={item} className="break-words text-xs text-gray-400">{item}</div>)}</div>}
            {selectedDocumentation
              ? <div className="mt-4 rounded-lg border border-white/[0.06] bg-black/20 p-3"><div className="text-[10px] font-mono uppercase tracking-widest text-gray-600">Source documentation · {selectedDocumentation.path}</div><p className="mt-2 break-words text-xs leading-relaxed text-gray-400">{selectedDocumentation.text}</p></div>
              : <p className="mt-4 text-[10px] leading-relaxed text-gray-600">No leading source documentation was returned for these files; the explanation is limited to recovered paths and relationships.</p>}
            <button type="button" onClick={() => setSelectedName(null)} className="mt-4 text-xs text-cyan-300 hover:text-cyan-200">Clear selection</button>
          </>
        ) : (
          <>
            <div className="text-[10px] font-mono uppercase tracking-[0.16em] text-cyan-400">Architecture overview</div>
            <div className="mt-2 inline-flex rounded-full border border-cyan-400/20 bg-cyan-400/[0.08] px-2 py-1 text-[10px] font-mono uppercase tracking-[0.12em] text-cyan-300">{analysis.architecture_basis}</div>
            <h2 className="mt-2 break-words text-lg font-semibold text-white">{analysis.architecture_pattern}</h2>
            <div className="mt-3 grid grid-cols-2 gap-3 text-xs"><span className="text-gray-500">Confidence<strong className="block text-gray-200">{analysis.confidence}</strong></span><span className="text-gray-500">Entry point<strong className="block break-words text-gray-200">{analysis.entry_point ?? "Not recovered"}</strong></span><span className="text-gray-500">Primary language<strong className="block text-gray-200">{analysis.primary_language ?? "Unknown"}</strong></span><span className="text-gray-500">Evidence<strong className="block text-gray-200">{evidenceSignals.length} signals</strong></span></div>
            <p className="mt-4 text-xs leading-relaxed text-gray-400">{analysis.description}</p>
            <div className="mt-4 text-[10px] font-mono uppercase tracking-[0.14em] text-gray-500">Recovered regions</div>
            <div className="mt-2 flex flex-wrap gap-1.5">{groups.map(group => <span key={group} className="rounded border border-white/10 px-2 py-1 text-[10px]" style={{ color: componentColor(group) }}>{group}</span>)}</div>
            <p className="mt-4 text-[10px] leading-relaxed text-gray-600">Select a component to see its recovered files, classification evidence, and supported connections.</p>
          </>
        )}
      </aside>
    </div>

    {selectedEdge && <div className="rounded-xl border border-cyan-400/20 bg-cyan-400/[0.04] p-4"><div className="flex items-center justify-between"><h2 className="text-sm font-semibold text-white">Relationship evidence</h2><button onClick={() => setSelectedEdge(null)} className="text-xs text-gray-500">Close</button></div><div className="mt-3 grid gap-3 text-xs text-gray-400 sm:grid-cols-4"><span>Source<strong className="block text-gray-200">{selectedEdge.source_component}</strong></span><span>Target<strong className="block text-gray-200">{selectedEdge.target_component}</strong></span><span>Type<strong className="block text-gray-200">{selectedEdge.relationship_type}</strong></span><span>Confidence<strong className="block text-gray-200">{selectedEdge.confidence}</strong></span></div><p className="mt-3 text-xs text-gray-500">{selectedEdge.label} · {selectedEdge.evidence_count} evidence item(s)</p><div className="mt-2 text-xs text-gray-500">{(selectedEdge.supporting_files ?? []).join(" · ") || "No supporting file paths returned"}</div></div>}
  </div>
}
