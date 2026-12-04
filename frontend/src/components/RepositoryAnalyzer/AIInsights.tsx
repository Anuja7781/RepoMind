import { useEffect, useRef, useState } from "react"
import { Download, Loader2 } from "lucide-react"
import type { RepositoryAnalysis } from "@/services/analysisApi"
import { runAIReasoning, type AIAnalysisOutput } from "@/services/aiApi"
import { downloadAnalysisReport } from "@/services/reportApi"
import { getAnalysisContextKey } from "@/hooks/useActiveRepositoryAnalysis"
import { getActiveStoredAnalysis } from "@/services/analysisSession"

function ListSection({ title, items }: { title: string; items: string[] }) {
  if (!items.length) return null
  return <div><div className="section-label mb-2">{title}</div><ul className="space-y-1 text-sm text-gray-300">{items.map(item => <li key={item} className="border-l border-cyan-400/30 pl-3">{item}</li>)}</ul></div>
}

export default function AIInsights({ repository }: { repository: RepositoryAnalysis }) {
  const [result, setResult] = useState<AIAnalysisOutput | null>(null)
  const [resultContextKey, setResultContextKey] = useState<string | null>(null)
  const [running, setRunning] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [reportError, setReportError] = useState<string | null>(null)
  const [reportState, setReportState] = useState<"idle" | "loading" | "downloaded">("idle")
  const contextKey = getAnalysisContextKey(repository)
  const requestSequence = useRef(0)
  const runLock = useRef(false)
  const reportLock = useRef(false)
  const visibleResult = resultContextKey === contextKey ? result : null

  useEffect(() => {
    requestSequence.current += 1
    setResult(null)
    setResultContextKey(null)
    setRunning(false)
    setError(null)
    setReportError(null)
    setReportState("idle")
  }, [contextKey])

  const run = async () => {
    if (runLock.current || !contextKey) return
    runLock.current = true
    const requestId = ++requestSequence.current
    const submittedContextKey = contextKey
    setRunning(true)
    setError(null)
    setResult(null)
    setResultContextKey(null)
    setReportError(null)
    setReportState("idle")
    try {
      const output = await runAIReasoning(repository)
      if (
        requestId === requestSequence.current
        && submittedContextKey === getAnalysisContextKey(getActiveStoredAnalysis())
      ) {
        setResult(output)
        setResultContextKey(submittedContextKey)
      }
    } catch (reasoningError) {
      if (
        requestId === requestSequence.current
        && submittedContextKey === getAnalysisContextKey(getActiveStoredAnalysis())
      ) {
        setError(reasoningError instanceof Error ? reasoningError.message : "AI reasoning failed.")
      }
    } finally {
      runLock.current = false
      if (requestId === requestSequence.current) setRunning(false)
    }
  }

  const unavailable = visibleResult?.status === "unavailable" || visibleResult?.status === "error"
  const providerLabel = visibleResult?.provider === "groq" ? "Groq · GPT-OSS 20B" : visibleResult?.provider
  const executiveSummary = visibleResult?.repository_summary || repository.description || "Not available from current repository analysis."
  const generateReport = async () => {
    if (reportLock.current || !contextKey) return
    reportLock.current = true
    setReportState("loading")
    setReportError(null)
    try {
      if (contextKey !== getAnalysisContextKey(getActiveStoredAnalysis())) {
        throw new Error("The active repository analysis changed. Select it again and retry.")
      }
      const readResult = (key: string, label: string): unknown | null => {
        const raw = sessionStorage.getItem(key)
        if (!raw) return null
        try {
          return JSON.parse(raw) as unknown
        } catch (parseError) {
          if (parseError instanceof SyntaxError) {
            throw new Error(`The stored ${label} result is invalid. Rerun it before generating the report.`)
          }
          throw parseError
        }
      }
      const analysisId = repository.analysis_id
      const drift = analysisId
        ? readResult(`repomind.drift.${analysisId}`, "Architecture Drift")
        : null
      const impact = analysisId
        ? readResult(`repomind.impact.${analysisId}`, "Change Impact")
        : null
      await downloadAnalysisReport(
        repository,
        resultContextKey === contextKey ? result : null,
        drift,
        impact,
      )
      setReportState("downloaded")
    } catch (reportError) {
      setReportState("idle")
      setReportError(reportError instanceof Error ? reportError.message : "Report generation failed.")
    } finally {
      reportLock.current = false
    }
  }
  return <div className="space-y-5">
    <div className="flex flex-wrap items-center justify-between gap-3">
      <div><div className="section-label">AI Reasoning Layer</div><p className="mt-2 text-xs text-gray-500">Evidence-bound interpretation of the current deterministic repository analysis.</p></div>
      <button onClick={run} disabled={running} className="btn-primary rounded-lg px-4 py-2 text-xs text-white disabled:opacity-50">{running ? "Analyzing repository..." : "Run AI Analysis"}</button>
    </div>
    {running && <div className="rounded-xl border border-cyan-400/20 bg-cyan-400/[0.04] p-4 text-sm text-cyan-200">Analyzing repository with Groq...</div>}
    {error && <div className="rounded-xl border border-red-400/20 bg-red-400/[0.04] p-4 text-sm text-red-200">{error}</div>}
    {reportError && <div role="alert" className="rounded-xl border border-red-400/20 bg-red-400/[0.04] p-4 text-sm text-red-200">{reportError}</div>}
    {!visibleResult && !running && !error && <div className="rounded-xl border border-white/[0.08] bg-white/[0.02] p-5 text-sm text-gray-500">Run AI Analysis to interpret {repository.owner}/{repository.name}. The deterministic analysis remains available in every other tab.</div>}
    {visibleResult && <>
      <div className="flex flex-wrap gap-2 text-xs font-mono"><span className="rounded border border-cyan-400/20 px-2 py-1 text-cyan-300">{providerLabel}</span><span className="rounded border border-white/10 px-2 py-1 text-gray-400">{visibleResult.model}</span><span className="rounded border border-white/10 px-2 py-1 text-gray-400">{visibleResult.status.toUpperCase()}</span></div>
      {visibleResult.fallback_message && <div className="text-xs text-yellow-300">{visibleResult.fallback_message}</div>}
      {unavailable ? <div className="rounded-xl border border-yellow-400/20 bg-yellow-400/[0.04] p-4 text-sm text-yellow-100">AI reasoning is unavailable. {visibleResult.error_message ?? ""}</div> : <>
        <div className="rounded-xl border border-violet-400/20 bg-violet-400/[0.04] p-5"><div className="section-label mb-2">Executive Summary</div><p className="text-sm leading-relaxed text-gray-200">{executiveSummary}</p></div>
        <div><div className="section-label mb-2">Repository Summary</div><p className="text-sm leading-relaxed text-gray-300">{visibleResult.repository_summary}</p></div>
        <div className="grid gap-5 md:grid-cols-2"><div className="space-y-4"><div><div className="section-label mb-2">Repository Purpose</div><p className="text-sm text-gray-300">{visibleResult.purpose}</p></div><div><div className="section-label mb-2">Architecture</div><p className="text-sm text-gray-300">{visibleResult.architecture_summary}</p><p className="mt-1 text-xs text-gray-500">Pattern: {visibleResult.architecture_pattern}</p></div><div><div className="section-label mb-2">Security Interpretation</div><p className="text-sm text-gray-300">{visibleResult.security_summary}</p></div></div><div className="space-y-4"><div><div className="section-label mb-2">Bug Risk Interpretation</div><p className="text-sm text-gray-300">{visibleResult.bug_risk_summary}</p></div><div><div className="section-label mb-2">Code Quality</div><p className="text-sm text-gray-300">{visibleResult.code_quality_summary}</p></div><div><div className="section-label mb-2">Documentation</div><p className="text-sm text-gray-300">{visibleResult.documentation_summary}</p></div></div></div>
        <div className="grid gap-5 md:grid-cols-2"><ListSection title="Functionalities" items={visibleResult.functionalities} /><ListSection title="Technology Stack" items={visibleResult.technology_stack} /><ListSection title="Entry Points" items={visibleResult.entry_points} /><ListSection title="Security Priorities" items={visibleResult.security_priorities} /><ListSection title="High-Risk Areas" items={visibleResult.high_risk_areas} /><ListSection title="Key Findings" items={visibleResult.key_findings} /><ListSection title="Recommendations" items={visibleResult.recommendations} /><ListSection title="Installation" items={visibleResult.installation} /><ListSection title="Usage" items={visibleResult.usage} /><ListSection title="Important Files" items={visibleResult.important_files} /><ListSection title="Limitations" items={visibleResult.limitations} /></div>
      </>}
    </>}
    <div className="flex justify-end border-t border-white/[0.08] pt-5">
      <button onClick={generateReport} disabled={reportState === "loading"} className="btn-primary rounded-lg px-4 py-2 text-xs text-white flex items-center gap-2 disabled:opacity-60">
        <span>{reportState === "loading" ? <Loader2 size={14} className="animate-spin" /> : <Download size={14} />}</span>
        {reportState === "loading" ? "Generating PDF..." : reportState === "downloaded" ? "PDF Downloaded" : "Download Analysis Report (PDF)"}
      </button>
    </div>
  </div>
}
