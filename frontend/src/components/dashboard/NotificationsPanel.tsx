import { useEffect, useState } from "react"
import { Bell, Check } from "lucide-react"
import { getNotifications, markNotificationRead, type RepoNotification } from "@/services/dashboardApi"

export default function NotificationsPanel({ onOpenAnalysis }: { onOpenAnalysis?: (runId: string) => void }) {
  const [notifications, setNotifications] = useState<RepoNotification[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState("")

  const load = async () => {
    try {
      setNotifications(await getNotifications(false))
    } catch (loadError) {
      setError(loadError instanceof Error ? loadError.message : "Notifications could not be loaded.")
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => { void load() }, [])

  useEffect(() => {
    const timer = window.setInterval(() => {
      if (document.visibilityState === "visible") void load()
    }, 15000)
    return () => window.clearInterval(timer)
  }, [])

  const read = async (notification: RepoNotification) => {
    try {
      await markNotificationRead(notification.id)
      setNotifications(items => items.map(item => item.id === notification.id ? { ...item, read: true } : item))
      if (notification.analysis_run_id) onOpenAnalysis?.(notification.analysis_run_id)
    } catch (readError) {
      setError(readError instanceof Error ? readError.message : "The notification could not be updated.")
    }
  }

  return (
    <div className="max-w-3xl mx-auto px-6 py-10">
      <div className="mb-6 flex items-center gap-3">
        <div className="flex h-10 w-10 items-center justify-center rounded-xl border border-violet-500/20 bg-violet-500/[0.08] text-violet-300">
          <Bell size={18} />
        </div>
        <div>
          <div className="section-label mb-1">Updates</div>
          <h1 className="text-2xl font-black text-white">Notifications</h1>
        </div>
      </div>
      {error && <div role="alert" className="mb-4 rounded-lg border border-red-500/20 bg-red-500/[0.06] px-4 py-3 text-xs text-red-300">{error}</div>}
      {loading ? (
        <div className="rounded-xl border border-white/[0.08] bg-[#12121f] p-8 text-center text-sm text-gray-500">Loading notifications...</div>
      ) : notifications.length === 0 ? (
        <div className="rounded-xl border border-white/[0.08] bg-[#12121f] p-8 text-center text-sm text-gray-500">No scheduled-analysis notifications yet.</div>
      ) : (
        <div className="space-y-3">
          {notifications.map(notification => (
            <button key={notification.id} onClick={() => read(notification)}
              className={`w-full rounded-xl border p-4 text-left ${notification.read ? "border-white/[0.06] bg-[#12121f]" : "border-violet-500/20 bg-violet-500/[0.04]"}`}>
              <div className="flex items-start justify-between gap-4">
                <div>
                  <div className="text-sm font-semibold text-gray-200">{notification.title}</div>
                  <div className="mt-1 text-xs leading-relaxed text-gray-500">{notification.message}</div>
                  <div className="mt-2 text-[10px] text-gray-600">{new Date(notification.created_at).toLocaleString()}</div>
                </div>
                {notification.read ? <Check size={14} className="shrink-0 text-gray-600" /> : <span className="mt-1 h-2 w-2 shrink-0 rounded-full bg-violet-400" />}
              </div>
            </button>
          ))}
        </div>
      )}
    </div>
  )
}
