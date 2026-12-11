export interface AuthUser {
  id: string
  name: string
  email: string
}

export interface PersistedRepository {
  id: string
  provider: string
  owner: string
  name: string
  full_name: string
  normalized_url: string
  default_branch: string | null
  metadata: Record<string, unknown>
  updated_at: string
}

export interface PersistedAnalysisRun {
  id: string
  repository_id: string
  analysis_id: string | null
  commit_sha: string | null
  branch: string | null
  status: "running" | "completed" | "failed"
  is_latest_success: boolean
  started_at: string
  completed_at: string | null
}

async function parseError(response: Response, fallback: string): Promise<string> {
  const payload = await response.json().catch(() => null)
  if (payload && typeof payload.detail === "string") return payload.detail
  if (Array.isArray(payload?.detail)) {
    const messages = payload.detail
      .map((item: unknown) => typeof item === "object" && item && "msg" in item ? String((item as { msg: unknown }).msg) : null)
      .filter((item: string | null): item is string => Boolean(item))
    if (messages.length) return messages.join(" ")
  }
  return fallback
}

export async function registerUser(fullName: string, email: string, password: string, confirmPassword: string): Promise<AuthUser> {
  const response = await fetch("/api/auth/register", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    credentials: "include",
    body: JSON.stringify({ full_name: fullName, email, password, confirm_password: confirmPassword }),
  })
  if (!response.ok) throw new Error(await parseError(response, "Registration could not be completed."))
  return await response.json() as AuthUser
}

export async function loginUser(email: string, password: string): Promise<AuthUser> {
  const response = await fetch("/api/auth/login", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    credentials: "include",
    body: JSON.stringify({ email, password }),
  })
  if (!response.ok) throw new Error(await parseError(response, "Sign-in could not be completed."))
  return await response.json() as AuthUser
}

export async function restoreSession(): Promise<AuthUser | null> {
  const response = await fetch("/api/auth/session", { credentials: "include", cache: "no-store" })
  if (response.status === 401) return null
  if (!response.ok) throw new Error(await parseError(response, "The session could not be restored."))
  return await response.json() as AuthUser
}

export async function logoutUser(): Promise<void> {
  const response = await fetch("/api/auth/logout", {
    method: "POST",
    credentials: "include",
    headers: getCsrfHeader(),
  })
  if (!response.ok) throw new Error(await parseError(response, "Logout could not be completed."))
}

export async function loadPersistedRepositories(): Promise<PersistedRepository[]> {
  const response = await fetch("/api/auth/repositories", { credentials: "include", cache: "no-store" })
  if (!response.ok) throw new Error(await parseError(response, "Repositories could not be loaded."))
  return await response.json() as PersistedRepository[]
}

export async function loadAnalysisHistory(): Promise<PersistedAnalysisRun[]> {
  const response = await fetch("/api/auth/analysis-history", { credentials: "include", cache: "no-store" })
  if (!response.ok) throw new Error(await parseError(response, "Analysis history could not be loaded."))
  return await response.json() as PersistedAnalysisRun[]
}

export function getCsrfHeader(): Record<string, string> {
  if (typeof document === "undefined") return {}
  let cookies = ""
  try {
    cookies = document.cookie
  } catch {
    return {}
  }
  const match = cookies
    .split("; ")
    .find(cookie => cookie.startsWith("repomind_csrf="))
  if (!match) return {}
  return { "X-RepoMind-CSRF": decodeURIComponent(match.split("=").slice(1).join("=")) }
}
