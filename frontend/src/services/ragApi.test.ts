// @vitest-environment jsdom

import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

const mocks = vi.hoisted(() => ({
  getAnalysisAuthorizationHeader: vi.fn(() => "Bearer analysis-key"),
  saveAnalysisAccessKey: vi.fn(),
  getCsrfHeader: vi.fn(() => ({ "X-RepoMind-CSRF": "csrf-token" })),
}))

vi.mock("./analysisAccess", () => ({
  getAnalysisAuthorizationHeader: mocks.getAnalysisAuthorizationHeader,
  saveAnalysisAccessKey: mocks.saveAnalysisAccessKey,
}))
vi.mock("./userApi", () => ({
  getCsrfHeader: mocks.getCsrfHeader,
}))

import {
  chatWithRepository,
  getRepositoryIndexStatus,
  indexRepository,
  searchRepositoryCode,
} from "./ragApi"

const fetchMock = vi.fn()

beforeEach(() => {
  fetchMock.mockReset()
  vi.stubGlobal("fetch", fetchMock)
})

afterEach(() => {
  vi.unstubAllGlobals()
  vi.clearAllMocks()
})

function response(payload: unknown, status = 200): Response {
  return {
    ok: status >= 200 && status < 300,
    status,
    json: async () => payload,
  } as Response
}

describe("RAG API client", () => {
  it("uses the current analysis ID and authenticated, CSRF-protected session for indexing", async () => {
    fetchMock.mockResolvedValue(response({ status: "queued" }))
    const controller = new AbortController()

    await indexRepository("analysis-1", false, controller.signal)

    expect(fetchMock).toHaveBeenCalledWith(
      "/api/rag/index",
      expect.objectContaining({
        method: "POST",
        credentials: "include",
        signal: controller.signal,
        headers: {
          Authorization: "Bearer analysis-key",
          "X-RepoMind-CSRF": "csrf-token",
          "Content-Type": "application/json",
        },
        body: JSON.stringify({ analysis_id: "analysis-1", force: false }),
      }),
    )
  })

  it("polls status for the repository and exact commit", async () => {
    fetchMock.mockResolvedValue(response({ status: "completed" }))

    await getRepositoryIndexStatus("repo-id", "commit-sha")

    expect(fetchMock).toHaveBeenCalledWith(
      "/api/rag/status/repo-id?commit_sha=commit-sha",
      expect.objectContaining({
        method: "GET",
        credentials: "include",
        cache: "no-store",
        headers: {
          Authorization: "Bearer analysis-key",
          "X-RepoMind-CSRF": "csrf-token",
        },
      }),
    )
  })

  it("sends search and chat requests to their separate backend endpoints", async () => {
    fetchMock
      .mockResolvedValueOnce(response({ status: "completed", results: [] }))
      .mockResolvedValueOnce(response({ status: "completed", answer: "Answer", evidence: [], citations: [] }))

    await searchRepositoryCode({
      repository_id: "repo-id",
      commit_sha: "commit-sha",
      query: "How is login handled?",
    })
    await chatWithRepository({
      repository_id: "repo-id",
      commit_sha: "commit-sha",
      question: "How is login handled?",
    })

    expect(fetchMock.mock.calls[0]?.[0]).toBe("/api/rag/search")
    expect(JSON.parse(fetchMock.mock.calls[0]?.[1]?.body as string)).toEqual({
      repository_id: "repo-id",
      commit_sha: "commit-sha",
      query: "How is login handled?",
      top_k: 5,
      file_path: null,
      language: null,
    })
    expect(fetchMock.mock.calls[1]?.[0]).toBe("/api/rag/chat")
    expect(JSON.parse(fetchMock.mock.calls[1]?.[1]?.body as string)).toEqual({
      repository_id: "repo-id",
      commit_sha: "commit-sha",
      question: "How is login handled?",
      top_k: 5,
      file_path: null,
      language: null,
    })
  })

  it("surfaces backend errors and clears the browser access key on unauthorized responses", async () => {
    fetchMock.mockResolvedValueOnce(response({ detail: "Index is unavailable." }, 503))
    await expect(indexRepository("analysis-1")).rejects.toThrow("Index is unavailable.")

    fetchMock.mockResolvedValueOnce(response({ detail: "Unauthorized." }, 401))
    await expect(indexRepository("analysis-1")).rejects.toThrow("Authentication or backend access was rejected.")
    expect(mocks.saveAnalysisAccessKey).toHaveBeenCalledWith("")
  })
})
