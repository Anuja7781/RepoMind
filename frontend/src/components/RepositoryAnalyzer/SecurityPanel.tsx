import { useEffect, useState } from "react"
import { ChevronDown, ChevronRight, ShieldAlert } from "lucide-react"
import type { AnalysisCoverage, SecurityAnalysis, SecurityFinding } from "@/services/analysisApi"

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

  return (
    <details
      className="rounded-xl border overflow-hidden transition-colors"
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
        <div className="flex flex-wrap gap-2 text-[11px] text-gray-500">
          {finding.rule_id && <span className="rounded border border-white/[0.08] px-2 py-1 font-mono">Rule {finding.rule_id}</span>}
          {finding.cwe && <span className="rounded border border-white/[0.08] px-2 py-1 font-mono">{finding.cwe}</span>}
          {finding.owasp && <span className="rounded border border-white/[0.08] px-2 py-1 font-mono">OWASP {finding.owasp}</span>}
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
  analysis,
  coverage,
  analysisId,
}: {
  analysis?: SecurityAnalysis | null
  coverage?: AnalysisCoverage | null
  analysisId?: string | null
}) {
  const [query, setQuery] = useState("")
  const [severityFilter, setSeverityFilter] = useState("all")
  const [confidenceFilter, setConfidenceFilter] = useState("all")
  const [showAll, setShowAll] = useState(false)

  useEffect(() => {
    setQuery("")
    setSeverityFilter("all")
    setConfidenceFilter("all")
    setShowAll(false)
  }, [analysisId])

  if (!analysis || analysis.status === "unavailable" || analysis.status === "failed") {
    return <div className="rounded-xl border border-white/[0.06] bg-[#0e0e1a] p-6 text-center text-sm text-gray-500">Security analysis is unavailable or did not complete. No security conclusion can be drawn.</div>
  }

  const findings = analysis.findings ?? []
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
      && `${finding.title} ${finding.file} ${finding.rule_id ?? finding.rule} ${finding.category}`
        .toLowerCase()
        .includes(query.trim().toLowerCase())
    ))
    .sort((left, right) => (
      SEV_CONFIG[severityFor(left.severity)].order - SEV_CONFIG[severityFor(right.severity)].order
      || (CONFIDENCE_ORDER[left.confidence.toLowerCase()] ?? 9) - (CONFIDENCE_ORDER[right.confidence.toLowerCase()] ?? 9)
      || left.file.localeCompare(right.file)
      || (left.line ?? Number.MAX_SAFE_INTEGER) - (right.line ?? Number.MAX_SAFE_INTEGER)
      || left.title.localeCompare(right.title)
      || left.id.localeCompare(right.id)
    ))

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
      <section className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3" aria-label="Security analysis summary">
        <div className="rounded-xl border border-white/[0.08] bg-[#12121f] p-4">
          <div className="text-xs font-mono uppercase tracking-widest text-gray-500">Security score</div>
          <div className="mt-2 text-lg font-semibold text-gray-300">Not provided</div>
          <p className="mt-1 text-xs leading-relaxed text-gray-500">This analyzer has no validated security-score formula. Findings and scan coverage are reported separately.</p>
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
