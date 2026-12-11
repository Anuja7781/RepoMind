import {
  getAnalysisAuthorizationHeader,
  saveAnalysisAccessKey,
} from "./analysisAccess"
import { getCsrfHeader } from "./userApi"

export type RagIndexState = "queued" | "running" | "completed" | "partial" | "failed"

export interface RagIndexStatus {
  index_id: string
  repository_id: string
  repository: string
  analysis_id: string
  commit_sha: string
  embedding_model: string
  status: RagIndexState
  files_total: number
  files_processed: number
  chunks_total: number
  chunks_indexed: number
  failures: string[]
  error_message: string | null
}

export interface RagRepositoryQuery {
  repository_id: string
  commit_sha: string
  top_k?: number
  file_path?: string | null
  language?: string | null
}

export interface RagEvidence {
  evidence_id: string
  file_path: string
  language: string
  symbol_name: string | null
  line_start: number
  line_end: number
  similarity: number
  content: string
}

export interface RagSearchResponse {
  repository_id: string
  repository: string
  commit_sha: string
  query: string
  status: "completed" | "insufficient_evidence"
  results: RagEvidence[]
}

export interface RagCitation {
  file_path: string
  language: string
  symbol_name: string | null
  line_start: number
  line_end: number
  evidence_id: string
}

export interface RagChatResponse {
  answer: string
  status: "completed" | "insufficient_evidence"
  repository_id: string
  repository: string
  commit_sha: string
  model: string
  citations: RagCitation[]
  evidence: RagEvidence[]
}

function detailMessage(payload: unknown): string | null {
  if (typeof payload !== "object" || payload === null || !("detail" in payload)) return null
  const detail = payload.detail
  if (typeof detail === "string") return detail
  if (typeof detail === "object" && detail !== null && "message" in detail && typeof detail.message === "string") {
    return detail.message
  }
  if (Array.isArray(detail)) {
    const messages = detail
      .map(item => typeof item === "object" && item !== null && "msg" in item && typeof item.msg === "string" ? item.msg : null)
      .filter((message): message is string => Boolean(message))
    return messages.length ? messages.join(" ") : null
  }
  return null
}

async function requestJson<T>(
  path: string,
  init: RequestInit,
  fallbackMessage: string,
): Promise<T> {
  let response: Response
  try {
    response = await fetch(path, {
      ...init,
      credentials: "include",
      cache: init.method === "GET" ? "no-store" : init.cache,
      headers: {
        Authorization: getAnalysisAuthorizationHeader(),
        ...getCsrfHeader(),
        ...init.headers,
      },
    })
  } catch (error) {
    if (error instanceof Error && error.name === "AbortError") throw error
    throw new Error("The RepoMind backend could not be reached. Check the backend connection and retry.")
  }

  const payload: unknown = await response.json().catch(() => null)
  if (!response.ok) {
    if (response.status === 401) {
      saveAnalysisAccessKey("")
      throw new Error("Authentication or backend access was rejected. Sign in again and retry.")
    }
    throw new Error(detailMessage(payload) ?? fallbackMessage)
  }
  if (typeof payload !== "object" || payload === null) {
    throw new Error("The RepoMind backend returned an invalid RAG response.")
  }
  return payload as T
}

export function indexRepository(
  analysisId: string,
  force = false,
  signal?: AbortSignal,
): Promise<RagIndexStatus> {
  return requestJson(
    "/api/rag/index",
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ analysis_id: analysisId, force }),
      signal,
    },
    "Repository indexing could not be started.",
  )
}

export function getRepositoryIndexStatus(
  repositoryId: string,
  commitSha: string,
  signal?: AbortSignal,
): Promise<RagIndexStatus> {
  const query = new URLSearchParams({ commit_sha: commitSha })
  return requestJson(
    `/api/rag/status/${encodeURIComponent(repositoryId)}?${query.toString()}`,
    { method: "GET", signal },
    "Repository indexing status could not be loaded.",
  )
}

export function searchRepositoryCode(
  query: RagRepositoryQuery & { query: string },
  signal?: AbortSignal,
): Promise<RagSearchResponse> {
  return requestJson(
    "/api/rag/search",
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ top_k: 5, file_path: null, language: null, ...query }),
      signal,
    },
    "Repository source search failed.",
  )
}

export function chatWithRepository(
  request: RagRepositoryQuery & { question: string },
  signal?: AbortSignal,
): Promise<RagChatResponse> {
  return requestJson(
    "/api/rag/chat",
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ top_k: 5, file_path: null, language: null, ...request }),
      signal,
    },
    "Repository chat request failed.",
  )
}
