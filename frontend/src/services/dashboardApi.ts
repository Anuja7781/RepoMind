import { getCsrfHeader } from "./userApi"
import type { RepositoryAnalysis, SecurityFinding } from "./analysisApi"

export interface HistoryItem {
  id: string
  analysis_id: string | null
  repository: string | null
  repository_id: string
  branch: string | null
  commit_sha: string | null
  started_at: string
  completed_at: string | null
  duration_seconds: number | null
  analysis_type: "manual" | "scheduled"
  status: "completed" | "failed" | "running" | "scheduled"
  is_latest_success: boolean
  summary: Record<string, number>
}

export interface HistoryPage {
  items: HistoryItem[]
  page: number
  page_size: number
  total: number
  pages: number
}

export interface MonitoringItem {
  id: string
  repository_id: string
  repository: string
  branch: string | null
  enabled: boolean
  interval_seconds: number
  paused_at: string | null
  last_run_at: string | null
  next_run_at: string | null
  last_error: string | null
  last_result: "completed" | "failed" | "running" | "scheduled" | "never"
  retry_count: number
}

export interface RepoNotification {
  id: string
  type: string
  title: string
  message: string
  payload: Record<string, unknown>
  read: boolean
  created_at: string
  analysis_run_id: string | null
}

export interface AnalysisComparisonFinding {
  previous?: SecurityFinding
  current?: SecurityFinding
  [key: string]: unknown
}

export interface AnalysisDetail {
  id: string
  analysis_id: string | null
  repository_id: string
  repository: string | null
  owner: string | null
  repository_name: string | null
  branch: string | null
  commit_sha: string | null
  status: "completed" | "failed" | "running" | "scheduled"
  trigger_type: "manual" | "scheduled"
  duration_seconds: number | null
  started_at: string
  completed_at: string | null
  error_message: string | null
  snapshot: RepositoryAnalysis | null
  comparison: {
    previous_run_id: string | null
    previous_commit_sha: string | null
    baseline_exists: boolean
    security: {
      new: Array<{ rule_id: string; title: string; severity: string; count: number; locations: string[] }>
      resolved: Array<{ rule_id: string; title: string; severity: string; count: number; locations: string[] }>
      modified: AnalysisComparisonFinding[]
    }
    architecture: { added: string[]; removed: string[]; unchanged: string[] }
    database: { added: string[]; removed: string[]; unchanged: string[]; available: boolean }
    change_impact: { added: string[]; removed: string[]; unchanged: string[] }
  }
  results: Array<{ result_type: string; payload: Record<string, unknown> }>
}

async function readError(response: Response, fallback: string): Promise<string> {
  const payload = await response.json().catch(() => null)
  return payload && typeof payload.detail === "string" ? payload.detail : fallback
}

export async function getHistory(params: {
  page?: number
  pageSize?: number
  repository?: string
  status?: string
  dateFrom?: string
  dateTo?: string
  search?: string
} = {}): Promise<HistoryPage> {
  const query = new URLSearchParams()
  if (params.page) query.set("page", String(params.page))
  if (params.pageSize) query.set("page_size", String(params.pageSize))
  if (params.repository) query.set("repository", params.repository)
  if (params.status) query.set("status", params.status)
  if (params.dateFrom) query.set("date_from", params.dateFrom)
  if (params.dateTo) query.set("date_to", params.dateTo)
  if (params.search) query.set("search", params.search)
  const response = await fetch(`/api/dashboard/history?${query}`, { credentials: "include", cache: "no-store" })
  if (!response.ok) throw new Error(await readError(response, "Analysis history could not be loaded."))
  return await response.json() as HistoryPage
}

export async function getHistoryDetail(runId: string): Promise<AnalysisDetail> {
  const response = await fetch(`/api/dashboard/history/${encodeURIComponent(runId)}`, {
    credentials: "include",
    cache: "no-store",
  })
  if (!response.ok) throw new Error(await readError(response, "The analysis details could not be loaded."))
  return await response.json() as AnalysisDetail
}

export async function getMonitoring(): Promise<MonitoringItem[]> {
  const response = await fetch("/api/dashboard/monitoring", { credentials: "include", cache: "no-store" })
  if (!response.ok) throw new Error(await readError(response, "Monitoring settings could not be loaded."))
  return await response.json() as MonitoringItem[]
}

export async function updateMonitoring(
  repositoryId: string,
  intervalSeconds: number,
  enabled: boolean,
): Promise<unknown> {
  const response = await fetch(`/api/dashboard/monitoring/${encodeURIComponent(repositoryId)}`, {
    method: "POST",
    credentials: "include",
    headers: { "Content-Type": "application/json", ...getCsrfHeader() },
    body: JSON.stringify({ interval_seconds: intervalSeconds, enabled }),
  })
  if (!response.ok) throw new Error(await readError(response, "Monitoring settings could not be updated."))
  return await response.json()
}

export async function disableMonitoring(repositoryId: string): Promise<void> {
  const response = await fetch(`/api/dashboard/monitoring/${encodeURIComponent(repositoryId)}`, {
    method: "DELETE",
    credentials: "include",
    headers: getCsrfHeader(),
  })
  if (!response.ok) throw new Error(await readError(response, "Monitoring could not be disabled."))
}

export async function getNotifications(unreadOnly = false): Promise<RepoNotification[]> {
  const query = unreadOnly ? "?unread_only=true" : ""
  const response = await fetch(`/api/dashboard/notifications${query}`, { credentials: "include", cache: "no-store" })
  if (!response.ok) throw new Error(await readError(response, "Notifications could not be loaded."))
  return await response.json() as RepoNotification[]
}

export async function markNotificationRead(notificationId: string): Promise<void> {
  const response = await fetch(`/api/dashboard/notifications/${encodeURIComponent(notificationId)}/read`, {
    method: "POST",
    credentials: "include",
    headers: getCsrfHeader(),
  })
  if (!response.ok) throw new Error(await readError(response, "The notification could not be updated."))
}
