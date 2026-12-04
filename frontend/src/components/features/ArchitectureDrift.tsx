import { useCallback, useEffect, useMemo, useRef, useState } from "react"
import { AlertTriangle, ChevronDown, GitMerge, Loader2, ShieldCheck } from "lucide-react"
import type { RepositoryAnalysis } from "@/services/analysisApi"
import {
  getAnalysisContextKey,
  useActiveRepositoryAnalysis,
} from "@/hooks/useActiveRepositoryAnalysis"
import { getActiveStoredAnalysis } from "@/services/analysisSession"
import {
  analyzeArchitectureDrift,
  createArchitectureBaseline,
  suggestArchitecture,
  type ArchitectureBaseline,
  type ArchitectureDriftFinding,
  type ArchitectureDriftResult,
  type ArchitectureDriftSuggestion,
} from "@/services/architectureDriftApi"

const SEVERITY_COLORS: Record<string, string> = {
  critical: "#f87171",
  high: "#fb923c",
  medium: "#fbbf24",
  low: "#60a5fa",
  informational: "#94a3b8",
}

const REQUEST_TIMEOUT_MS = 60_000

function resultMatchesAnalysis(result: ArchitectureDriftResult, analysis: RepositoryAnalysis): boolean {
  return (
    result.source_analysis_id === analysis.analysis_id
    && result.source_commit_id === (analysis.coverage?.commit_id ?? null)
    && result.repository.toLocaleLowerCase()
      === `${analysis.owner}/${analysis.name}@${analysis.default_branch}`.toLocaleLowerCase()
  )
}

function storedDriftResult(analysis: RepositoryAnalysis): ArchitectureDriftResult | null {
  if (!analysis.analysis_id) return null
  const raw = sessionStorage.getItem(`repomind.drift.${analysis.analysis_id}`)
    ?? sessionStorage.getItem("repomind.latestArchitectureDrift")
  if (!raw) return null
  try {
    const result = JSON.parse(raw) as ArchitectureDriftResult
    return resultMatchesAnalysis(result, analysis) ? result : null
  } catch {
    return null
  }
}

function FindingCard({ finding, onSelect }: { finding: ArchitectureDriftFinding; onSelect?: (finding: ArchitectureDriftFinding) => void }) {
  const [open, setOpen] = useState(false)
  const color = SEVERITY_COLORS[finding.severity] ?? "#94a3b8"
  return (
    <div className="rounded-xl border border-white/[0.08] overflow-hidden" style={{ background: open ? "#151525" : "#12121f" }}>
      <button
        className="w-full flex items-center gap-3 px-4 py-3 text-left"
        onClick={() => {
          setOpen(value => !value)
          onSelect?.(finding)
        }}
      >
        <span className="shrink-0 px-2 py-0.5 rounded text-xs font-mono font-bold border"
          style={{ color, borderColor: `${color}55`, background: `${color}12` }}>
          {finding.severity.toUpperCase()}
        </span>
        <div className="min-w-0 flex-1">
          <div className="text-sm text-white">{finding.category.split("_").join(" ")}</div>
          <div className="text-xs font-mono text-gray-500 truncate">
            {finding.source_component}{finding.target_component ? ` -> ${finding.target_component}` : ""}
          </div>
        </div>
        <ChevronDown size={13} className={`text-gray-600 transition-transform ${open ? "rotate-180" : ""}`} />
      </button>
      {open && (
        <div className="px-4 pb-4 space-y-3 border-t border-white/[0.06]">
          <p className="text-sm text-gray-400 pt-3">{finding.description}</p>
          <p className="text-xs text-gray-500">{finding.explanation}</p>
          <div className="grid gap-2 sm:grid-cols-2 text-xs text-gray-500">
            <div><span className="text-gray-600">Relationship:</span> {finding.relationship_type ?? "unavailable"}</div>
            <div><span className="text-gray-600">Evidence:</span> {finding.evidence_status}</div>
            <div><span className="text-gray-600">Source file:</span> {finding.source_file_path ?? "unavailable"}</div>
            <div><span className="text-gray-600">Target file:</span> {finding.target_file_path ?? "unavailable"}</div>
          </div>
          {finding.category === "unexpected_coupling" && (
            <div className="rounded-lg border border-amber-400/20 bg-amber-400/[0.05] px-3 py-2 text-xs text-amber-300">
              Heuristic warning: excessive coupling is not a forbidden-dependency violation.
            </div>
          )}
          {finding.evidence.length > 0 && (
            <div className="flex flex-wrap gap-2">
              {finding.evidence.slice(0, 8).map(item => (
                <span key={item} className="rounded border border-white/[0.08] px-2 py-1 text-xs text-gray-500 font-mono">{item}</span>
              ))}
            </div>
          )}
          <div className="rounded-lg p-3 border border-emerald-400/20 bg-emerald-400/[0.05]">
            <div className="text-xs font-semibold text-emerald-400 mb-1">Recommended correction</div>
            <p className="text-xs text-gray-400">{finding.recommended_correction}</p>
          </div>
        </div>
      )}
    </div>
  )
}

function DriftViolationGraph({
  findings,
  selected,
}: {
  findings: ArchitectureDriftFinding[]
  selected: ArchitectureDriftFinding | null
}) {
  const names = [...new Set(findings.flatMap(finding =>
    [finding.source_component, finding.target_component].filter((value): value is string => Boolean(value))
  ))]
  const visibleNames = names.slice(0, 16)
  if (visibleNames.length === 0) {
    return <div className="flex h-64 items-center justify-center rounded-lg border border-white/[0.06] bg-[#07070e] text-sm text-gray-500">No affected components are available.</div>
  }
  const selectedNames = new Set([
    selected?.source_component,
    selected?.target_component,
  ].filter((value): value is string => Boolean(value)))
  return (
    <div className="grid gap-4 md:grid-cols-[minmax(0,1fr)_220px]">
      <div className="overflow-x-auto rounded-lg border border-white/[0.06] bg-[#07070e]">
        <svg viewBox="0 0 760 360" className="h-[360px] min-w-[700px] w-full" role="img" aria-label="Architecture drift violating dependency paths">
          <defs>
            <marker id="drift-arrow" markerWidth="8" markerHeight="8" refX="7" refY="4" orient="auto">
              <path d="M0 0L8 4L0 8Z" fill="#fb923c" />
            </marker>
          </defs>
          {visibleNames.map((name, index) => {
            const x = 70 + (index % 4) * 210
            const y = 50 + Math.floor(index / 4) * 82
            const active = selectedNames.has(name)
            return (
              <g key={name} transform={`translate(${x} ${y})`}>
                <rect width="170" height="48" rx="7" fill="#0d0d18" stroke={active ? "#f87171" : "#fb923c"} strokeWidth={active ? 2.5 : 1} />
                <text x="85" y="20" textAnchor="middle" fill="#fff" fontSize="11" fontFamily="JetBrains Mono">
                  {name.length > 22 ? `${name.slice(0, 20)}...` : name}
                </text>
                <text x="85" y="36" textAnchor="middle" fill="#94a3b8" fontSize="8">
                  {findings.filter(finding => finding.source_component === name || finding.target_component === name).length} violation(s)
                </text>
              </g>
            )
          })}
          {findings.slice(0, 30).map((finding, index) => {
            if (!finding.target_component) return null
            const sourceIndex = visibleNames.indexOf(finding.source_component)
            const targetIndex = visibleNames.indexOf(finding.target_component)
            if (sourceIndex < 0 || targetIndex < 0) return null
            const sx = 70 + (sourceIndex % 4) * 210 + 170
            const sy = 50 + Math.floor(sourceIndex / 4) * 82 + 24
            const tx = 70 + (targetIndex % 4) * 210
            const ty = 50 + Math.floor(targetIndex / 4) * 82 + 24
            const active = selected?.id === finding.id
            return (
              <path
                key={`${finding.id}-${index}`}
                d={`M${sx} ${sy} C${(sx + tx) / 2} ${sy - 30}, ${(sx + tx) / 2} ${ty + 30}, ${tx} ${ty}`}
                fill="none"
                stroke={active ? "#f87171" : "#fb923c"}
                strokeWidth={active ? 3 : 1}
                opacity={selected ? (active ? 1 : 0.12) : 0.65}
                markerEnd="url(#drift-arrow)"
              />
            )
          })}
        </svg>
      </div>
      <aside className="min-h-64 rounded-lg border border-white/[0.06] bg-[#0b0b14] p-3">
        <div className="text-[10px] font-mono uppercase tracking-widest text-amber-400">Selected violation</div>
        {selected ? (
          <div className="mt-3 max-h-64 overflow-y-auto space-y-2 pr-1">
            <div className="text-sm font-semibold text-white break-words">{selected.category.split("_").join(" ")}</div>
            <div className="text-xs text-gray-400 break-words">{selected.source_component}{selected.target_component ? ` -> ${selected.target_component}` : ""}</div>
            {selected.evidence.map((item, index) => (
              <div key={`${item}-${index}`} className="rounded border border-white/[0.06] px-2 py-1 text-[11px] text-gray-500 break-words">{item}</div>
            ))}
            <div className="text-[11px] leading-relaxed text-gray-500">{selected.recommended_correction}</div>
          </div>
        ) : (
          <p className="mt-3 text-xs leading-relaxed text-gray-500">Select a drift finding to highlight its affected components and evidence path.</p>
        )}
      </aside>
    </div>
  )
}

export default function ArchitectureDrift() {
  const analysis = useActiveRepositoryAnalysis()
  const contextKey = getAnalysisContextKey(analysis)
  const [result, setResult] = useState<ArchitectureDriftResult | null>(null)
  const [suggestion, setSuggestion] = useState<ArchitectureDriftSuggestion | null>(null)
  const [baseline, setBaseline] = useState<ArchitectureBaseline | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [persistenceWarning, setPersistenceWarning] = useState<string | null>(null)
  const [category, setCategory] = useState("all")
  const [selectedFinding, setSelectedFinding] = useState<ArchitectureDriftFinding | null>(null)
  const requestSequence = useRef(0)
  const loadedContextRef = useRef<string | null>(null)
  const activeRequestController = useRef<AbortController | null>(null)
  const activeRequestContext = useRef<string | null>(null)

  const load = useCallback(async (repository: RepositoryAnalysis, baselineId?: string) => {
    const submittedContextKey = getAnalysisContextKey(repository)
    if (
      activeRequestController.current
      && !activeRequestController.current.signal.aborted
      && activeRequestContext.current === submittedContextKey
    ) return
    activeRequestController.current?.abort("superseded")
    const requestId = ++requestSequence.current
    const controller = new AbortController()
    activeRequestController.current = controller
    activeRequestContext.current = submittedContextKey
    const timeoutId = window.setTimeout(
      () => controller.abort("timeout"),
      REQUEST_TIMEOUT_MS,
    )
    setLoading(true)
    setError(null)
    setPersistenceWarning(null)
    try {
      const [drift, ideas] = await Promise.all([
        analyzeArchitectureDrift(repository, baselineId, undefined, controller.signal),
        suggestArchitecture(repository, controller.signal),
      ])
      if (
        requestId !== requestSequence.current
        || submittedContextKey !== getAnalysisContextKey(getActiveStoredAnalysis())
      ) return
      if (!resultMatchesAnalysis(drift, repository)) {
        throw new Error("The drift result does not match the active repository analysis and commit.")
      }
      setResult(drift)
      setSuggestion(ideas)
      try {
        sessionStorage.setItem(`repomind.drift.${repository.analysis_id}`, JSON.stringify(drift))
      } catch {
        setPersistenceWarning(
          "Drift analysis completed, but browser storage could not save the result. It remains available until this page is refreshed.",
        )
      }
    } catch (requestError) {
      if (
        requestId === requestSequence.current
        && submittedContextKey === getAnalysisContextKey(getActiveStoredAnalysis())
      ) {
        if (controller.signal.reason === "timeout") {
          setError("Architecture drift analysis timed out. Please retry.")
        } else if (!controller.signal.aborted) {
          setError(requestError instanceof Error ? requestError.message : "Architecture drift analysis failed.")
        }
      }
      if (!controller.signal.aborted) controller.abort("request-failed")
    } finally {
      window.clearTimeout(timeoutId)
      if (requestId === requestSequence.current) {
        setLoading(false)
        if (activeRequestController.current === controller) {
          activeRequestController.current = null
          activeRequestContext.current = null
        }
      }
    }
  }, [])

  useEffect(() => {
    setResult(analysis ? storedDriftResult(analysis) : null)
    setSuggestion(null)
    setBaseline(null)
    setSelectedFinding(null)
    setCategory("all")
    setError(null)
    setPersistenceWarning(null)
    setLoading(Boolean(analysis))
    if (!analysis) {
      setLoading(false)
      return
    }
    if (loadedContextRef.current === contextKey) return
    loadedContextRef.current = contextKey
    void load(analysis)
    return () => {
      requestSequence.current += 1
      activeRequestController.current?.abort("context-changed")
      activeRequestController.current = null
      activeRequestContext.current = null
      if (loadedContextRef.current === contextKey) loadedContextRef.current = null
    }
  }, [analysis, contextKey, load])

  const filteredFindings = useMemo(() => {
    if (!result) return []
    const seen = new Set<string>()
    const unique = result.findings.filter(finding => {
      if (seen.has(finding.id)) return false
      const canonicalKey = [
        finding.category,
        finding.source_component,
        finding.target_component ?? "",
        finding.actual_relationship,
      ].join("|")
      if (seen.has(canonicalKey)) return false
      seen.add(finding.id)
      seen.add(canonicalKey)
      return true
    })
    return category === "all"
      ? unique
      : unique.filter(finding => finding.category === category)
  }, [category, result])

  const createBaseline = async () => {
    if (!analysis || !window.confirm("Confirm this source-recovered architecture as the expected baseline?")) return
    activeRequestController.current?.abort("superseded")
    const requestId = ++requestSequence.current
    const submittedContextKey = contextKey
    const controller = new AbortController()
    activeRequestController.current = controller
    activeRequestContext.current = submittedContextKey
    const timeoutId = window.setTimeout(
      () => controller.abort("timeout"),
      REQUEST_TIMEOUT_MS,
    )
    setLoading(true)
    setError(null)
    setPersistenceWarning(null)
    try {
      const response = await createArchitectureBaseline(analysis, true, undefined, controller.signal)
      if (
        requestId !== requestSequence.current
        || submittedContextKey !== getAnalysisContextKey(getActiveStoredAnalysis())
      ) return
      setBaseline(response.baseline)
      window.clearTimeout(timeoutId)
      if (activeRequestController.current === controller) {
        activeRequestController.current = null
        activeRequestContext.current = null
      }
      await load(analysis, response.baseline.baseline_id)
    } catch (requestError) {
      if (
        requestId === requestSequence.current
        && submittedContextKey === getAnalysisContextKey(getActiveStoredAnalysis())
      ) {
        if (controller.signal.reason === "timeout") {
          setError("Architecture baseline creation timed out. Please retry.")
        } else if (!controller.signal.aborted) {
          setError(requestError instanceof Error ? requestError.message : "Baseline creation failed.")
        }
      }
    } finally {
      window.clearTimeout(timeoutId)
      if (requestId === requestSequence.current) {
        setLoading(false)
        if (activeRequestController.current === controller) {
          activeRequestController.current = null
          activeRequestContext.current = null
        }
      }
    }
  }

  if (!analysis && !loading) {
    return (
      <div className="max-w-6xl mx-auto px-6 py-12">
        <div className="rounded-xl border border-white/[0.08] bg-[#12121f] p-8 text-center">
          <GitMerge className="mx-auto mb-3 text-amber-400" />
          <div className="text-white font-semibold">No active repository analysis</div>
          <p className="text-sm text-gray-500 mt-2">Analyze a repository to evaluate its recovered architecture for drift.</p>
        </div>
      </div>
    )
  }

  return (
    <div className="min-h-screen">
      <div className="border-b border-white/[0.08] bg-[#12121f]">
        <div className="max-w-6xl mx-auto px-6 py-6 flex items-center justify-between gap-4">
          <div className="flex items-center gap-3">
            <div className="w-8 h-8 rounded-lg flex items-center justify-center bg-amber-400/10 border border-amber-400/25">
              <GitMerge size={16} className="text-amber-400" />
            </div>
            <div>
              <h1 className="text-xl font-bold text-white">Architecture Drift</h1>
              {analysis && <p className="text-xs text-gray-500 font-mono">{analysis.owner}/{analysis.name}</p>}
              {result && <p className="text-xs text-gray-600 font-mono break-all">Source analysis ID: {result.source_analysis_id ?? "unavailable"} · Drift run ID: {result.analysis_id}</p>}
            </div>
          </div>
          {analysis && (
            <div className="flex flex-wrap gap-2">
              <button onClick={() => void load(analysis)} disabled={loading} className="rounded-lg border border-amber-400/30 bg-amber-400/10 px-3 py-2 text-xs text-amber-300 disabled:opacity-50">
                Analyze architecture drift
              </button>
              <button onClick={createBaseline} disabled={loading} className="rounded-lg border border-violet-400/30 bg-violet-400/10 px-3 py-2 text-xs text-violet-300 flex items-center gap-2 disabled:opacity-50">
                <ShieldCheck size={14} /> Confirm baseline
              </button>
            </div>
          )}
        </div>
      </div>

      <div className="max-w-6xl mx-auto px-6 py-8 space-y-6">
        {loading && (
          <div className="rounded-xl border border-white/[0.08] bg-[#12121f] p-8 flex items-center justify-center gap-3 text-sm text-gray-400">
            <Loader2 size={16} className="animate-spin text-violet-400" /> Analyzing architecture evidence
          </div>
        )}
        {error && (
          <div className="rounded-xl border border-red-400/20 bg-red-400/[0.06] p-4 text-sm text-red-300">
            {error}
          </div>
        )}
        {persistenceWarning && (
          <div className="rounded-xl border border-amber-400/20 bg-amber-400/[0.06] p-4 text-sm text-amber-300">
            {persistenceWarning}
          </div>
        )}
        {result && (
          <>
            <div className="grid grid-cols-2 sm:grid-cols-4 xl:grid-cols-7 gap-3">
              {[
                ["Drift Score", `${result.drift_score.score}/100`, "#fbbf24"],
                ["Status", result.drift_score.status, "#fb923c"],
                ["Violations", result.violation_count, "#f87171"],
                ["Critical", result.drift_score.critical_count, "#f87171"],
                ["High", result.drift_score.high_count, "#fb923c"],
                ["Components", result.coverage.architecture_components, "#818cf8"],
                ["Relationships", result.coverage.architecture_relationships, "#06b6d4"],
              ].map(([label, value, color]) => (
                <div key={String(label)} className="rounded-xl p-4 text-center border border-white/[0.08] bg-[#12121f]">
                  <div className="font-mono text-2xl font-black" style={{ color: String(color) }}>{value}</div>
                  <div className="text-xs text-gray-500 mt-1">{label}</div>
                </div>
              ))}
            </div>

            <div className="grid gap-4 md:grid-cols-2">
              <div className="rounded-xl p-5 border border-white/[0.08] bg-[#12121f]">
                <div className="text-sm font-semibold text-white mb-3">Actual architecture</div>
                <div className="space-y-2">
                  {result.actual_architecture.components.map(component => (
                    <div key={component.id ?? component.name} className="flex items-center justify-between rounded-lg border border-white/[0.06] px-3 py-2">
                      <span className="text-sm text-gray-300">{component.name}</span>
                      <span className="text-xs font-mono text-gray-500">{component.component_type} · {component.confidence}</span>
                    </div>
                  ))}
                </div>
              </div>
              <div className="rounded-xl p-5 border border-white/[0.08] bg-[#12121f]">
                <div className="text-sm font-semibold text-white mb-3">Expected architecture</div>
                {baseline || result.baseline_id ? (
                  <div className="space-y-3">
                    <div className="rounded-lg border border-emerald-400/20 bg-emerald-400/[0.05] px-3 py-2 text-xs text-emerald-300">
                      Confirmed baseline · <span className="break-all font-mono">{baseline?.baseline_id ?? result.baseline_id}</span>
                    </div>
                    <div className="grid grid-cols-2 gap-2 text-xs text-gray-500">
                      <div>Components<strong className="mt-1 block text-gray-200">{(baseline?.components ?? result.expected_architecture.components).length}</strong></div>
                      <div>Relationships<strong className="mt-1 block text-gray-200">{(baseline?.relationships ?? result.expected_architecture.relationships).length}</strong></div>
                    </div>
                    <div className="max-h-36 overflow-y-auto space-y-1 pr-1">
                      {(baseline?.components ?? result.expected_architecture.components).map(component => (
                        <div key={component.id ?? component.name} className="break-words rounded border border-white/[0.06] px-2 py-1 text-xs text-gray-400">{component.name}</div>
                      ))}
                    </div>
                  </div>
                ) : (
                  <div className="space-y-3">
                    <p className="text-sm text-gray-500">
                      No confirmed baseline exists. This page is showing source-recovered architecture evidence and heuristic drift findings, not an approved expected architecture.
                    </p>
                    {suggestion?.suggested_architecture?.components?.length ? (
                      <div className="rounded-lg border border-cyan-400/20 bg-cyan-400/[0.05] p-3">
                        <div className="text-xs font-semibold text-cyan-300">Suggested architecture · unconfirmed</div>
                        <div className="mt-2 max-h-32 overflow-y-auto space-y-1 pr-1">
                          {suggestion.suggested_architecture.components.map(component => (
                            <div key={component.id ?? component.name} className="break-words rounded border border-white/[0.06] px-2 py-1 text-xs text-gray-400">{component.name}</div>
                          ))}
                        </div>
                      </div>
                    ) : (
                      <p className="text-xs text-gray-600">No architecture suggestion is available for this repository.</p>
                    )}
                    <button onClick={createBaseline} className="w-full rounded-lg border border-violet-400/30 bg-violet-400/10 px-3 py-2 text-xs text-violet-300">
                      Review and confirm source-recovered baseline
                    </button>
                  </div>
                )}
                {suggestion && (
                  <p className="mt-3 text-xs text-gray-500">
                    AI status: {suggestion.ai_status}; {suggestion.confirmed ? "confirmed" : "suggestion only"}
                  </p>
                )}
              </div>
            </div>

            <div className="grid gap-4 lg:grid-cols-[280px_minmax(0,1fr)]">
              <div className="rounded-xl border border-white/[0.08] bg-[#12121f] p-5">
                <div className="text-sm font-semibold text-white">Finding distribution</div>
                <div className="mt-4 space-y-3">
                  {Object.entries(result.drift_score.severity_counts).map(([severity, count]) => (
                    <div key={severity}>
                      <div className="mb-1 flex justify-between text-xs">
                        <span style={{ color: SEVERITY_COLORS[severity] ?? "#94a3b8" }}>{severity}</span>
                        <span className="font-mono text-gray-300">{count}</span>
                      </div>
                      <div className="h-1.5 overflow-hidden rounded-full bg-white/[0.06]">
                        <div className="h-full rounded-full" style={{ width: `${result.violation_count ? count / result.violation_count * 100 : 0}%`, background: SEVERITY_COLORS[severity] ?? "#94a3b8" }} />
                      </div>
                    </div>
                  ))}
                </div>
                <div className="mt-5 grid grid-cols-2 gap-2 text-xs text-gray-500">
                  <div>Circular dependencies<strong className="block text-lg text-orange-300">{result.findings.filter(finding => finding.category === "circular_dependency").length}</strong></div>
                  <div>Coupling findings<strong className="block text-lg text-amber-300">{result.findings.filter(finding => finding.category === "unexpected_coupling").length}</strong></div>
                </div>
              </div>
              <div className="rounded-xl border border-white/[0.08] bg-[#12121f] p-4">
                <div className="mb-3 flex items-center justify-between gap-3">
                  <div className="text-sm font-semibold text-white">Violation paths</div>
                  <div className="text-[10px] font-mono text-gray-500">{selectedFinding ? "Finding highlighted" : "Affected components"}</div>
                </div>
                <DriftViolationGraph findings={result.findings} selected={selectedFinding} />
              </div>
            </div>

            <div className="rounded-xl p-5 border border-white/[0.08] bg-[#12121f]">
              <div className="flex flex-wrap items-center justify-between gap-3 mb-4">
                <div className="text-sm font-semibold text-white">Drift findings ({result.violation_count})</div>
                <select
                  value={category}
                  onChange={event => setCategory(event.target.value)}
                  className="rounded-lg border border-white/[0.10] bg-[#0e0e1a] px-3 py-2 text-xs text-gray-300"
                >
                  <option value="all">All categories</option>
                  {[...new Set(result.findings.map(finding => finding.category))].map(value => (
                    <option key={value} value={value}>{value.split("_").join(" ")}</option>
                  ))}
                </select>
              </div>
              {filteredFindings.length === 0 ? (
                <div className="rounded-lg border border-emerald-400/15 bg-emerald-400/[0.04] p-4 text-sm text-emerald-300">
                  No supported drift findings were detected.
                </div>
              ) : (
                <div className="space-y-2">
                  {filteredFindings.map(finding => (
                    <FindingCard
                      key={finding.id}
                      finding={finding}
                      onSelect={selectedFinding => setSelectedFinding(selectedFinding)}
                    />
                  ))}
                </div>
              )}
            </div>

            <div className="rounded-xl p-5 border border-white/[0.08] bg-[#12121f]">
              <div className="flex items-center gap-2 text-sm font-semibold text-white mb-3">
                <AlertTriangle size={14} className="text-amber-400" /> Analysis coverage
              </div>
              <p className="text-xs text-gray-500">{result.drift_score.explanation}</p>
              <div className="mt-3 grid grid-cols-2 gap-2 sm:grid-cols-5">
                {Object.entries(result.drift_score.breakdown).map(([label, value]) => (
                  <div key={label} className="rounded-lg border border-white/[0.06] px-3 py-2">
                    <div className="font-mono text-sm text-violet-300">+{value}</div>
                    <div className="text-[10px] text-gray-600">{label.split("_").join(" ")}</div>
                  </div>
                ))}
              </div>
              {result.coverage.limitations.length > 0 && (
                <ul className="mt-3 list-disc pl-5 space-y-1">
                  {result.coverage.limitations.map(limit => <li key={limit} className="text-xs text-gray-500">{limit}</li>)}
                </ul>
              )}
              <p className="mt-3 text-xs text-gray-600">{result.drift_score.formula}</p>
            </div>
          </>
        )}
      </div>
    </div>
  )
}
