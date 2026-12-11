// @vitest-environment jsdom

import { act } from "react"
import { createRoot, type Root } from "react-dom/client"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import type { RepositoryAnalysis } from "@/services/analysisApi"
import RepositoryChat from "./RepositoryChat"

const mocks = vi.hoisted(() => ({
  chatWithRepository: vi.fn(),
  getRepositoryIndexStatus: vi.fn(),
  indexRepository: vi.fn(),
  searchRepositoryCode: vi.fn(),
}))

vi.mock("@/services/ragApi", () => mocks)

function analysis(): RepositoryAnalysis {
  return {
    analysis_id: "analysis-1",
    owner: "octocat",
    name: "sample-repo",
    default_branch: "main",
    coverage: { commit_id: "a".repeat(40) },
  } as RepositoryAnalysis
}

function indexStatus(status: "queued" | "running" | "completed" | "partial" | "failed" = "completed") {
  return {
    index_id: "index-1",
    repository_id: "repo-1",
    repository: "octocat/sample-repo",
    analysis_id: "analysis-1",
    commit_sha: "a".repeat(40),
    embedding_model: "sentence-transformers/all-MiniLM-L6-v2",
    status,
    files_total: 4,
    files_processed: status === "running" ? 2 : 4,
    chunks_total: 6,
    chunks_indexed: status === "running" ? 3 : 6,
    failures: [],
    error_message: null,
  }
}

let container: HTMLDivElement
let root: Root

beforeEach(() => {
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true)
  sessionStorage.clear()
  mocks.chatWithRepository.mockReset().mockResolvedValue({
    answer: "The service uses **sessions**.\n\n```ts\nconst active = true\n```",
    status: "completed",
    repository_id: "repo-1",
    repository: "octocat/sample-repo",
    commit_sha: "a".repeat(40),
    model: "openai/gpt-oss-20b",
    citations: [{
      evidence_id: "E1",
      file_path: "src/auth.ts",
      language: "typescript",
      symbol_name: "requireSession",
      line_start: 10,
      line_end: 14,
    }],
    evidence: [{
      evidence_id: "E1",
      file_path: "src/auth.ts",
      language: "typescript",
      symbol_name: "requireSession",
      line_start: 10,
      line_end: 14,
      similarity: 0.91,
      content: "function requireSession() {}",
    }],
  })
  mocks.getRepositoryIndexStatus.mockReset().mockResolvedValue(indexStatus())
  mocks.indexRepository.mockReset().mockResolvedValue(indexStatus())
  mocks.searchRepositoryCode.mockReset().mockResolvedValue({
    repository_id: "repo-1",
    repository: "octocat/sample-repo",
    commit_sha: "a".repeat(40),
    query: "How is login handled?",
    status: "completed",
    results: [{
      evidence_id: "E1",
      file_path: "src/auth.ts",
      language: "typescript",
      symbol_name: "requireSession",
      line_start: 10,
      line_end: 14,
      similarity: 0.91,
      content: "function requireSession() {}",
    }],
  })
  container = document.createElement("div")
  document.body.appendChild(container)
  root = createRoot(container)
})

afterEach(async () => {
  await act(async () => root.unmount())
  container.remove()
  sessionStorage.clear()
  vi.unstubAllGlobals()
  vi.clearAllMocks()
})

describe("RepositoryChat", () => {
  it("checks or starts indexing with the current analysis, then enables chat when ready", async () => {
    await act(async () => root.render(<RepositoryChat repository={analysis()} />))

    expect(container.textContent).toContain("Index this repository to start")
    const indexButton = [...container.querySelectorAll("button")]
      .find(button => button.textContent?.includes("Check / Index Repository"))
    expect(indexButton).toBeDefined()

    await act(async () => {
      indexButton?.click()
      await Promise.resolve()
    })

    expect(mocks.indexRepository).toHaveBeenCalledWith("analysis-1", false)
    expect(container.textContent).toContain("Repository index is ready")
    const composer = container.querySelector("textarea")
    expect(composer?.disabled).toBe(false)
    expect(container.textContent).toContain("Which files should a new developer understand first?")
  })

  it("renders evidence-backed chat, performs source search, and clears local conversation state", async () => {
    mocks.indexRepository.mockResolvedValue(indexStatus("completed"))
    await act(async () => root.render(<RepositoryChat repository={analysis()} />))
    await act(async () => {
      container.querySelector<HTMLButtonElement>("button")?.click()
      await Promise.resolve()
    })

    const suggestion = [...container.querySelectorAll("button")]
      .find(button => button.textContent?.includes("How does authentication work?"))
    await act(async () => suggestion?.click())
    await act(async () => {
      [...container.querySelectorAll("button")]
        .find(button => button.textContent?.trim() === "Ask")
        ?.click()
      await Promise.resolve()
    })

    expect(mocks.chatWithRepository).toHaveBeenCalledWith({
      repository_id: "repo-1",
      commit_sha: "a".repeat(40),
      question: "How does authentication work?",
    })
    expect(container.textContent).toContain("The service uses sessions.")
    expect(container.textContent).toContain("src/auth.ts:L10-L14")
    expect(container.textContent).toContain("View 1 retrieved source excerpt")

    await act(async () => suggestion?.click())
    await act(async () => {
      [...container.querySelectorAll("button")]
        .find(button => button.textContent?.includes("Search code"))
        ?.click()
      await Promise.resolve()
    })
    expect(mocks.searchRepositoryCode).toHaveBeenCalledWith({
      repository_id: "repo-1",
      commit_sha: "a".repeat(40),
      query: "How does authentication work?",
    })
    expect(container.textContent).toContain("Found 1 relevant source excerpt.")

    await act(async () => {
      [...container.querySelectorAll("button")]
        .find(button => button.textContent?.includes("Clear conversation"))
        ?.click()
    })
    expect(container.textContent).not.toContain("The service uses sessions.")
  })

  it("shows indexing progress returned from the backend", async () => {
    mocks.indexRepository.mockResolvedValue(indexStatus("running"))
    await act(async () => root.render(<RepositoryChat repository={analysis()} />))
    await act(async () => {
      [...container.querySelectorAll("button")]
        .find(button => button.textContent?.includes("Check / Index Repository"))
        ?.click()
      await Promise.resolve()
    })

    expect(container.textContent).toContain("2 of 4 files processed")
    expect(container.textContent).toContain("3 of 6 chunks indexed")
    expect(mocks.getRepositoryIndexStatus).not.toHaveBeenCalled()
  })

  it("supports Enter to ask and displays API errors without fake answers", async () => {
    mocks.indexRepository.mockResolvedValue(indexStatus())
    await act(async () => root.render(<RepositoryChat repository={analysis()} />))
    await act(async () => {
      [...container.querySelectorAll("button")]
        .find(button => button.textContent?.includes("Check / Index Repository"))
        ?.click()
      await Promise.resolve()
    })

    const textarea = container.querySelector("textarea")
    if (!textarea) throw new Error("Chat composer was not rendered.")
    await act(async () => {
      const setter = Object.getOwnPropertyDescriptor(
        HTMLTextAreaElement.prototype,
        "value",
      )?.set
      setter?.call(textarea, "Where is session validation?")
      textarea.dispatchEvent(new Event("input", { bubbles: true }))
      textarea.dispatchEvent(new KeyboardEvent("keydown", {
        key: "Enter",
        bubbles: true,
        cancelable: true,
      }))
      await Promise.resolve()
    })
    expect(mocks.chatWithRepository).toHaveBeenCalledWith({
      repository_id: "repo-1",
      commit_sha: "a".repeat(40),
      question: "Where is session validation?",
    })

    mocks.chatWithRepository.mockRejectedValueOnce(new Error("Groq is temporarily unavailable."))
    await act(async () => {
      const setter = Object.getOwnPropertyDescriptor(
        HTMLTextAreaElement.prototype,
        "value",
      )?.set
      setter?.call(textarea, "Try again")
      textarea.dispatchEvent(new Event("input", { bubbles: true }))
      textarea.dispatchEvent(new KeyboardEvent("keydown", {
        key: "Enter",
        bubbles: true,
        cancelable: true,
      }))
      await Promise.resolve()
      await Promise.resolve()
    })
    expect(container.textContent).toContain("Groq is temporarily unavailable.")
  })
})
