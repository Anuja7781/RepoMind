import { useEffect, useState } from "react"
import { AlertTriangle, CheckCircle2, Clock3, Loader2, Search } from "lucide-react"
import { getHistory, getHistoryDetail, type AnalysisDetail, type HistoryItem, type HistoryPage } from "@/services/dashboardApi"
import AnalysisDetailDrawer from "./AnalysisDetailDrawer"

const statuses = ["", "completed", "failed", "running", "scheduled"]

export default function AnalysisHistory({ onOpen }: { onOpen?: (runId: string) => void }) {
  const [page, setPage] = useState<HistoryPage | null>(null)
  const [pageNumber, setPageNumber] = useState(1)
  const [search, setSearch] = useState("")
  const [repository, setRepository] = useState("")
  const [status, setStatus] = useState("")
  const [dateFrom, setDateFrom] = useState("")
  const [dateTo, setDateTo] = useState("")
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState("")
  const [selected, setSelected] = useState<AnalysisDetail | null>(null)

  const load = async () => {
    setLoading(true)
    setError("")
    try {
      setPage(await getHistory({
        page: pageNumber,
        pageSize: 20,
        search,
        repository,
        status,
        dateFrom,
        dateTo,
      }))
    } catch (loadError) {
      setError(loadError instanceof Error ? loadError.message : "Analysis history could not be loaded.")
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => { void load() }, [pageNumber])

  useEffect(() => {
    const timer = window.setInterval(() => {
      if (document.visibilityState === "visible") void load()
    }, 15000)
    return () => window.clearInterval(timer)
  }, [pageNumber, search, repository, status, dateFrom, dateTo])

  const open = async (run: HistoryItem) => {
    onOpen?.(run.id)
    try {
      setSelected(await getHistoryDetail(run.id))
    } catch (detailError) {
      setError(detailError instanceof Error ? detailError.message : "The saved analysis could not be opened.")
    }
  }

  const statusIcon = (item: HistoryItem) => {
    if (item.status === "completed") return <CheckCircle2 size={14} className="text-emerald-400" />
    if (item.status === "failed") return <AlertTriangle size={14} className="text-red-400" />
    return <Loader2 size={14} className="animate-spin text-violet-400" />
  }

  return (
    <div className="max-w-7xl mx-auto px-6 py-10">
      <div className="mb-6">
        <div className="section-label mb-3">Audit trail</div>
        <h1 className="text-3xl font-black text-white">Analysis History</h1>
        <p className="mt-2 text-sm text-gray-500">Review preserved analysis snapshots and scheduled re-analysis runs.</p>
      </div>

      <div className="mb-5 grid gap-3 md:grid-cols-2 lg:grid-cols-5">
        <label className="relative">
          <Search size={14} className="absolute left-3 top-1/2 -translate-y-1/2 text-gray-600" />
          <input value={search} onChange={event => setSearch(event.target.value)} onKeyDown={event => event.key === "Enter" && void load()}
            placeholder="Search repository or SHA" className="w-full rounded-lg border border-white/[0.08] bg-[#12121f] py-2 pl-9 pr-3 text-xs text-gray-300" />
        </label>
        <input value={repository} onChange={event => setRepository(event.target.value)} placeholder="Repository"
          className="rounded-lg border border-white/[0.08] bg-[#12121f] px-3 py-2 text-xs text-gray-300" />
        <select value={status} onChange={event => { setStatus(event.target.value); setPageNumber(1) }}
          className="rounded-lg border border-white/[0.08] bg-[#12121f] px-3 py-2 text-xs text-gray-300">
          {statuses.map(item => <option key={item} value={item}>{item ? item[0].toUpperCase() + item.slice(1) : "All statuses"}</option>)}
        </select>
        <input type="date" value={dateFrom} onChange={event => setDateFrom(event.target.value)}
          className="rounded-lg border border-white/[0.08] bg-[#12121f] px-3 py-2 text-xs text-gray-300" />
        <input type="date" value={dateTo} onChange={event => setDateTo(event.target.value)}
          className="rounded-lg border border-white/[0.08] bg-[#12121f] px-3 py-2 text-xs text-gray-300" />
      </div>
      <button onClick={() => { setPageNumber(1); void load() }}
        className="mb-5 rounded-lg border border-violet-500/25 px-4 py-2 text-xs text-violet-300">Apply filters</button>

      {loading && !page && <div className="rounded-xl border border-white/[0.08] bg-[#12121f] p-10 text-center text-sm text-gray-500">Loading analysis history...</div>}
      {error && <div role="alert" className="mb-4 rounded-lg border border-red-500/20 bg-red-500/[0.06] px-4 py-3 text-xs text-red-300">{error}</div>}
      {page && page.items.length === 0 && <div className="rounded-xl border border-white/[0.08] bg-[#12121f] p-10 text-center text-sm text-gray-500">No analysis runs match these filters.</div>}
      {page && page.items.length > 0 && (
        <div className="overflow-hidden rounded-xl border border-white/[0.08] bg-[#12121f]">
          <div className="grid grid-cols-[1.4fr_.7fr_.7fr_.8fr_.5fr_.5fr] gap-3 border-b border-white/[0.06] px-4 py-3 text-[10px] font-mono uppercase tracking-wider text-gray-600">
            <span>Repository</span><span>Commit</span><span>Branch</span><span>Date</span><span>Status</span><span>Summary</span>
          </div>
          {page.items.map(run => (
            <button key={run.id} onClick={() => open(run)}
              className="grid w-full grid-cols-[1.4fr_.7fr_.7fr_.8fr_.5fr_.5fr] gap-3 border-b border-white/[0.04] px-4 py-4 text-left text-xs last:border-0 hover:bg-white/[0.02]">
              <span>
                <span className="block text-gray-200">{run.repository || "Unknown repository"}</span>
                <span className="mt-1 block text-[10px] text-gray-600">{run.analysis_type === "scheduled" ? "Scheduled" : "Manual"} · {run.duration_seconds ? `${run.duration_seconds.toFixed(1)}s` : "Duration unavailable"}</span>
              </span>
              <span className="font-mono text-gray-400">{run.commit_sha?.slice(0, 9) || "Not available"}</span>
              <span className="text-gray-400">{run.branch || "Unknown"}</span>
              <span className="text-gray-400">{new Date(run.started_at).toLocaleString()}</span>
              <span className="flex items-center gap-1.5 capitalize text-gray-300">{statusIcon(run)}{run.status}</span>
              <span className="text-gray-400">{run.summary.security_findings ?? 0} security</span>
            </button>
          ))}
        </div>
      )}

      {page && page.pages > 1 && (
        <div className="mt-5 flex items-center justify-between text-xs text-gray-500">
          <button disabled={pageNumber <= 1} onClick={() => setPageNumber(value => value - 1)} className="disabled:opacity-40">Previous</button>
          <span>Page {page.page} of {page.pages}</span>
          <button disabled={pageNumber >= page.pages} onClick={() => setPageNumber(value => value + 1)} className="disabled:opacity-40">Next</button>
        </div>
      )}

      {selected && (
        <AnalysisDetailDrawer
          detail={selected}
          onClose={() => setSelected(null)}
          onBackToHistory={() => setSelected(null)}
        />
      )}
    </div>
  )
}
