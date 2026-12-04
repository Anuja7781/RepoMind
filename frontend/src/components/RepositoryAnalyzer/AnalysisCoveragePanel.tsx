import type { RepositoryAnalysis } from "@/services/analysisApi"

type CoverageAnalysis = Pick<
  RepositoryAnalysis,
  "analysis_id" | "owner" | "name" | "default_branch" | "analysis_warnings" | "source_skip_reasons" | "coverage"
>

function CoverageMetric({ label, value }: { label: string; value: number }) {
  return (
    <div className="flex items-center justify-between gap-4 rounded-lg border border-white/[0.06] bg-[#0e0e1a] px-3 py-2 text-xs">
      <span className="text-gray-500">{label}</span>
      <strong className="font-mono text-gray-200">{value.toLocaleString()}</strong>
    </div>
  )
}

export default function AnalysisCoveragePanel({ analysis }: { analysis: CoverageAnalysis }) {
  const coverage = analysis.coverage
  if (!coverage) return null

  const skipReasons = Object.entries(analysis.source_skip_reasons ?? {})
  const hasCoveragePercent = coverage.eligible_source_files > 0
    && coverage.ast_coverage_percent !== null

  return (
    <section className="mb-6 rounded-xl border border-white/[0.08] bg-[#12121f] px-4 py-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 className="text-sm font-semibold text-white">Analysis coverage</h2>
        <span className="rounded-full border border-white/[0.08] px-2.5 py-1 text-[11px] font-mono capitalize text-gray-400">
          {coverage.status.replace(/_/g, " ")}
        </span>
      </div>
      <div className="mt-3 flex flex-wrap items-center gap-x-6 gap-y-2 text-sm">
        <div className="text-gray-400">
          <strong className="font-mono text-white">{coverage.files_discovered.toLocaleString()}</strong> repository files discovered
        </div>
        <div className="text-gray-400">
          <strong className="font-mono text-white">{coverage.files_analyzed.toLocaleString()}</strong> source files analyzed
        </div>
        {hasCoveragePercent && (
          <div data-testid="coverage-percentage" className="text-gray-400">
            AST coverage <strong className="font-mono text-violet-300">{coverage.ast_coverage_percent}%</strong>
          </div>
        )}
      </div>
      {analysis.analysis_warnings.length > 0 && (
        <p className="mt-3 text-xs text-amber-300">
          {analysis.analysis_warnings.length} analysis limitation(s) recorded. Details are available below.
        </p>
      )}
      <details className="mt-3 border-t border-white/[0.06] pt-3">
        <summary className="cursor-pointer text-xs font-medium text-violet-300">View coverage details</summary>
        <div className="mt-3 space-y-4">
          <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
            <CoverageMetric label="Discovered" value={coverage.files_discovered} />
            <CoverageMetric label="Eligible source files" value={coverage.eligible_source_files} />
            <CoverageMetric label="Retrieved" value={coverage.files_retrieved} />
            <CoverageMetric label="Analyzed" value={coverage.files_analyzed} />
            <CoverageMetric label="AST parsed" value={coverage.files_ast_parsed ?? 0} />
            <CoverageMetric label="AST parse failures" value={coverage.files_ast_parse_failed ?? coverage.files_parse_failed ?? 0} />
            <CoverageMetric label="Security scanned" value={coverage.files_security_scanned ?? 0} />
            <CoverageMetric label="Bug-risk analyzed" value={coverage.files_bug_risk_analyzed ?? 0} />
            <CoverageMetric label="Dependency graph files" value={coverage.files_dependency_graph_included ?? 0} />
            <CoverageMetric label="Skipped items" value={coverage.files_skipped} />
            <CoverageMetric label="Retrieval failures" value={coverage.files_retrieval_failed ?? 0} />
            <CoverageMetric label="Excluded from source analysis" value={coverage.files_excluded ?? 0} />
          </div>
          <div className="space-y-2 text-xs leading-relaxed text-gray-500">
            <p>Eligible source files exclude non-source content and files that cannot be retrieved or analyzed with the supported tools.</p>
            <p>Graph-included files may be fewer than analyzed files because some files contain no supported dependency relationships.</p>
            {skipReasons.length > 0 && (
              <div>
                <div className="mb-1 font-medium text-gray-400">Recorded skip reasons</div>
                <ul className="space-y-1">
                  {skipReasons.map(([reason, count]) => (
                    <li key={reason} className="flex justify-between gap-4">
                      <span>{reason.replace(/_/g, " ")}</span>
                      <span className="font-mono">{count}</span>
                    </li>
                  ))}
                </ul>
              </div>
            )}
            {analysis.analysis_warnings.length > 0 && (
              <div>
                <div className="mb-1 font-medium text-amber-300">Analysis limitations</div>
                <ul className="list-disc space-y-1 pl-5">
                  {analysis.analysis_warnings.map(warning => <li key={warning}>{warning}</li>)}
                </ul>
              </div>
            )}
            {coverage.limitations.length > 0 && (
              <ul className="list-disc space-y-1 pl-5">
                {coverage.limitations.map(limit => <li key={limit}>{limit}</li>)}
              </ul>
            )}
          </div>
          <div className="break-all border-t border-white/[0.06] pt-3 text-[11px] font-mono leading-relaxed text-gray-600">
            Repository: {analysis.owner}/{analysis.name} · Analysis ID: {analysis.analysis_id ?? "unavailable"} · Branch: {coverage.branch ?? analysis.default_branch} · Commit: {coverage.commit_id ?? "unavailable"} · Analyzed: {coverage.analyzed_at ?? "unavailable"}
          </div>
        </div>
      </details>
    </section>
  )
}
