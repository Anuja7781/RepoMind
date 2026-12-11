import { useEffect, useState } from "react"
import {
  ArrowLeft,
  CheckCircle2,
  Clock3,
  GitBranch,
  GitCommit,
  ShieldAlert,
  X,
} from "lucide-react"
import type { SecurityFinding } from "@/services/analysisApi"
import type { AnalysisDetail } from "@/services/dashboardApi"
import { getSecurityPresentation } from "@/services/analysisApi"

type DetailTab = "overview" | "changes"


interface Props {
  detail: AnalysisDetail
  onClose: () => void
  onBackToHistory: () => void
}

const TABS: Array<{ id: DetailTab; label: string }> = [
  { id: "overview", label: "Overview" },
  { id: "changes", label: "What Changed?" },
]

function SeverityBadge({ severity }: { severity: string }) {
  const colors: Record<string, string> = {
    critical: "border-red-500/20 bg-red-500/10 text-red-300",
    high: "border-orange-500/20 bg-orange-500/10 text-orange-300",
    medium: "border-amber-500/20 bg-amber-500/10 text-amber-300",
    low: "border-emerald-500/20 bg-emerald-500/10 text-emerald-300",
    informational: "border-slate-500/20 bg-slate-500/10 text-slate-300",
  }
  return (
    <span className={`rounded-full border px-2 py-1 text-[10px] capitalize ${colors[severity] || colors.informational}`}>
      {severity}
    </span>
  )
}

function MissingSection({ title }: { title: string }) {
  return (
    <div className="rounded-xl border border-white/[0.08] bg-[#12121f] p-8 text-center">
      <div className="text-sm font-semibold text-gray-300">{title}</div>
      <p className="mt-2 text-xs text-gray-500">Not available for this analysis.</p>
    </div>
  )
}

export default function AnalysisDetailDrawer({ detail, onClose, onBackToHistory }: Props) {
  const [tab, setTab] = useState<DetailTab>("overview")
  const [showDebug, setShowDebug] = useState(false)
  const snapshot = detail.snapshot

  useEffect(() => {
    setTab("overview")
  }, [detail.id])

  const security = snapshot?.security_analysis
  const findings = security?.findings || []
  const securityPresentation = security
    ? getSecurityPresentation(security, snapshot?.coverage)
    : null
  const counts = {
    critical: securityPresentation?.findings.filter(item => item.severity === "critical").length || 0,
    high: securityPresentation?.findings.filter(item => item.severity === "high").length || 0,
    medium: securityPresentation?.findings.filter(item => item.severity === "medium").length || 0,
    low: securityPresentation?.findings.filter(item => item.severity === "low").length || 0,
    informational: securityPresentation?.findings.filter(item => item.severity === "informational").length || 0,
  }

  return (
    <div className="fixed inset-0 z-[95] flex justify-end bg-black/70" role="dialog" aria-modal="true" aria-label="Analysis details">
      <div className="flex h-full w-full max-w-6xl flex-col border-l border-white/[0.08] bg-[#0d0d18] shadow-2xl">
        <header className="border-b border-white/[0.07] px-5 py-5 sm:px-7">
          <div className="mb-4 flex items-center justify-between">
            <button onClick={onBackToHistory} className="flex items-center gap-2 text-xs text-violet-300 hover:text-violet-200">
              <ArrowLeft size={14} />Return to Analysis History
            </button>
            <button onClick={onClose} aria-label="Close" className="text-gray-500 hover:text-white"><X size={18} /></button>
          </div>
          <div className="flex flex-col gap-4 lg:flex-row lg:items-end lg:justify-between">
            <div>
              <div className="text-[10px] font-mono uppercase tracking-widest text-violet-400">Saved Analysis Report</div>
              <h1 className="mt-2 text-xl font-black text-white sm:text-2xl">
                {detail.repository || (snapshot ? `${snapshot.owner}/${snapshot.name}` : "Repository Analysis")}
              </h1>
              <div className="mt-3 flex flex-wrap gap-x-5 gap-y-2 text-xs text-gray-500">
                <span className="flex items-center gap-1.5"><GitBranch size={12} />{detail.branch || "Branch unavailable"}</span>
                <span className="flex items-center gap-1.5"><GitCommit size={12} />{detail.commit_sha || "Commit unavailable"}</span>
                <span className="flex items-center gap-1.5"><Clock3 size={12} />{new Date(detail.started_at).toLocaleString()}</span>
              </div>
            </div>
            <div className="flex flex-wrap items-center gap-2 text-[11px]">
              <span className="rounded-full border border-violet-500/20 bg-violet-500/[0.07] px-3 py-1.5 text-violet-300">
                {detail.trigger_type === "scheduled" ? "Scheduled" : "Manual"}
              </span>
              <span className="rounded-full border border-emerald-500/20 bg-emerald-500/[0.07] px-3 py-1.5 text-emerald-300 capitalize">
                {detail.status}
              </span>
              <span className="rounded-full border border-white/[0.08] px-3 py-1.5 text-gray-400">
                {detail.duration_seconds != null ? `${detail.duration_seconds.toFixed(1)} seconds` : "Duration unavailable"}
              </span>
            </div>
          </div>
        </header>

        <nav className="flex shrink-0 overflow-x-auto border-b border-white/[0.07] px-5 sm:px-7" aria-label="Analysis detail sections">
          {TABS.map(item => (
            <button
              key={item.id}
              onClick={() => setTab(item.id)}
              className={`whitespace-nowrap border-b-2 px-3 py-3 text-xs font-medium ${tab === item.id ? "border-violet-500 text-violet-300" : "border-transparent text-gray-500 hover:text-gray-300"}`}
            >
              {item.label}
            </button>
          ))}
        </nav>

        <main className="flex-1 overflow-y-auto px-5 py-6 sm:px-7">
          {tab === "overview" && (
            <div className="space-y-5">
              <section className="grid gap-3 md:grid-cols-2 xl:grid-cols-5">
                <div className="rounded-xl border border-white/[0.08] bg-[#12121f] p-4">
                  <div className="text-[10px] font-mono uppercase tracking-widest text-gray-500">Repository Health</div>
                  <div className="mt-2 text-xl font-black text-white">
                    {securityPresentation?.posture != null ? `${securityPresentation.posture.toFixed(1)} / 10` : "Unavailable"}
                  </div>
                  <p className="mt-1 text-xs text-gray-500">RepoMind security posture</p>
                </div>
                <div className="rounded-xl border border-white/[0.08] bg-[#12121f] p-4">
                  <div className="text-[10px] font-mono uppercase tracking-widest text-gray-500">Security Findings</div>
                  <div className="mt-2 text-xl font-black text-white">{securityPresentation?.uniqueCount ?? findings.length}</div>
                  <div className="mt-2 flex flex-wrap gap-1.5">
                    {(["critical", "high", "medium", "low", "informational"] as const).map(severity => (
                      <SeverityBadge key={severity} severity={severity} />
                    ))}
                  </div>
                </div>
                <div className="rounded-xl border border-white/[0.08] bg-[#12121f] p-4">
                  <div className="text-[10px] font-mono uppercase tracking-widest text-gray-500">Architecture</div>
                  <div className="mt-2 text-xl font-black text-white">{snapshot?.architecture_analysis?.components?.length ?? "N/A"}</div>
                  <p className="mt-1 text-xs text-gray-500">{snapshot ? "Architecture components recovered" : "Not available"}</p>
                </div>
                <div className="rounded-xl border border-white/[0.08] bg-[#12121f] p-4">
                  <div className="text-[10px] font-mono uppercase tracking-widest text-gray-500">Change Impact</div>
                  <div className="mt-2 text-xl font-black text-white">{snapshot?.entity_graph?.nodes?.length ?? "N/A"}</div>
                  <p className="mt-1 text-xs text-gray-500">{snapshot ? "Entity nodes indexed" : "Not available"}</p>
                </div>
                <div className="rounded-xl border border-white/[0.08] bg-[#12121f] p-4">
                  <div className="text-[10px] font-mono uppercase tracking-widest text-gray-500">Database</div>
                  <div className="mt-2 text-xl font-black text-white">
                    {detail.results.some(result => result.result_type === "database_graph") ? "Available" : "N/A"}
                  </div>
                  <p className="mt-1 text-xs text-gray-500">Saved database intelligence</p>
                </div>
              </section>

              <section className="grid gap-4 lg:grid-cols-2">
                <div className="rounded-xl border border-white/[0.08] bg-[#12121f] p-5">
                  <h2 className="text-sm font-semibold text-white">Executive Summary</h2>
                  {snapshot ? (
                    <div className="mt-3 space-y-3 text-xs leading-relaxed text-gray-400">
                      <p>{snapshot.description || "No repository description was available in this snapshot."}</p>
                      {security && (
                        <p>
                          The security scan found {securityPresentation?.uniqueCount ?? findings.length} findings:
                          {" "}{counts.critical} critical, {counts.high} high, {counts.medium} medium, {counts.low} low, and {counts.informational} informational.
                        </p>
                      )}
                      {snapshot.architecture_analysis?.description && <p>{snapshot.architecture_analysis.description}</p>}
                    </div>
                  ) : <p className="mt-3 text-xs text-gray-500">The saved repository snapshot is unavailable.</p>}
                </div>
                <div className="rounded-xl border border-white/[0.08] bg-[#12121f] p-5">
                  <h2 className="text-sm font-semibold text-white">Recommended Next Actions</h2>
                  {security?.consolidated_recommendations?.length ? (
                    <ul className="mt-3 space-y-2">
                      {security.consolidated_recommendations.slice(0, 5).map(item => (
                        <li key={item.rule_id} className="flex gap-2 text-xs text-gray-400">
                          <ShieldAlert size={13} className="mt-0.5 shrink-0 text-violet-400" />
                          <span>
                            {item.recommendation}
                            {item.locations.length > 0 && (
                              <span className="mt-1 block font-mono text-[10px] text-gray-600">
                                {item.locations.slice(0, 4).join(", ")}
                                {item.locations.length > 4 ? `, +${item.locations.length - 4} more` : ""}
                              </span>
                            )}
                          </span>
                        </li>
                      ))}
                    </ul>
                  ) : findings.length > 0 ? (
                    <ul className="mt-3 space-y-2">
                      {[...new Map(findings.map(finding => [finding.recommendation || finding.title, finding])).values()].slice(0, 5).map(finding => (
                        <li key={finding.id} className="flex gap-2 text-xs text-gray-400">
                          <ShieldAlert size={13} className="mt-0.5 shrink-0 text-violet-400" />
                          <span>{finding.recommendation || finding.title}</span>
                        </li>
                      ))}
                    </ul>
                  ) : <p className="mt-3 text-xs text-gray-500">No saved findings require a recommendation.</p>}
                </div>
              </section>

              {detail.error_message && (
                <div className="rounded-xl border border-red-500/20 bg-red-500/[0.06] p-4 text-xs text-red-300">
                  Analysis error: {detail.error_message}
                </div>
              )}
            </div>
          )}

          {tab === "changes" && (
            <div className="space-y-4">
              {!detail.comparison.baseline_exists ? (
                <div className="rounded-xl border border-violet-500/15 bg-violet-500/[0.04] p-6">
                  <div className="flex items-center gap-2 text-sm font-semibold text-violet-300"><CheckCircle2 size={16} />First successful analysis baseline</div>
                  <p className="mt-2 text-xs leading-relaxed text-gray-500">
                    No previous successful analysis exists for this repository. Run or schedule another successful analysis to enable change comparison.
                  </p>
                </div>
              ) : (
                <>
                  <div className="rounded-xl border border-white/[0.08] bg-[#12121f] p-4">
                    <div className="text-xs text-gray-500">Compared with previous successful analysis</div>
                    <div className="mt-1 font-mono text-xs text-gray-300">{detail.comparison.previous_commit_sha || detail.comparison.previous_run_id || "Previous run unavailable"}</div>
                  </div>
                  {(() => {
                    const securityChanges =
                      detail.comparison.security.new.length
                      + detail.comparison.security.resolved.length
                      + detail.comparison.security.modified.length
                    const architectureChanges =
                      detail.comparison.architecture.added.length
                      + detail.comparison.architecture.removed.length
                    const databaseChanges = detail.comparison.database.available
                      ? detail.comparison.database.added.length + detail.comparison.database.removed.length
                      : 0
                    const impactChanges =
                      detail.comparison.change_impact.added.length
                      + detail.comparison.change_impact.removed.length
                    if (!securityChanges && !architectureChanges && !databaseChanges && !impactChanges) {
                      return (
                        <div className="rounded-xl border border-emerald-500/15 bg-emerald-500/[0.04] p-5">
                          <div className="text-sm font-semibold text-emerald-300">No new significant risks or changes detected</div>
                          <p className="mt-2 text-xs leading-relaxed text-gray-500">
                            No new significant risks or changes were detected since the previous successful analysis. Your existing findings remain available in Security Analysis.
                          </p>
                        </div>
                      )
                    }
                    return null
                  })()}
                  <ChangeRiskGroup title="New security risks" items={detail.comparison.security.new} tone="text-red-300" />
                  <ChangeRiskGroup title="Resolved security risks" items={detail.comparison.security.resolved} tone="text-emerald-300" />
                  <ChangeGroup title="Modified security findings" items={detail.comparison.security.modified} tone="text-amber-300" />
                  <ChangeStringGroup title="Architecture dependencies added" items={detail.comparison.architecture.added} />
                  <ChangeStringGroup title="Architecture dependencies removed" items={detail.comparison.architecture.removed} />
                  {detail.comparison.database.available ? (
                    <>
                      <ChangeStringGroup title="Database artifacts added" items={detail.comparison.database.added} />
                      <ChangeStringGroup title="Database artifacts removed" items={detail.comparison.database.removed} />
                    </>
                  ) : <MissingSection title="Database schema comparison" />}
                  <ChangeStringGroup title="Newly affected entities" items={detail.comparison.change_impact.added} />
                  <ChangeStringGroup title="Removed entities" items={detail.comparison.change_impact.removed} />
                </>
              )}
            </div>
          )}

          <details className="mt-6 rounded-lg border border-white/[0.06] px-4 py-3">
            <summary
              className="cursor-pointer text-[11px] text-gray-500"
              onClick={() => setShowDebug(value => !value)}
            >
              Developer payload
            </summary>
            {showDebug && (
              <pre className="mt-3 max-h-96 overflow-auto whitespace-pre-wrap text-[11px] text-gray-500">
                {JSON.stringify(detail, null, 2)}
              </pre>
            )}
          </details>
        </main>
      </div>
    </div>
  )
}

function ChangeRiskGroup({
  title,
  items,
  tone,
}: {
  title: string
  items: Array<{ rule_id: string; title: string; severity: string; count: number; locations: string[] }>
  tone: string
}) {
  if (items.length === 0) return null
  return (
    <section className="rounded-xl border border-white/[0.08] bg-[#12121f] p-4">
      <h3 className={`text-xs font-semibold ${tone}`}>{title} ({items.length})</h3>
      <div className="mt-3 space-y-2">
        {items.map(item => (
          <div key={item.rule_id} className="rounded-lg border border-white/[0.06] bg-white/[0.02] px-3 py-3">
            <div className="flex items-center justify-between gap-3">
              <div className="text-xs font-semibold text-gray-300">{item.title}</div>
              <SeverityBadge severity={item.severity} />
            </div>
            <div className="mt-2 text-[11px] text-gray-500">
              {item.count === 1
                ? "1 affected location"
                : `${item.locations.length} affected files`}
            </div>
            {item.locations.length > 0 && (
              <div className="mt-2 flex flex-wrap gap-1.5">
                {item.locations.slice(0, 6).map(location => (
                  <span key={location} className="rounded border border-white/[0.06] px-2 py-1 font-mono text-[10px] text-gray-500">{location}</span>
                ))}
                {item.locations.length > 6 && <span className="text-[10px] text-gray-600">+{item.locations.length - 6} more</span>}
              </div>
            )}
          </div>
        ))}
      </div>
    </section>
  )
}

function ChangeGroup({ title, items, tone }: { title: string; items: unknown[]; tone: string }) {
  return (
    <section className="rounded-xl border border-white/[0.08] bg-[#12121f] p-4">
      <h3 className={`text-xs font-semibold ${tone}`}>{title} ({items.length})</h3>
      {items.length === 0 ? (
        <p className="mt-2 text-xs text-gray-600">No changes supported by the saved snapshots.</p>
      ) : (
        <div className="mt-3 space-y-2">
          {items.slice(0, 20).map((item, index) => {
            const finding = item as Record<string, unknown>
            const current = finding.current as SecurityFinding | undefined
            const previous = finding.previous as SecurityFinding | undefined
            const value = current || previous || finding
            const titleValue = typeof value === "object" && value && "title" in value
              ? String((value as { title?: unknown }).title || "Unnamed finding")
              : String(value)
            return (
              <div key={index} className="rounded-lg border border-white/[0.06] bg-white/[0.02] px-3 py-2 text-xs text-gray-400">
                {titleValue}
              </div>
            )
          })}
        </div>
      )}
    </section>
  )
}

function ChangeStringGroup({ title, items }: { title: string; items: string[] }) {
  return (
    <section className="rounded-xl border border-white/[0.08] bg-[#12121f] p-4">
      <h3 className="text-xs font-semibold text-gray-300">{title} ({items.length})</h3>
      {items.length === 0 ? (
        <p className="mt-2 text-xs text-gray-600">No supported changes detected.</p>
      ) : (
        <ul className="mt-3 space-y-1">
          {items.slice(0, 30).map((item, index) => (
            <li key={index} className="break-all rounded-lg border border-white/[0.06] bg-white/[0.02] px-3 py-2 font-mono text-[11px] text-gray-400">{item}</li>
          ))}
        </ul>
      )}
    </section>
  )
}
