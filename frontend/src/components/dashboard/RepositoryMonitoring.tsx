import { useEffect, useState } from "react"
import { AlertTriangle, CalendarClock, Pause, Play, Trash2, Pencil, X, RefreshCw } from "lucide-react"
import type { PersistedRepository } from "@/services/userApi"
import {
  disableMonitoring,
  getMonitoring,
  updateMonitoring,
  type MonitoringItem,
} from "@/services/dashboardApi"

const INTERVALS = [
  { value: 900, label: "Every 15 minutes" },
  { value: 1800, label: "Every 30 minutes" },
  { value: 3600, label: "Every 1 hour" },
  { value: 21600, label: "Every 6 hours" },
  { value: 43200, label: "Every 12 hours" },
  { value: 86400, label: "Daily" },
]

interface Props {
  repositories: PersistedRepository[]
  onAnalyzeRepository: () => void
}

export default function RepositoryMonitoring({ repositories, onAnalyzeRepository }: Props) {
  const [items, setItems] = useState<MonitoringItem[]>([])
  const [loading, setLoading] = useState(true)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState("")
  const [modalOpen, setModalOpen] = useState(false)
  const [editing, setEditing] = useState<MonitoringItem | null>(null)
  const [selectedRepositoryId, setSelectedRepositoryId] = useState("")
  const [intervalSeconds, setIntervalSeconds] = useState(3600)
  const [enabled, setEnabled] = useState(true)

  const load = async (showLoading = false) => {
    if (showLoading) setLoading(true)
    try {
      setItems(await getMonitoring())
      setError("")
    } catch (loadError) {
      setError(loadError instanceof Error ? loadError.message : "Monitoring could not be loaded.")
    } finally {
      if (showLoading) setLoading(false)
    }
  }

  useEffect(() => {
    void load(true)
  }, [])

  useEffect(() => {
    const timer = window.setInterval(() => {
      if (document.visibilityState === "visible") void load(false)
    }, 15000)
    return () => window.clearInterval(timer)
  }, [])

  useEffect(() => {
    if (!selectedRepositoryId && repositories.length > 0) {
      setSelectedRepositoryId(repositories[0].id)
    }
  }, [repositories, selectedRepositoryId])

  const openCreate = () => {
    setEditing(null)
    setSelectedRepositoryId(repositories[0]?.id || "")
    setIntervalSeconds(3600)
    setEnabled(true)
    setModalOpen(true)
  }

  const openEdit = (item: MonitoringItem) => {
    setEditing(item)
    setSelectedRepositoryId(item.repository_id)
    setIntervalSeconds(item.interval_seconds)
    setEnabled(item.enabled)
    setModalOpen(true)
  }

  const save = async () => {
    if (!selectedRepositoryId) return
    setSaving(true)
    setError("")
    try {
      await updateMonitoring(selectedRepositoryId, intervalSeconds, enabled)
      await load(false)
      setModalOpen(false)
    } catch (saveError) {
      setError(saveError instanceof Error ? saveError.message : "Monitoring schedule could not be saved.")
    } finally {
      setSaving(false)
    }
  }

  const setActive = async (item: MonitoringItem, nextEnabled: boolean) => {
    setSaving(true)
    setError("")
    try {
      await updateMonitoring(item.repository_id, item.interval_seconds, nextEnabled)
      await load(false)
    } catch (actionError) {
      setError(actionError instanceof Error ? actionError.message : "Monitoring status could not be changed.")
    } finally {
      setSaving(false)
    }
  }

  const disable = async (item: MonitoringItem) => {
    setSaving(true)
    setError("")
    try {
      await disableMonitoring(item.repository_id)
      await load(false)
    } catch (actionError) {
      setError(actionError instanceof Error ? actionError.message : "Monitoring could not be disabled.")
    } finally {
      setSaving(false)
    }
  }

  return (
    <div className="max-w-7xl mx-auto px-6 py-10">
      <div className="mb-7 flex flex-col gap-4 sm:flex-row sm:items-end sm:justify-between">
        <div>
          <div className="section-label mb-3">Automation</div>
          <h1 className="text-3xl font-black text-white">Repository Monitoring</h1>
          <p className="mt-2 text-sm text-gray-500">Automatic re-analysis runs in the backend, even when this browser is closed.</p>
        </div>
        {repositories.length > 0 && (
          <button onClick={openCreate} className="btn-primary flex items-center justify-center gap-2 rounded-lg px-5 py-3 text-sm font-semibold text-white">
            <CalendarClock size={16} />Schedule Re-analysis
          </button>
        )}
      </div>

      {error && <div role="alert" className="mb-4 rounded-lg border border-red-500/20 bg-red-500/[0.06] px-4 py-3 text-xs text-red-300">{error}</div>}

      {loading ? (
        <div className="rounded-xl border border-white/[0.08] bg-[#12121f] p-10 text-center text-sm text-gray-500">
          <RefreshCw size={16} className="mx-auto mb-3 animate-spin" />Loading monitoring settings...
        </div>
      ) : repositories.length === 0 ? (
        <div className="rounded-2xl border border-violet-500/15 bg-[#12121f] p-10 text-center">
          <CalendarClock size={28} className="mx-auto mb-4 text-violet-400" />
          <h2 className="text-lg font-semibold text-white">No successfully analyzed repositories</h2>
          <p className="mx-auto mt-2 max-w-md text-sm leading-relaxed text-gray-500">
            Run a repository analysis successfully before adding it to automatic monitoring.
          </p>
          <button onClick={onAnalyzeRepository} className="btn-primary mt-5 rounded-lg px-5 py-3 text-sm font-semibold text-white">
            Open Repository Analyzer
          </button>
        </div>
      ) : items.length === 0 ? (
        <div className="rounded-2xl border border-violet-500/15 bg-[#12121f] p-10 text-center">
          <CalendarClock size={28} className="mx-auto mb-4 text-violet-400" />
          <h2 className="text-lg font-semibold text-white">No monitoring schedules yet</h2>
          <p className="mx-auto mt-2 max-w-md text-sm leading-relaxed text-gray-500">
            Choose an analyzed repository and the frequency for automatic re-analysis.
          </p>
          <button onClick={openCreate} className="btn-primary mt-5 rounded-lg px-5 py-3 text-sm font-semibold text-white">
            Schedule Re-analysis
          </button>
        </div>
      ) : (
        <div className="space-y-3">
          {items.map(item => (
            <div key={item.id} className="rounded-xl border border-white/[0.08] bg-[#12121f] p-5">
              <div className="flex flex-col gap-4 lg:flex-row lg:items-start lg:justify-between">
                <div>
                  <div className="font-semibold text-sm text-white">{item.repository}</div>
                  <div className="mt-1 text-[11px] text-gray-600">Branch: {item.branch || "Default"}</div>
                  <div className="mt-3 flex flex-wrap gap-2">
                    <span className={`rounded-full px-2.5 py-1 text-[10px] font-mono ${item.enabled ? "border border-emerald-500/20 bg-emerald-500/[0.07] text-emerald-300" : "border border-yellow-500/20 bg-yellow-500/[0.07] text-yellow-300"}`}>
                      {item.enabled ? "Active" : "Paused"}
                    </span>
                    <span className="rounded-full border border-violet-500/15 bg-violet-500/[0.05] px-2.5 py-1 text-[10px] text-violet-300">
                      {INTERVALS.find(interval => interval.value === item.interval_seconds)?.label || "Custom schedule"}
                    </span>
                  </div>
                </div>
                <div className="flex flex-wrap gap-2">
                  {item.enabled ? (
                    <button disabled={saving} onClick={() => setActive(item, false)} className="flex items-center gap-1.5 rounded-lg border border-yellow-500/20 px-3 py-2 text-xs text-yellow-300 disabled:opacity-50">
                      <Pause size={13} />Pause
                    </button>
                  ) : (
                    <button disabled={saving} onClick={() => setActive(item, true)} className="flex items-center gap-1.5 rounded-lg border border-emerald-500/20 px-3 py-2 text-xs text-emerald-300 disabled:opacity-50">
                      <Play size={13} />Resume
                    </button>
                  )}
                  <button disabled={saving} onClick={() => openEdit(item)} className="flex items-center gap-1.5 rounded-lg border border-white/[0.08] px-3 py-2 text-xs text-gray-300 disabled:opacity-50">
                    <Pencil size={13} />Edit Schedule
                  </button>
                  <button disabled={saving} onClick={() => disable(item)} className="flex items-center gap-1.5 rounded-lg border border-red-500/20 px-3 py-2 text-xs text-red-300 disabled:opacity-50">
                    <Trash2 size={13} />Disable
                  </button>
                </div>
              </div>
              <div className="mt-4 grid gap-2 border-t border-white/[0.05] pt-4 text-[11px] text-gray-500 md:grid-cols-3">
                <div>Last analysis: {item.last_run_at ? new Date(item.last_run_at).toLocaleString() : "Never"}</div>
                <div>Next run: {item.enabled && item.next_run_at ? new Date(item.next_run_at).toLocaleString() : "Not scheduled"}</div>
                <div>Last result: <span className={item.last_result === "failed" ? "text-red-400" : "text-gray-300"}>{item.last_result}</span></div>
                {item.last_error && <div className="flex items-center gap-1 text-red-400 md:col-span-3"><AlertTriangle size={12} />{item.last_error}</div>}
              </div>
            </div>
          ))}
        </div>
      )}

      {modalOpen && (
        <div className="fixed inset-0 z-[100] flex items-center justify-center bg-black/70 px-4" role="dialog" aria-modal="true" aria-label="Schedule re-analysis">
          <div className="w-full max-w-lg rounded-2xl border border-violet-500/20 bg-[#12121f] p-6 shadow-2xl">
            <div className="mb-6 flex items-center justify-between">
              <div>
                <div className="text-xs font-mono uppercase tracking-widest text-violet-400">Monitoring schedule</div>
                <h2 className="mt-2 text-xl font-black text-white">{editing ? "Edit Schedule" : "Schedule Re-analysis"}</h2>
              </div>
              <button onClick={() => setModalOpen(false)} aria-label="Close" className="text-gray-500 hover:text-white"><X size={18} /></button>
            </div>
            <div className="space-y-4">
              <label className="block">
                <span className="mb-2 block text-xs font-medium text-gray-400">Repository</span>
                <select disabled={Boolean(editing)} value={selectedRepositoryId} onChange={event => setSelectedRepositoryId(event.target.value)}
                  className="w-full rounded-lg border border-white/[0.08] bg-[#0a0a0f] px-3 py-3 text-sm text-gray-200 disabled:opacity-60">
                  {repositories.map(repository => (
                    <option key={repository.id} value={repository.id}>{repository.full_name} · {repository.default_branch || "Default"}</option>
                  ))}
                </select>
              </label>
              <label className="block">
                <span className="mb-2 block text-xs font-medium text-gray-400">Frequency</span>
                <select value={intervalSeconds} onChange={event => setIntervalSeconds(Number(event.target.value))}
                  className="w-full rounded-lg border border-white/[0.08] bg-[#0a0a0f] px-3 py-3 text-sm text-gray-200">
                  {INTERVALS.map(interval => <option key={interval.value} value={interval.value}>{interval.label}</option>)}
                </select>
              </label>
              <label className="flex items-center justify-between rounded-lg border border-white/[0.08] bg-[#0a0a0f] px-4 py-3">
                <span>
                  <span className="block text-sm text-gray-200">Enable monitoring</span>
                  <span className="mt-1 block text-[10px] text-gray-600">Background re-analysis will remain active after this session closes.</span>
                </span>
                <input type="checkbox" checked={enabled} onChange={event => setEnabled(event.target.checked)} className="h-4 w-4 accent-violet-500" />
              </label>
            </div>
            <div className="mt-6 flex justify-end gap-2">
              <button onClick={() => setModalOpen(false)} className="rounded-lg border border-white/[0.08] px-4 py-2.5 text-xs text-gray-400">Cancel</button>
              <button disabled={saving || !selectedRepositoryId} onClick={save} className="btn-primary rounded-lg px-5 py-2.5 text-xs font-semibold text-white disabled:opacity-50">
                {saving ? "Saving..." : "Save Schedule"}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
