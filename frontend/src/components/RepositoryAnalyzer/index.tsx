import { lazy, Suspense, useState, useRef, useEffect } from "react"
import { motion, AnimatePresence } from "framer-motion"
import { GitBranch as GitBranchIcon, Loader2, CheckCircle2, ChevronRight, ChevronDown, AlertTriangle, GitBranch, Star, GitFork } from "lucide-react"
import { PRESET_REPOS } from "@/data/mockRepo"
import { useAnalysis } from "@/hooks/useAnalysis"
import type { InitialAnalysisRequest } from "@/hooks/useAnalysis"
import type { BugRiskSummary, RepositoryAnalysis } from "@/services/analysisApi"
import ArchitectureGraph from "./ArchitectureGraph"
import AnalysisCoveragePanel from "./AnalysisCoveragePanel"
import KnowledgeGraph from "./KnowledgeGraph"
import RepositoryTree from "./RepositoryTree"
import SecurityPanel from "./SecurityPanel"
import MetricsPanel from "./MetricsPanel"
import DocumentationPanel from "./DocumentationPanel"
import AIInsights from "./AIInsights"

const DatabaseGraph = lazy(() => import("./DatabaseGraph"))
const RepositoryChat = lazy(() => import("./RepositoryChat"))

// ─── Analysis Input ──────────────────────────────────────────────────────────
function AnalysisInput({ repoUrl, setRepoUrl, onStart, submitLabel }: {
  repoUrl: string
  setRepoUrl: (u: string) => void
  onStart: (repositoryUrl: string) => void
  submitLabel: string
}) {
  const inputRef = useRef<HTMLInputElement>(null)

  return (
    <div className="max-w-3xl mx-auto">
      <div className="relative">
        {/* Input container */}
        <div className="flex flex-col sm:flex-row gap-0 bg-[#0e0e1a] rounded-2xl border border-violet-500/25 overflow-hidden shadow-xl shadow-violet-900/20 focus-within:border-violet-500/60 transition-colors duration-200">
          {/* URL input */}
          <div className="flex items-center gap-3 flex-1 px-5 py-4">
            <GitBranch size={18} className="text-gray-500 shrink-0" />
            <input
              ref={inputRef}
              value={repoUrl}
              onChange={e => setRepoUrl(e.target.value)}
              onKeyDown={e => e.key === "Enter" && onStart(repoUrl)}
              placeholder="https://github.com/owner/repository"
              className="flex-1 bg-transparent text-base text-gray-200 placeholder-gray-600 outline-none font-mono"
            />
          </div>
          {/* Analyze button */}
          <button
            onClick={() => onStart(repoUrl)}
            className="btn-primary text-white font-semibold px-8 py-4 flex items-center justify-center gap-2 text-sm shrink-0 rounded-none sm:rounded-r-2xl"
          >
            <span>{submitLabel}</span>
            <ChevronRight size={16} />
          </button>
        </div>

        {/* Preset repo pills */}
        <div className="flex flex-wrap items-center gap-2 mt-4">
          <span className="text-xs text-gray-600 font-mono">Try:</span>
          {PRESET_REPOS.map(r => (
            <button key={r} onClick={() => { setRepoUrl(`https://github.com/${r}`); inputRef.current?.focus() }}
              className="text-xs font-mono px-3 py-1 rounded-full bg-white/[0.04] border border-white/[0.08] text-gray-400 hover:text-violet-300 hover:border-violet-500/30 transition-all">
              {r}
            </button>
          ))}
        </div>
      </div>
    </div>
  )
}

// ─── Analysis Progress ───────────────────────────────────────────────────────
function AnalysisProgress({ repoUrl }: {
  repoUrl: string
}) {
  return (
    <motion.div
      initial={{ opacity: 0 }}
      animate={{ opacity: 1 }}
      className="fixed inset-0 z-[80] flex min-h-screen flex-col items-center justify-center overflow-hidden px-6 text-center"
      style={{ background: "radial-gradient(circle at 50% 20%, rgba(91,80,240,0.16), transparent 34%), #0d0d18" }}
      role="status"
      aria-live="polite"
    >
      <div className="absolute inset-0 grid-bg opacity-60" />
      <motion.div
        initial={{ scale: 0.92, opacity: 0 }}
        animate={{ scale: 1, opacity: 1 }}
        transition={{ duration: 0.35 }}
        className="relative max-w-2xl"
      >
        <div className="mx-auto mb-8 flex h-20 w-20 items-center justify-center rounded-2xl border border-violet-500/30 bg-violet-500/10 shadow-[0_0_60px_rgba(91,80,240,0.18)]">
          <Loader2 size={34} className="animate-spin text-violet-400" />
        </div>
        <div className="section-label mb-4">Repository analysis</div>
        <h1 className="font-black text-white" style={{ fontSize: "clamp(1.8rem, 5vw, 3.5rem)" }}>
          Inspecting repository evidence
        </h1>
        <div className="mx-auto mt-5 max-w-xl truncate rounded-xl border border-white/[0.08] bg-white/[0.03] px-4 py-3 font-mono text-sm text-gray-300">
          {repoUrl}
        </div>
        <p className="mx-auto mt-5 max-w-lg text-sm leading-relaxed text-gray-500">
          Waiting for GitHub retrieval and backend source analysis to complete. RepoMind is not applying completion percentages or simulated agent stages.
        </p>
        <div className="mt-8 flex flex-wrap justify-center gap-2">
          {[
            "Connecting to GitHub",
            "Retrieving repository structure",
            "Parsing source code",
            "Building dependency relationships",
            "Running static analysis",
            "Preparing repository insights",
          ].map((message, index) => (
            <span
              key={message}
              className="rounded-full border border-violet-400/15 bg-violet-400/[0.05] px-3 py-1.5 text-xs text-gray-400"
              style={{ animation: `pulse-soft 2.4s ease-in-out ${index * 0.12}s infinite` }}
            >
              {message}
            </span>
          ))}
        </div>
      </motion.div>
    </motion.div>
  )
}

// ─── Bug Prediction tab ────────────────────────────────────────────────────────
function contributionEntries(evidence: Record<string, unknown>): [string, number][] {
  if (typeof evidence.contributions !== "object" || evidence.contributions === null) return []
  return Object.entries(evidence.contributions as Record<string, unknown>)
    .filter((entry): entry is [string, number] => typeof entry[1] === "number")
}

export function BugPredictionTab({ bugRisk: suppliedBugRisk }: { bugRisk?: BugRiskSummary | null }) {
  const [query, setQuery] = useState("")
  const [levelFilter, setLevelFilter] = useState("all")
  const [sortBy, setSortBy] = useState("score")
  const [showAllFiles, setShowAllFiles] = useState(false)
  useEffect(() => {
    setShowAllFiles(false)
  }, [suppliedBugRisk])
  if (!suppliedBugRisk || suppliedBugRisk.status === "unavailable" || suppliedBugRisk.status === "failed") {
    return <div className="rounded-xl border border-white/[0.06] bg-[#0e0e1a] p-6 text-center text-sm text-gray-500">Bug Risk analysis unavailable. No risk findings are being inferred.</div>
  }
  if (suppliedBugRisk.status === "no_eligible_files") {
    return <div className="rounded-xl border border-white/[0.06] bg-[#0e0e1a] p-6 text-center text-sm text-gray-500">Bug Risk analysis completed with 0 eligible files. No risk findings were inferred.</div>
  }
  const bugRisk = suppliedBugRisk
  const groups = [
    { label: "Critical Risk Files", level: "critical", color: "#f87171" },
    { label: "High Risk Files", level: "high", color: "#fb923c" },
    { label: "Medium Risk Files", level: "medium", color: "#fbbf24" },
    { label: "Low Risk Files", level: "low", color: "#34d399" },
  ] as const
  const scoreColor = (score: number) => score >= 80 ? "#f87171" : score >= 60 ? "#fb923c" : score >= 30 ? "#fbbf24" : "#34d399"
  return (
    <div>
      <div className="grid grid-cols-2 lg:grid-cols-5 gap-3 mb-6">
        {[
          { label: "Total analyzed files", value: bugRisk.total_files_analyzed, color: "#a5b4fc" },
          { label: "High risk", value: bugRisk.high_risk_count, color: "#fb923c" },
          { label: "Medium risk", value: bugRisk.medium_risk_count, color: "#fbbf24" },
          { label: "Low risk", value: bugRisk.low_risk_count, color: "#34d399" },
          { label: "Critical", value: bugRisk.critical_count, color: "#f87171" },
        ].map(s => (
          <div key={s.label} className="glass rounded-xl p-4 text-center">
            <div className="font-mono font-black text-2xl" style={{ color: s.color }}>{s.value.toLocaleString()}</div>
            <div className="text-xs text-gray-500 mt-1">{s.label}</div>
          </div>
        ))}
      </div>
      <div className="rounded-xl border border-white/[0.08] bg-white/[0.02] px-4 py-3 mb-6 text-xs text-gray-400">
        Predicted Bug Risk uses deterministic static heuristics from this repository's source evidence. It does not prove that a defect exists.
        {bugRisk.formula && <div className="mt-2 text-gray-500">{bugRisk.formula}</div>}
      </div>
      <div className="mb-6 grid gap-4 md:grid-cols-2">
        <div className="rounded-xl border border-white/[0.08] bg-[#12121f] p-4">
          <div className="mb-3 text-xs font-mono uppercase tracking-widest text-gray-500">Risk distribution</div>
          <div className="flex h-28 items-end gap-3">
            {groups.map(group => {
              const count = bugRisk.findings.filter(finding => finding.level === group.level).length
              const max = Math.max(1, ...groups.map(item => bugRisk.findings.filter(finding => finding.level === item.level).length))
              return (
                <div key={group.level} className="flex h-full flex-1 flex-col justify-end text-center">
                  <div className="mb-1 font-mono text-xs text-gray-300">{count}</div>
                  <div className="mx-auto w-full max-w-14 rounded-t-md" style={{ height: `${(count / max) * 72}px`, backgroundColor: `${group.color}55`, border: `1px solid ${group.color}55` }} />
                  <div className="mt-2 text-[10px] text-gray-500">{group.label.replace(" Risk Files", "")}</div>
                </div>
              )
            })}
          </div>
        </div>
        <div className="rounded-xl border border-white/[0.08] bg-[#12121f] p-4">
          <div className="mb-3 text-xs font-mono uppercase tracking-widest text-gray-500">Complexity vs. coupling</div>
          <div className="relative h-28 overflow-hidden rounded-lg border border-white/[0.06] bg-[#0a0a0f]">
            {bugRisk.findings.filter(finding => Number(finding.evidence.ast_complexity) >= 0).slice(0, 80).map((finding, index) => {
              const complexity = Number(finding.evidence.ast_complexity ?? 0)
              const coupling = Number(finding.evidence.dependency_count ?? 0) + Number(finding.evidence.dependent_count ?? 0) + Number(finding.evidence.entity_relationship_count ?? 0)
              return <span key={`${finding.path}-${index}`} title={`${finding.path}: complexity ${complexity}, coupling ${coupling}, risk ${finding.score}`} className="absolute h-2 w-2 rounded-full" style={{ left: `${Math.min(96, complexity / 300 * 100)}%`, bottom: `${Math.min(96, coupling / 20 * 100)}%`, backgroundColor: scoreColor(finding.score), opacity: 0.8 }} />
            })}
            <span className="absolute bottom-2 left-2 text-[9px] text-gray-600">Complexity →</span>
            <span className="absolute left-2 top-2 text-[9px] text-gray-600">Coupling</span>
          </div>
        </div>
      </div>
      <div className="mb-5 flex flex-wrap gap-2">
        <input value={query} onChange={event => { setQuery(event.target.value); setShowAllFiles(false) }} placeholder="Search file, symbol or factor" className="min-w-[220px] flex-1 rounded-lg border border-white/[0.08] bg-[#0a0a0f] px-3 py-2 text-xs text-gray-300" />
        <select value={levelFilter} onChange={event => { setLevelFilter(event.target.value); setShowAllFiles(false) }} className="rounded-lg border border-white/[0.08] bg-[#0a0a0f] px-3 py-2 text-xs text-gray-300">
          <option value="all">All risk levels</option><option value="critical">Critical</option><option value="high">High</option><option value="medium">Medium</option><option value="low">Low</option>
        </select>
        <select value={sortBy} onChange={event => { setSortBy(event.target.value); setShowAllFiles(false) }} className="rounded-lg border border-white/[0.08] bg-[#0a0a0f] px-3 py-2 text-xs text-gray-300">
          <option value="score">Highest risk first</option>
          <option value="path">File path</option>
          <option value="complexity">Highest complexity</option>
          <option value="coupling">Highest coupling</option>
        </select>
      </div>
      {(() => {
        const filtered = bugRisk.findings
          .filter(finding => levelFilter === "all" || finding.level === levelFilter)
          .filter(finding => `${finding.path} ${finding.symbol ?? ""} ${finding.factors.join(" ")}`.toLowerCase().includes(query.trim().toLowerCase()))
          .sort((left, right) => {
            if (sortBy === "path") return left.path.localeCompare(right.path)
            if (sortBy === "complexity") return Number(right.evidence.ast_complexity ?? -1) - Number(left.evidence.ast_complexity ?? -1)
            if (sortBy === "coupling") {
              const coupling = (finding: typeof left) => Number(finding.evidence.dependency_count ?? 0) + Number(finding.evidence.dependent_count ?? 0) + Number(finding.evidence.entity_relationship_count ?? 0)
              return coupling(right) - coupling(left)
            }
            return right.score - left.score || left.path.localeCompare(right.path)
          })
        const searchIsActive = query.trim().length > 0
        const visible = searchIsActive || showAllFiles ? filtered : filtered.slice(0, 5)
        if (visible.length === 0) return <div className="rounded-xl border border-white/[0.06] bg-[#0e0e1a] p-6 text-center text-sm text-gray-500">No files match the active filters.</div>
        return (
          <div className="space-y-2">
            <div className="text-xs text-gray-500" aria-live="polite">
              {searchIsActive
                ? `Showing all ${filtered.length} matching files from the full result set.`
                : `Showing ${visible.length} of ${filtered.length} ranked files${showAllFiles ? "" : " (top five first)"}.`}
            </div>
            {visible.map(finding => (
              <details key={finding.path} className="rounded-xl border border-white/[0.08] bg-[#12121f] overflow-hidden">
                <summary className="cursor-pointer list-none px-4 py-3">
                  <div className="flex items-start gap-3">
                    <div className="min-w-0 flex-1">
                      <div className="break-all font-mono text-sm text-white">{finding.path}{finding.line ? `:${finding.line}` : ""}</div>
                      {finding.symbol && <div className="mt-1 text-xs text-gray-500">{finding.symbol}</div>}
                      {finding.factors.length > 0 && (
                        <div className="mt-2 flex flex-wrap gap-1.5">
                          {finding.factors.slice(0, 3).map(factor => (
                            <span key={factor} className="rounded border border-white/[0.08] px-2 py-1 text-[10px] text-gray-400">{factor}</span>
                          ))}
                        </div>
                      )}
                    </div>
                    <div className="shrink-0 text-right">
                      <div className="font-mono text-xl font-black" style={{ color: scoreColor(finding.score) }}>{finding.score}</div>
                      <div className="text-xs capitalize" style={{ color: scoreColor(finding.score) }}>{finding.level}</div>
                    </div>
                    <ChevronDown size={14} className="mt-1 shrink-0 text-gray-500" />
                  </div>
                </summary>
                <div className="border-t border-white/[0.06] px-4 py-4 space-y-3">
                  <p className="text-xs leading-relaxed text-gray-400">{finding.explanation} Confidence: {finding.confidence}.</p>
                  <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-4">
                    {[{
                      label: "Complexity",
                      value: String(finding.evidence.ast_complexity ?? "unavailable"),
                    }, {
                      label: "Coupling",
                      value: `${String(finding.evidence.dependency_count ?? 0)} deps / ${String(finding.evidence.dependent_count ?? 0)} dependents`,
                    }, {
                      label: "Documentation",
                      value: finding.evidence.documentation_coverage_percent == null ? "unavailable" : `${String(finding.evidence.documentation_coverage_percent)}%`,
                    }, {
                      label: "Security findings",
                      value: String(finding.evidence.security_finding_count ?? 0),
                    }].map(item => (
                      <div key={item.label} className="rounded-lg border border-white/[0.06] px-3 py-2 text-xs text-gray-500">
                        {item.label}<strong className="mt-1 block break-words text-gray-300">{item.value}</strong>
                      </div>
                    ))}
                  </div>
                  {contributionEntries(finding.evidence).length > 0 && (
                    <div className="rounded-lg border border-violet-400/15 bg-violet-400/[0.04] p-3">
                      <div className="mb-2 text-[10px] font-mono uppercase tracking-widest text-violet-300">Score breakdown</div>
                      <div className="flex flex-wrap gap-2">
                        {contributionEntries(finding.evidence).map(([name, value]) => (
                          <span key={name} className="rounded border border-white/[0.08] px-2 py-1 text-xs text-gray-400">{name}: +{value}</span>
                        ))}
                      </div>
                    </div>
                  )}
                </div>
              </details>
            ))}
            {!searchIsActive && filtered.length > 5 && (
              <button type="button" onClick={() => setShowAllFiles(value => !value)} className="w-full rounded-xl border border-violet-400/20 bg-violet-400/[0.05] px-4 py-3 text-xs text-violet-300">
                {showAllFiles ? "Show top five files" : `Show more files (${filtered.length - 5} remaining)`}
              </button>
            )}
          </div>
        )
      })()}
    </div>
  )
}

// ─── Results View ─────────────────────────────────────────────────────────────
const RESULT_TABS = [
  { id: "overview",      label: "Overview" },
  { id: "architecture",  label: "Architecture" },
  { id: "knowledge",     label: "Knowledge Graph" },
  { id: "database",      label: "Database Graph" },
  { id: "security",      label: "Security" },
  { id: "metrics",       label: "Metrics" },
  { id: "bugs",          label: "Bug Prediction" },
  { id: "docs",          label: "Documentation" },
  { id: "assistant",     label: "AI Insights" },
  { id: "repository-chat", label: "Repository Chat" },
]

function ResultsView({ result, onReset }: {
  result: NonNullable<ReturnType<typeof useAnalysis>["result"]>
  onReset: () => void
}) {
  const [tab, setTab] = useState("overview")
  const [chatVisited, setChatVisited] = useState(false)
  const { repository } = result
  const primaryLanguage = Object.entries(repository.languages).sort(([, a], [, b]) => b - a)[0]?.[0] ?? "Unknown"
  const fullName = `${repository.owner}/${repository.name}`

  return (
    <motion.div initial={{ opacity: 0, y: 20 }} animate={{ opacity: 1, y: 0 }}>
      {/* Completion banner */}
      <div className="flex items-center justify-between mb-6 glass rounded-2xl px-5 py-4">
        <div className="flex items-center gap-3">
          <div className="w-8 h-8 rounded-full bg-green-500/20 border border-green-500/30 flex items-center justify-center">
            <CheckCircle2 size={16} className="text-green-400" />
          </div>
          <div>
            <div className="font-semibold text-white text-sm">Analysis Complete</div>
            <div className="text-xs text-gray-500">
              {fullName} · {repository.stars.toLocaleString()} stars · completed at {result.completedAt}
            </div>
          </div>
        </div>
        <div className="flex items-center gap-3">
          <div className="text-right">
            <div className="font-mono text-2xl font-black text-violet-400">{repository.structure.length.toLocaleString()}</div>
            <div className="text-xs text-gray-500">items indexed</div>
          </div>
          <button onClick={onReset} className="btn-secondary text-xs text-gray-400 px-3 py-1.5 rounded-lg">
            New Analysis
          </button>
        </div>
      </div>
      <AnalysisCoveragePanel analysis={repository} />

      {/* Tabs */}
      <div className="flex gap-1 p-1 bg-white/[0.03] rounded-xl border border-white/[0.06] mb-6 overflow-x-auto">
        {RESULT_TABS.map(t => (
          <button
            key={t.id}
            onClick={() => {
              setTab(t.id)
              if (t.id === "repository-chat") setChatVisited(true)
            }}
            className={`px-4 py-2 rounded-lg text-xs font-medium whitespace-nowrap transition-all ${
              tab === t.id ? "bg-violet-600/30 text-violet-300 border border-violet-500/30" : "text-gray-500 hover:text-gray-300"
            }`}
          >
            {t.label}
          </button>
        ))}
      </div>

      {/* Tab content */}
      <AnimatePresence mode="wait">
        {tab !== "repository-chat" && <motion.div
          key={tab}
          initial={{ opacity: 0, y: 8 }}
          animate={{ opacity: 1, y: 0 }}
          exit={{ opacity: 0, y: -8 }}
          transition={{ duration: 0.2 }}
        >
          {tab === "overview" && (
            <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
              <div>
                <div className="font-mono text-xs text-gray-500 uppercase tracking-widest mb-3">Repository Tree</div>
                <div className="glass rounded-xl p-4">
                  <RepositoryTree
                    structure={repository.structure}
                    repositoryName={fullName}
                    sourceFileCount={repository.source_files.length}
                    dependencyCount={repository.dependency_graph.edges.length}
                    primaryLanguage={primaryLanguage}
                    sourceFiles={repository.source_files}
                    astAnalyses={repository.ast_analysis}
                    dependencies={repository.dependency_analysis}
                    entityGraph={repository.entity_graph}
                  />
                </div>
              </div>
              <div>
                <div className="font-mono text-xs text-gray-500 uppercase tracking-widest mb-3">Quick Metrics</div>
                <div className="space-y-3">
                  {[
                    { label: "Repository Items", value: repository.structure.length, color: "#8b5cf6" },
                    { label: "Source Files", value: repository.source_files.length, color: "#06b6d4" },
                    { label: "AST Analyses", value: repository.ast_analysis.length, color: "#34d399" },
                    { label: "Dependency Edges", value: repository.dependency_graph.edges.length, color: "#fbbf6e" },
                    { label: "Entity Nodes", value: repository.entity_graph.nodes.length, color: "#f472b6" },
                    { label: "Architecture Components", value: repository.architecture_analysis.components.length, color: "#ef4444" },
                  ].map(s => (
                    <div key={s.label} className="flex items-center gap-3 glass rounded-xl px-4 py-3">
                      <span className="text-xs text-gray-400 w-36 shrink-0">{s.label}</span>
                      <span className="ml-auto font-mono text-sm font-bold" style={{ color: s.color }}>{s.value.toLocaleString()}</span>
                    </div>
                  ))}
                </div>

                {/* Risk summary */}
                <div className="mt-4 rounded-xl p-4 bg-[#0e0e1a] border border-yellow-500/15">
                  <div className="flex items-center gap-2 mb-2">
                    <AlertTriangle size={14} className="text-yellow-400" />
                    <span className="text-xs font-semibold text-yellow-400">Repository Context</span>
                  </div>
                  <div className="text-sm text-white font-medium">{repository.description ?? fullName}</div>
                  <div className="text-xs text-gray-500 mt-0.5">Default branch: {repository.default_branch} · Primary language: {primaryLanguage}</div>
                </div>
              </div>
            </div>
          )}

          {tab === "architecture" && (
            <div>
              <div className="flex items-center gap-4 mb-3 text-xs font-mono text-gray-500">
                <span>Components: <strong className="text-gray-300">{repository.architecture_analysis?.components?.length ?? 0}</strong></span>
                <span>Relationships: <strong className="text-gray-300">{repository.architecture_analysis?.relationships?.length ?? 0}</strong></span>
              </div>
              <ArchitectureGraph analysis={repository.architecture_analysis} repository={repository} />
            </div>
          )}
          {tab === "knowledge"    && <KnowledgeGraph graph={repository.entity_graph} repository={repository} />}
          {tab === "database"     && (
            <Suspense fallback={<div className="rounded-xl border border-white/[0.06] bg-[#07070e] p-6 text-center text-xs text-gray-500" role="status">Loading Database Graph…</div>}>
              <DatabaseGraph analysis={repository} />
            </Suspense>
          )}
          {tab === "security"     && <SecurityPanel repository={repository} analysis={repository.security_analysis} coverage={repository.coverage} analysisId={repository.analysis_id} />}
          {tab === "metrics"      && <MetricsPanel metrics={repository.metrics} />}
          {tab === "bugs"         && <div className="glass rounded-2xl p-6"><BugPredictionTab bugRisk={repository.bug_risk_analysis} /></div>}
          {tab === "docs"         && <div className="glass rounded-2xl p-6"><DocumentationPanel analysis={repository.documentation_analysis} /></div>}
          {tab === "assistant"    && <div className="glass rounded-2xl p-6"><AIInsights repository={repository} /></div>}
        </motion.div>}
      </AnimatePresence>
      {chatVisited && (
        <div className={tab === "repository-chat" ? "" : "hidden"}>
          <Suspense fallback={<div className="rounded-xl border border-white/[0.06] bg-[#07070e] p-6 text-center text-xs text-gray-500" role="status">Loading Repository Chat…</div>}>
            <RepositoryChat
              key={`${repository.analysis_id ?? ""}:${repository.coverage?.commit_id ?? ""}`}
              repository={repository}
            />
          </Suspense>
        </div>
      )}
    </motion.div>
  )
}

// ─── Repository Analyzer (main export) ───────────────────────────────────────
export default function RepositoryAnalyzer({
  initialAnalysisRequest,
  onInitialAnalysisRequestConsumed,
  initialTransferId,
}: {
  initialAnalysisRequest?: InitialAnalysisRequest | null
  onInitialAnalysisRequestConsumed?: (id: string) => void
  initialTransferId?: string | null
}) {
  const transferCanStart = initialTransferId !== undefined
  const { state, phases, currentPhase, phaseProgress, result, error, persistenceWarning, repoUrl, setRepoUrl, startAnalysis, loadTransferredAnalysis, reset } = useAnalysis(
    initialAnalysisRequest,
    initialTransferId !== undefined,
    transferCanStart,
  )
  const startedInitialRequest = useRef<string | null>(null)

  useEffect(() => {
    const request = initialAnalysisRequest
    if (!request || startedInitialRequest.current === request.id) return
    startedInitialRequest.current = request.id
    void startAnalysis(request.repositoryUrl)
    onInitialAnalysisRequestConsumed?.(request.id)
  }, [initialAnalysisRequest?.id, initialAnalysisRequest?.repositoryUrl, startAnalysis, onInitialAnalysisRequestConsumed])
  useEffect(() => {
    if (initialTransferId !== undefined) {
      void loadTransferredAnalysis(initialTransferId ?? "")
    }
  }, [initialTransferId, loadTransferredAnalysis])

  const submitAnalysis = (requestedUrl = repoUrl) => {
    if (initialTransferId !== undefined) {
      void loadTransferredAnalysis(initialTransferId ?? "")
    } else {
      void startAnalysis(requestedUrl)
    }
  }

  return (
    <>
      {state === "running" && <AnalysisProgress repoUrl={repoUrl} />}
      {state !== "running" && (
    <section id="product" className="py-16 relative min-h-screen">
      <div className="absolute inset-0 pointer-events-none"
        style={{ background: "radial-gradient(ellipse at 50% 0%, rgba(124,58,237,0.06) 0%, transparent 55%)" }} />

      <div className="max-w-5xl mx-auto px-6 relative z-10">
        {/* Section header — only when idle */}
        {(state === "idle" || state === "error") && (
          <div className="text-center mb-12">
            <div className="section-label mb-4">Repository Workspace</div>
            <h2 className="font-black text-white leading-tight" style={{ fontSize: "clamp(1.8rem, 4vw, 3rem)" }}>
              Analyze Any Repository.
            </h2>
            <p className="mt-3 text-gray-500 text-sm max-w-lg mx-auto">
              Enter a public GitHub repository URL. RepoMind will use the configured backend to recover architecture, dependencies and static analysis evidence.
            </p>
          </div>
        )}

        {/* State machine */}
        {state === "restoring" && (
          <div className="max-w-3xl mx-auto mb-6 rounded-xl border border-white/[0.08] bg-[#12121f] p-5 text-center text-sm text-gray-400" role="status" aria-live="polite">
            Restoring the saved repository analysis…
          </div>
        )}
        <AnimatePresence mode="wait">
          {(state === "idle" || state === "error") && (
            <motion.div key="idle" initial={{ opacity: 0, y: 10 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0, y: -10 }}>
              {error && (
                <div className="max-w-3xl mx-auto mb-5 flex flex-wrap items-center justify-between gap-3 rounded-xl border border-red-500/20 bg-red-500/5 px-4 py-3 text-sm text-red-300" role="alert">
                  <span>{error}</span>
                  {initialTransferId !== undefined && (
                    <button
                      type="button"
                      onClick={() => void loadTransferredAnalysis(initialTransferId ?? "")}
                      className="rounded-lg border border-red-400/20 px-3 py-1.5 text-xs text-red-200 hover:bg-red-400/10"
                    >
                      Retry loading result
                    </button>
                  )}
                  {initialTransferId === undefined && (
                    <button
                      type="button"
                      onClick={() => submitAnalysis()}
                      className="rounded-lg border border-red-400/20 px-3 py-1.5 text-xs text-red-200 hover:bg-red-400/10"
                    >
                      Retry analysis
                    </button>
                  )}
                </div>
              )}
              <AnalysisInput
                repoUrl={repoUrl}
                setRepoUrl={setRepoUrl}
                onStart={submitAnalysis}
                submitLabel={initialTransferId !== undefined ? "Load Transferred Analysis" : "Analyze Repository"}
              />
              {/* How it looks hint */}
              <div className="mt-10 text-center">
                <div className="inline-flex items-center gap-2 text-xs text-gray-600 font-mono">
                  <span className="w-px h-4 bg-gray-700" />
                  Analysis is processed by the RepoMind backend
                  <span className="w-px h-4 bg-gray-700" />
                </div>
              </div>
            </motion.div>
          )}

          {state === "loading-transfer" && (
            <motion.div key="loading-transfer" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} className="fixed inset-0 z-[80] flex items-center justify-center px-6" style={{ background: "#0d0d18" }} role="status" aria-live="polite">
              <div className="glass flex max-w-xl items-center gap-4 rounded-2xl p-6">
                <Loader2 size={22} className="animate-spin text-violet-400" />
                <div className="text-left">
                  <div className="text-sm font-semibold text-white">Loading transferred analysis</div>
                  <div className="mt-1 text-xs text-gray-500">Retrieving the completed repository results. Analysis will not run again.</div>
                </div>
              </div>
            </motion.div>
          )}

          {state === "complete" && result && (
            <motion.div key="complete" initial={{ opacity: 0 }} animate={{ opacity: 1 }}>
              {persistenceWarning && (
                <div className="mb-5 rounded-xl border border-amber-500/20 bg-amber-500/5 px-4 py-3 text-sm text-amber-200" role="status">
                  {persistenceWarning}
                </div>
              )}
              <ResultsView result={result} onReset={reset} />
            </motion.div>
          )}
        </AnimatePresence>
      </div>
    </section>
      )}
    </>
  )
}
