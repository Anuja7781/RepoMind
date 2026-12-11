import { useEffect, useState } from "react"
import { ChevronDown, ChevronRight, ShieldAlert } from "lucide-react"
import type { AnalysisCoverage, RepositoryAnalysis, SecurityAnalysis, SecurityFinding } from "@/services/analysisApi"
import { getSecurityPresentation } from "@/services/analysisApi"

const SEVERITY_ORDER = ["critical", "high", "medium", "low", "informational"] as const
type Severity = (typeof SEVERITY_ORDER)[number]

const SEV_CONFIG: Record<Severity, { color: string; bg: string; label: string; order: number }> = {
  critical: { color: "#ef4444", bg: "#ef444415", label: "Critical", order: 0 },
  high: { color: "#f97316", bg: "#f9731615", label: "High", order: 1 },
  medium: { color: "#fbbf24", bg: "#fbbf2415", label: "Medium", order: 2 },
  low: { color: "#34d399", bg: "#34d39915", label: "Low", order: 3 },
  informational: { color: "#94a3b8", bg: "#94a3b815", label: "Informational", order: 4 },
}

const CONFIDENCE_ORDER: Record<string, number> = { high: 0, medium: 1, low: 2 }
const DISPLAY_LIMIT = 5

function severityFor(value: string): Severity {
  return value in SEV_CONFIG ? value as Severity : "informational"
}

function FindingCard({ finding }: { finding: SecurityFinding }) {
  const [open, setOpen] = useState(false)
  const severity = severityFor(finding.severity)
  const cfg = SEV_CONFIG[severity]
  const evidenceAvailable = finding.evidence_status !== "unavailable" && Boolean(finding.evidence?.trim())
  const location = finding.line == null
    ? finding.file
    : `${finding.file}:${finding.line}${finding.line_end != null && finding.line_end > finding.line ? `-${finding.line_end}` : ""}`
  const statusLabel = finding.status_label || "potential"
  const statusConfig = {
    confirmed: { label: "Confirmed", color: "#ef4444", bg: "#ef444415" },
    potential: { label: "Potential", color: "#fbbf24", bg: "#fbbf2415" },
    informational: { label: "Informational", color: "#94a3b8", bg: "#94a3b815" },
  }[statusLabel]

  return (
    <details
      className="finding-card rounded-xl border overflow-hidden transition-colors"
      style={{ borderColor: open ? `${cfg.color}40` : "rgba(255,255,255,0.08)", backgroundColor: open ? cfg.bg : "rgba(14,14,26,0.6)" }}
      onToggle={event => setOpen(event.currentTarget.open)}
    >
      <summary className="cursor-pointer list-none px-4 py-3">
        <div className="flex items-start gap-3">
          <span className="mt-0.5 flex-shrink-0 w-5 h-5 rounded-md flex items-center justify-center" style={{ backgroundColor: cfg.bg }}>
            <ShieldAlert size={11} style={{ color: cfg.color }} />
          </span>
          <div className="min-w-0 flex-1">
            <div className="flex flex-wrap items-center gap-2">
              <span className="rounded px-1.5 py-0.5 text-[11px] font-mono" style={{ backgroundColor: cfg.bg, color: cfg.color }}>{cfg.label}</span>
              <span className="rounded border border-white/[0.08] px-1.5 py-0.5 text-[11px] text-gray-400">
                {finding.confidence} confidence
              </span>
              <span className="rounded px-1.5 py-0.5 text-[11px]" style={{ color: statusConfig.color, backgroundColor: statusConfig.bg }}>
                {statusConfig.label}
              </span>
              <span className="text-[11px] text-gray-500">{finding.category}</span>
            </div>
            <div className="mt-1 break-words text-sm font-semibold text-gray-200">{finding.title}</div>
            <div className="mt-1 break-all font-mono text-[11px] text-gray-500">{location}</div>
          </div>
          <span className="flex-shrink-0 text-gray-600" aria-hidden="true">
            {open ? <ChevronDown size={14} /> : <ChevronRight size={14} />}
          </span>
        </div>
      </summary>
      <div className="space-y-3 border-t border-white/[0.06] px-4 pb-4 pt-3">
        <div>
          <div className="mb-1 text-xs font-medium text-gray-300">Why it was flagged</div>
          <p className="text-xs leading-relaxed text-gray-400">{finding.description || "Explanation unavailable in this result."}</p>
        </div>
        {finding.impact && (
          <div>
            <div className="mb-1 text-xs font-medium text-gray-300">Potential impact</div>
            <p className="text-xs leading-relaxed text-gray-400">{finding.impact}</p>
          </div>
        )}
        {(finding.untrusted_source || finding.vulnerable_sink || finding.vulnerability_path?.length) && (
          <div className="grid gap-2 md:grid-cols-2">
            {finding.untrusted_source && (
              <div className="rounded-lg border border-white/[0.06] bg-white/[0.02] p-3">
                <div className="mb-1 text-[11px] text-gray-500">Untrusted source</div>
                <div className="font-mono text-xs text-amber-300">{finding.untrusted_source}</div>
              </div>
            )}
            {finding.vulnerable_sink && (
              <div className="rounded-lg border border-white/[0.06] bg-white/[0.02] p-3">
                <div className="mb-1 text-[11px] text-gray-500">Vulnerable sink</div>
                <div className="font-mono text-xs text-red-300">{finding.vulnerable_sink}</div>
              </div>
            )}
            {finding.vulnerability_path?.length ? (
              <div className="rounded-lg border border-white/[0.06] bg-white/[0.02] p-3 md:col-span-2">
                <div className="mb-1 text-[11px] text-gray-500">Evidence path</div>
                <div className="text-xs text-gray-400">{finding.vulnerability_path.join(" → ")}</div>
              </div>
            ) : null}
          </div>
        )}
        <div className="rounded-lg border border-violet-500/15 bg-violet-500/5 p-3">
          <div className="mb-1 font-mono text-xs text-violet-300/70">Source evidence</div>
          {evidenceAvailable
            ? <pre className="whitespace-pre-wrap break-words font-mono text-xs leading-relaxed text-gray-400">{finding.evidence}</pre>
            : <p className="text-xs text-gray-500">Source evidence is unavailable; this finding cannot be independently verified from the response.</p>}
        </div>
        <div className="rounded-lg border border-green-500/15 bg-green-500/5 p-3">
          <div className="mb-1 font-mono text-xs text-green-400/70">Recommended action</div>
          <p className="text-xs leading-relaxed text-gray-400">{finding.recommendation || "No remediation guidance was included in this result."}</p>
        </div>
        {finding.corrected_code && (
          <div className="rounded-lg border border-emerald-500/15 bg-emerald-500/5 p-3">
            <div className="mb-1 font-mono text-xs text-emerald-400/70">Corrected code example</div>
            <pre className="whitespace-pre-wrap break-words font-mono text-xs text-gray-300">{finding.corrected_code}</pre>
          </div>
        )}
        <div className="grid gap-3 md:grid-cols-3">
          <div className="rounded-lg border border-white/[0.06] bg-white/[0.02] p-3">
            <div className="text-[11px] text-gray-500">RepoMind finding risk</div>
            <div className="mt-1 font-mono text-lg font-bold text-violet-300">{finding.repo_risk_score?.toFixed(1) ?? "0.0"} / 10</div>
            {finding.repo_risk_factors && <div className="mt-2 space-y-1 text-[10px] text-gray-500">{Object.entries(finding.repo_risk_factors).map(([factor, points]) => <div key={factor}>{factor}: +{points}</div>)}</div>}
          </div>
          <div className="rounded-lg border border-white/[0.06] bg-white/[0.02] p-3">
            <div className="text-[11px] text-gray-500">Detection confidence</div>
            <div className="mt-1 font-mono text-lg font-bold text-cyan-300">{finding.confidence_score ?? 50}%</div>
            <p className="mt-1 text-[10px] leading-relaxed text-gray-500">{finding.confidence_rationale || "Evidence supports limited static confidence."}</p>
          </div>
          <div className="rounded-lg border border-white/[0.06] bg-white/[0.02] p-3">
            <div className="text-[11px] text-gray-500">Official CVSS</div>
            {finding.cvss ? (
              <div className="mt-1 font-mono text-sm text-gray-300">
                {String(finding.cvss.score ?? "Unavailable")} · CVSS {String(finding.cvss.version ?? "unknown")}
              </div>
            ) : (
              <p className="mt-1 text-[10px] text-gray-500">No matched official CVSS record.</p>
            )}
          </div>
        </div>
        {finding.references?.length ? (
          <div className="rounded-lg border border-white/[0.06] bg-white/[0.02] p-3">
            <div className="mb-2 text-[11px] text-gray-500">Official references</div>
            <div className="flex flex-wrap gap-2">
              {finding.references.map(reference => <a key={reference} href={reference} target="_blank" rel="noreferrer" className="break-all text-[11px] text-violet-300 underline decoration-violet-500/30">{reference}</a>)}
            </div>
          </div>
        ) : null}
        <div className="flex flex-wrap gap-2 text-[11px] text-gray-500">
          {finding.rule_id && <span className="rounded border border-white/[0.08] px-2 py-1 font-mono">Rule {finding.rule_id}{finding.rule_version ? ` · v${finding.rule_version}` : ""}</span>}
          {finding.cwe && <span className="rounded border border-white/[0.08] px-2 py-1 font-mono">{finding.cwe}</span>}
          {finding.owasp && <span className="rounded border border-white/[0.08] px-2 py-1 font-mono">OWASP {finding.owasp}</span>}
          {finding.asvs && <span className="rounded border border-white/[0.08] px-2 py-1 font-mono">ASVS {finding.asvs}</span>}
          {finding.detection_method && <span className="rounded border border-white/[0.08] px-2 py-1">{finding.detection_method.replace(/_/g, " ")}</span>}
        </div>
        {finding.false_positive_cases?.length ? (
          <p className="text-[11px] leading-relaxed text-gray-500">{finding.false_positive_cases.join(" ")}</p>
        ) : null}
      </div>
    </details>
  )
}

function CoverageSummary({
  analysis,
  coverage,
}: {
  analysis: SecurityAnalysis
  coverage?: AnalysisCoverage | null
}) {
  const limitations = [
    ...new Set([...(analysis.limitations ?? []), ...(coverage?.limitations ?? [])]),
  ]
  const incomplete = Boolean(
    (coverage && coverage.status !== "complete")
    || analysis.files_skipped > 0
    || (analysis.files_parse_failed ?? 0) > 0,
  )

  return (
    <section className="rounded-xl border border-white/[0.08] bg-[#12121f] p-4" aria-label="Security scan coverage">
      <div className="mb-3 text-xs font-mono uppercase tracking-widest text-gray-500">Scan coverage</div>
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <CoverageItem label="Security-scanned files" value={analysis.files_scanned} />
        <CoverageItem label="Eligible repository source files" value={coverage?.eligible_source_files ?? "Unavailable"} />
        <CoverageItem label="Repository files skipped" value={coverage?.files_skipped ?? analysis.files_skipped} />
        <CoverageItem label="Unsupported-language files skipped" value={analysis.files_skipped} />
        <CoverageItem label="Files not retrieved" value={coverage?.files_retrieval_failed ?? "Unavailable"} />
        <CoverageItem label="Python parse failures" value={analysis.files_parse_failed ?? 0} />
      </div>
      <p className={`mt-3 text-xs leading-relaxed ${incomplete ? "text-amber-300/80" : "text-gray-500"}`}>
        {incomplete
          ? "Coverage is partial. Findings apply only to source files the configured static rules could inspect; missing coverage is not evidence of security."
          : coverage
            ? `Repository analysis coverage status: ${coverage.status}. A clean result is not proof that the repository is secure.`
            : "Repository-level eligibility was not included in this response. A clean result is not proof that the repository is secure."}
      </p>
      {analysis.skipped_reasons && Object.keys(analysis.skipped_reasons).length > 0 && (
        <p className="mt-2 text-xs text-gray-500">
          Skipped by language: {Object.entries(analysis.skipped_reasons).sort(([a], [b]) => a.localeCompare(b)).map(([language, count]) => `${language}: ${count}`).join(", ")}.
        </p>
      )}
      {limitations.length ? (
        <details className="mt-3 text-xs text-gray-500">
          <summary className="cursor-pointer">Coverage limitations</summary>
          <ul className="mt-2 list-disc space-y-1 pl-5">
            {limitations.map((limitation, index) => <li key={`${index}-${limitation}`}>{limitation}</li>)}
          </ul>
        </details>
      ) : null}
    </section>
  )
}

function CoverageItem({ label, value }: { label: string; value: number | string }) {
  return (
    <div className="min-w-0 rounded-lg border border-white/[0.06] bg-[#0e0e1a] p-3">
      <div className="font-mono text-lg font-bold text-gray-200">{value}</div>
      <div className="mt-1 text-xs leading-relaxed text-gray-500">{label}</div>
    </div>
  )
}

export default function SecurityPanel({
  repository,
  analysis,
  coverage,
  analysisId,
}: {
  repository?: RepositoryAnalysis | null
  analysis?: SecurityAnalysis | null
  coverage?: AnalysisCoverage | null
  analysisId?: string | null
}) {
  const [query, setQuery] = useState("")
  const [severityFilter, setSeverityFilter] = useState("all")
  const [confidenceFilter, setConfidenceFilter] = useState("all")
  const [owaspFilter, setOwaspFilter] = useState("all")
  const [statusFilter, setStatusFilter] = useState("all")
  const [sortBy, setSortBy] = useState("severity")
  const [showAll, setShowAll] = useState(false)

  useEffect(() => {
    setQuery("")
    setSeverityFilter("all")
    setConfidenceFilter("all")
    setOwaspFilter("all")
    setStatusFilter("all")
    setSortBy("severity")
    setShowAll(false)
  }, [analysisId])

  if (!analysis || analysis.status === "unavailable" || analysis.status === "failed") {
    return <div className="rounded-xl border border-white/[0.06] bg-[#0e0e1a] p-6 text-center text-sm text-gray-500">Security analysis is unavailable or did not complete. No security conclusion can be drawn.</div>
  }

  const securityPresentation = getSecurityPresentation(analysis, coverage)
  const findings = securityPresentation.findings
  const counts: Record<Severity, number> = {
    critical: 0,
    high: 0,
    medium: 0,
    low: 0,
    informational: 0,
  }
  for (const finding of findings) counts[severityFor(finding.severity)] += 1
  const filteredFindings = findings
    .filter(finding => (
      (severityFilter === "all" || finding.severity === severityFilter)
      && (confidenceFilter === "all" || finding.confidence === confidenceFilter)
      && (owaspFilter === "all" || finding.owasp === owaspFilter)
      && (statusFilter === "all" || (finding.status_label || "potential") === statusFilter)
      && `${finding.title} ${finding.file} ${finding.rule_id ?? finding.rule} ${finding.category} ${finding.cwe ?? ""} ${finding.advisory ? JSON.stringify(finding.advisory) : ""}`
        .toLowerCase()
        .includes(query.trim().toLowerCase())
    ))
    .sort((left, right) => {
      if (sortBy === "risk") return (right.repo_risk_score ?? 0) - (left.repo_risk_score ?? 0)
      if (sortBy === "confidence") return (right.confidence_score ?? 0) - (left.confidence_score ?? 0)
      return (
        SEV_CONFIG[severityFor(left.severity)].order - SEV_CONFIG[severityFor(right.severity)].order
        || (CONFIDENCE_ORDER[left.confidence.toLowerCase()] ?? 9) - (CONFIDENCE_ORDER[right.confidence.toLowerCase()] ?? 9)
        || left.file.localeCompare(right.file)
        || (left.line ?? Number.MAX_SAFE_INTEGER) - (right.line ?? Number.MAX_SAFE_INTEGER)
        || left.title.localeCompare(right.title)
        || left.id.localeCompare(right.id)
      )
    })

  const visibleFindings = showAll ? filteredFindings : filteredFindings.slice(0, DISPLAY_LIMIT)
  const categories = Object.entries(findings.reduce<Record<string, number>>((acc, finding) => {
    acc[finding.category] = (acc[finding.category] ?? 0) + 1
    return acc
  }, {})).sort((left, right) => right[1] - left[1] || left[0].localeCompare(right[0])).slice(0, 8)
  const affectedFiles = new Set(findings.map(finding => finding.file)).size
  const severityGroups = SEVERITY_ORDER.map(severity => ({
    severity,
    findings: visibleFindings.filter(finding => severityFor(finding.severity) === severity),
  })).filter(group => group.findings.length > 0)
  const hasNoScannedFiles = analysis.files_scanned === 0
  const circumference = 2 * Math.PI * 38
  let donutOffset = 0

  return (
    <div className="space-y-4">
      <section className="rounded-2xl border border-violet-500/15 bg-gradient-to-r from-[#12121f] to-[#0e0e1a] p-5" aria-label="Security assessment header">
        <div className="flex flex-col gap-5 lg:flex-row lg:items-start lg:justify-between">
          <div>
            <div className="text-xs font-mono uppercase tracking-widest text-violet-400">Security Assessment</div>
            <h2 className="mt-2 text-2xl font-black text-white">{repository ? `${repository.owner}/${repository.name}` : "Repository Security"}</h2>
            <div className="mt-2 flex flex-wrap gap-x-4 gap-y-1 text-xs text-gray-500">
              <span>Branch: <span className="text-gray-300">{repository?.coverage?.branch || repository?.default_branch || "Unknown"}</span></span>
              <span>Commit: <span className="font-mono text-gray-300">{coverage?.commit_id || "Unknown"}</span></span>
              <span>Scanned: <span className="text-gray-300">{coverage?.analyzed_at ? new Date(coverage.analyzed_at).toLocaleString() : "Unavailable"}</span></span>
              <span>Duration: <span className="text-gray-300">{analysis.scan_duration_seconds != null ? `${analysis.scan_duration_seconds}s` : "Unavailable"}</span></span>
            </div>
          </div>
          <div className="flex items-center gap-4 rounded-xl border border-white/[0.08] bg-white/[0.02] px-5 py-4">
            <div>
              <div className="text-[10px] font-mono uppercase tracking-widest text-gray-500">RepoMind posture</div>
              <div className="mt-1 text-3xl font-black text-emerald-300">{securityPresentation.posture?.toFixed(1) ?? "Unavailable"} <span className="text-sm text-gray-500">/10</span></div>
            </div>
            <div className="h-10 w-px bg-white/[0.08]" />
            <div className="text-xs text-gray-400">
              <div>{analysis.status === "completed" ? "Assessment completed" : analysis.status}</div>
              <div className="mt-1 text-gray-500">{securityPresentation.uniqueCount} unique findings · {analysis.files_scanned} files scanned</div>
            </div>
          </div>
        </div>
      </section>
      <section className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3" aria-label="Security analysis summary">
        <div className="rounded-xl border border-white/[0.08] bg-[#12121f] p-4">
          <div className="text-xs font-mono uppercase tracking-widest text-gray-500">Security score</div>
          <div className="mt-2 text-2xl font-bold text-emerald-300">{securityPresentation.posture?.toFixed(1) ?? "Unavailable"} / 10</div>
          <p className="mt-1 text-xs leading-relaxed text-gray-500">RepoMind posture heuristic. This is not an official CVSS score.</p>
          <p className="mt-2 text-[11px] text-gray-600">
            {securityPresentation.uniqueCount} unique findings ·
            {" "}{securityPresentation.coverageFraction != null ? `${Math.round(securityPresentation.coverageFraction * 100)}% source coverage` : "Coverage unavailable"}
          </p>
        </div>
        {SEVERITY_ORDER.map(severity => {
          const config = SEV_CONFIG[severity]
          return (
            <div key={severity} className="rounded-xl border p-4" style={{ backgroundColor: config.bg, borderColor: `${config.color}25` }}>
              <div className="font-mono text-xl font-bold" style={{ color: config.color }}>{counts[severity]}</div>
              <div className="mt-0.5 text-xs text-gray-400">{config.label} findings</div>
            </div>
          )
        })}
      </section>

      <p className="text-xs leading-relaxed text-gray-500">
        {analysis.summary} {findings.length
          ? `${findings.length} potential finding${findings.length === 1 ? " is" : "s are"} present in this result.`
          : hasNoScannedFiles
            ? "No supported source files were scanned, so no security conclusion can be drawn."
            : "No findings were reported by the configured rules. This is not proof that the repository is secure."}
      </p>

      <CoverageSummary analysis={analysis} coverage={coverage} />

      <details className="rounded-xl border border-white/[0.08] bg-[#12121f] p-4">
        <summary className="cursor-pointer text-xs font-mono uppercase tracking-widest text-violet-300">How is this score calculated?</summary>
        <div className="mt-3 grid gap-3 md:grid-cols-2">
          <div>
            <p className="text-xs leading-relaxed text-gray-400">
              RepoMind security posture is a heuristic 0-10 score, not CVSS. Higher is stronger.
            </p>
            <p className="mt-2 rounded-lg border border-white/[0.06] bg-[#0a0a0f] p-3 font-mono text-[11px] leading-relaxed text-gray-400">
              {analysis.security_risk_formula || "Posture = 10 - severity-weighted finding burden; no official CVSS data is used."}
            </p>
          </div>
          <div className="rounded-lg border border-white/[0.06] bg-[#0a0a0f] p-3">
            <div className="mb-2 text-[11px] text-gray-500">Factor contributions</div>
            {Object.entries(analysis.security_risk_factors || {}).map(([factor, points]) => (
              <div key={factor} className="flex justify-between border-t border-white/[0.04] py-1.5 text-xs">
                <span className="capitalize text-gray-400">{factor}</span><span className="font-mono text-red-300">{points}</span>
              </div>
            ))}
            {Object.keys(analysis.security_risk_factors || {}).length === 0 && <div className="text-xs text-gray-600">No factor data is available.</div>}
          </div>
        </div>
      </details>

      <div className="grid gap-4 md:grid-cols-2">
        <div className="rounded-xl border border-white/[0.08] bg-[#12121f] p-4">
          <div className="mb-3 text-xs font-mono uppercase tracking-widest text-gray-500">Severity distribution</div>
          <div className="flex items-center gap-5">
            <svg width="96" height="96" viewBox="0 0 96 96" role="img" aria-label="Security severity distribution">
              <circle cx="48" cy="48" r="38" fill="none" stroke="#1e1e35" strokeWidth="12" />
              {SEVERITY_ORDER.map(severity => {
                const count = counts[severity]
                const length = findings.length ? (count / findings.length) * circumference : 0
                const offset = donutOffset
                donutOffset += length
                return count > 0 ? (
                  <circle
                    key={severity}
                    cx="48"
                    cy="48"
                    r="38"
                    fill="none"
                    stroke={SEV_CONFIG[severity].color}
                    strokeWidth="12"
                    strokeDasharray={`${length} ${circumference - length}`}
                    strokeDashoffset={-offset}
                    transform="rotate(-90 48 48)"
                  />
                ) : null
              })}
              <text x="48" y="44" textAnchor="middle" fill="#fff" fontSize="18" fontWeight="800">{findings.length}</text>
              <text x="48" y="58" textAnchor="middle" fill="#94a3b8" fontSize="8">FINDINGS</text>
            </svg>
            <div className="grid flex-1 gap-2 text-xs">
              {SEVERITY_ORDER.map(severity => (
                <div key={severity} className="flex items-center justify-between">
                  <span style={{ color: SEV_CONFIG[severity].color }}>{SEV_CONFIG[severity].label}</span>
                  <span className="font-mono text-gray-300">{counts[severity]}</span>
                </div>
              ))}
              <div className="mt-2 flex items-center justify-between border-t border-white/[0.06] pt-2 text-gray-500">
                <span>Affected files</span><span className="font-mono text-gray-300">{affectedFiles}</span>
              </div>
            </div>
          </div>
        </div>
        <div className="rounded-xl border border-white/[0.08] bg-[#12121f] p-4">
          <div className="mb-3 text-xs font-mono uppercase tracking-widest text-gray-500">Finding categories</div>
          <div className="space-y-2">
            {categories.map(([category, count]) => (
              <div key={category}>
                <div className="mb-1 flex justify-between text-xs"><span className="text-gray-400">{category}</span><span className="font-mono text-gray-500">{count}</span></div>
                <div className="h-1.5 overflow-hidden rounded-full bg-white/[0.06]"><div className="h-full rounded-full bg-violet-500" style={{ width: `${findings.length ? (count / findings.length) * 100 : 0}%` }} /></div>
              </div>
            ))}
            {categories.length === 0 && <div className="text-xs text-gray-600">No category data.</div>}
          </div>
        </div>
      </div>

      <div className="flex flex-wrap gap-2">
        <input value={query} onChange={event => setQuery(event.target.value)} placeholder="Search rule, file or category" className="min-w-[220px] flex-1 rounded-lg border border-white/[0.08] bg-[#0a0a0f] px-3 py-2 text-xs text-gray-300" />
        <select aria-label="Filter by severity" value={severityFilter} onChange={event => setSeverityFilter(event.target.value)} className="rounded-lg border border-white/[0.08] bg-[#0a0a0f] px-3 py-2 text-xs text-gray-300">
          <option value="all">All severities</option>
          {SEVERITY_ORDER.map(severity => <option key={severity} value={severity}>{SEV_CONFIG[severity].label}</option>)}
        </select>
        <select aria-label="Filter by confidence" value={confidenceFilter} onChange={event => setConfidenceFilter(event.target.value)} className="rounded-lg border border-white/[0.08] bg-[#0a0a0f] px-3 py-2 text-xs text-gray-300">
          <option value="all">All confidence</option>
          <option value="high">High confidence</option><option value="medium">Medium confidence</option><option value="low">Low confidence</option>
        </select>
        <select aria-label="Filter by OWASP category" value={owaspFilter} onChange={event => setOwaspFilter(event.target.value)} className="rounded-lg border border-white/[0.08] bg-[#0a0a0f] px-3 py-2 text-xs text-gray-300">
          <option value="all">All OWASP categories</option>
          {[...new Set(findings.map(finding => finding.owasp).filter((value): value is string => Boolean(value)))].sort().map(value => <option key={value} value={value}>{value}</option>)}
        </select>
        <select aria-label="Filter by finding status" value={statusFilter} onChange={event => setStatusFilter(event.target.value)} className="rounded-lg border border-white/[0.08] bg-[#0a0a0f] px-3 py-2 text-xs text-gray-300">
          <option value="all">All statuses</option>
          <option value="confirmed">Confirmed</option>
          <option value="potential">Potential</option>
          <option value="informational">Informational</option>
        </select>
        <select aria-label="Sort findings" value={sortBy} onChange={event => setSortBy(event.target.value)} className="rounded-lg border border-white/[0.08] bg-[#0a0a0f] px-3 py-2 text-xs text-gray-300">
          <option value="severity">Sort: severity</option>
          <option value="risk">Sort: RepoMind risk</option>
          <option value="confidence">Sort: confidence</option>
        </select>
      </div>

      {filteredFindings.length === 0
        ? <div className="rounded-xl border border-white/[0.06] bg-[#0e0e1a] p-6 text-center text-sm text-gray-500">
          {findings.length
            ? "No findings match the active filters."
            : hasNoScannedFiles
              ? "No supported source files were scanned. No security conclusion can be drawn."
              : "No findings were reported by the configured static rules. This is not proof that the repository is secure."}
        </div>
        : (
          <div className="space-y-4">
            {severityGroups.map(group => (
              <section key={group.severity} aria-label={`${SEV_CONFIG[group.severity].label} findings`} className="space-y-2">
                <h3 className="text-xs font-mono uppercase tracking-widest" style={{ color: SEV_CONFIG[group.severity].color }}>
                  {SEV_CONFIG[group.severity].label} ({group.findings.length}{showAll || filteredFindings.length <= DISPLAY_LIMIT ? "" : ` of ${filteredFindings.filter(item => severityFor(item.severity) === group.severity).length}`})
                </h3>
                {group.findings.map(finding => <FindingCard key={finding.id} finding={finding} />)}
              </section>
            ))}
            {filteredFindings.length > DISPLAY_LIMIT && (
              <button
                type="button"
                onClick={() => setShowAll(value => !value)}
                className="w-full rounded-xl border border-violet-400/20 bg-violet-400/[0.05] px-4 py-3 text-xs text-violet-300"
              >
                {showAll ? "Show fewer findings" : `Show more findings (${filteredFindings.length - DISPLAY_LIMIT} remaining)`}
              </button>
            )}
          </div>
        )}
    </div>
  )
}
