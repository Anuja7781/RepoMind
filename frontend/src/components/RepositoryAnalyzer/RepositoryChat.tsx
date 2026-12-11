import { useEffect, useRef, useState, type FormEvent, type KeyboardEvent, type ReactNode } from "react"
import {
  AlertCircle,
  Bot,
  CheckCircle2,
  Code2,
  Loader2,
  RotateCw,
  Search,
  Send,
  Sparkles,
  Trash2,
  UserRound,
} from "lucide-react"
import type { RepositoryAnalysis } from "@/services/analysisApi"
import {
  chatWithRepository,
  getRepositoryIndexStatus,
  indexRepository,
  searchRepositoryCode,
  type RagCitation,
  type RagEvidence,
  type RagIndexStatus,
} from "@/services/ragApi"

interface ChatMessage {
  id: string
  role: "user" | "assistant"
  content: string
  citations?: RagCitation[]
  evidence?: RagEvidence[]
  model?: string
  kind?: "search"
}

const SUGGESTED_QUESTIONS = [
  "Explain this repository's architecture.",
  "How does authentication work?",
  "Explain the database structure.",
  "What are the main functionalities?",
  "Which files should a new developer understand first?",
]

function messageId(): string {
  return `${Date.now()}-${Math.random().toString(36).slice(2)}`
}

function inlineMarkdown(text: string): ReactNode[] {
  const tokens = text.split(/(`[^`]+`|\*\*[^*]+\*\*|\*[^*]+\*)/g)
  return tokens.map((token, index) => {
    if (token.startsWith("`") && token.endsWith("`")) {
      return <code key={index} className="rounded bg-black/30 px-1.5 py-0.5 font-mono text-violet-200">{token.slice(1, -1)}</code>
    }
    if (token.startsWith("**") && token.endsWith("**")) {
      return <strong key={index} className="font-semibold text-gray-100">{token.slice(2, -2)}</strong>
    }
    if (token.startsWith("*") && token.endsWith("*")) {
      return <em key={index}>{token.slice(1, -1)}</em>
    }
    return token
  })
}

function MarkdownMessage({ content }: { content: string }) {
  const lines = content.split("\n")
  const blocks: ReactNode[] = []
  let paragraph: string[] = []
  let list: string[] = []
  let listOrdered = false
  let code: string[] | null = null
  let codeLanguage = ""

  const flushParagraph = () => {
    if (!paragraph.length) return
    blocks.push(
      <p key={`p-${blocks.length}`} className="mb-3 last:mb-0 leading-relaxed">
        {inlineMarkdown(paragraph.join(" "))}
      </p>,
    )
    paragraph = []
  }
  const flushList = () => {
    if (!list.length) return
    const List = listOrdered ? "ol" : "ul"
    blocks.push(
      <List key={`list-${blocks.length}`} className={`${listOrdered ? "list-decimal" : "list-disc"} mb-3 space-y-1 pl-5 text-gray-200`}>
        {list.map((item, index) => <li key={index}>{inlineMarkdown(item)}</li>)}
      </List>,
    )
    list = []
  }
  const flushText = () => {
    flushParagraph()
    flushList()
  }

  for (const line of lines) {
    const fence = line.match(/^\s*```([\w+-]*)\s*$/)
    if (fence) {
      if (code === null) {
        flushText()
        code = []
        codeLanguage = fence[1] ?? ""
      } else {
        blocks.push(
          <div key={`code-${blocks.length}`} className="mb-3 overflow-hidden rounded-lg border border-white/[0.08] bg-[#080810]">
            {codeLanguage && <div className="border-b border-white/[0.06] px-3 py-1.5 font-mono text-[10px] uppercase text-gray-500">{codeLanguage}</div>}
            <pre className="max-w-full overflow-x-auto p-3 text-xs leading-relaxed text-cyan-100"><code>{code.join("\n")}</code></pre>
          </div>,
        )
        code = null
        codeLanguage = ""
      }
      continue
    }
    if (code !== null) {
      code.push(line)
      continue
    }

    const heading = line.match(/^(#{1,3})\s+(.+)$/)
    const listItem = line.match(/^\s*(?:[-*]\s+|(\d+)\.\s+)(.+)$/)
    if (!line.trim() || heading || listItem) flushText()
    if (heading) {
      const Heading = `h${heading[1].length}` as "h1" | "h2" | "h3"
      blocks.push(<Heading key={`h-${blocks.length}`} className="mb-2 mt-3 font-semibold text-white">{inlineMarkdown(heading[2])}</Heading>)
    } else if (listItem) {
      const ordered = Boolean(listItem[1])
      if (list.length && ordered !== listOrdered) flushList()
      listOrdered = ordered
      list.push(listItem[2] ?? "")
    } else if (line.trim()) {
      paragraph.push(line.trim())
    }
  }

  if (code !== null) {
    blocks.push(
      <pre key={`code-${blocks.length}`} className="mb-3 max-w-full overflow-x-auto rounded-lg border border-white/[0.08] bg-[#080810] p-3 text-xs leading-relaxed text-cyan-100">
        <code>{code.join("\n")}</code>
      </pre>,
    )
  }
  flushText()
  return <div className="text-sm text-gray-200">{blocks}</div>
}

function githubFileUrl(repository: RepositoryAnalysis, commitSha: string, filePath: string, lineStart: number, lineEnd: number): string {
  const encodedPath = filePath.split("/").map(encodeURIComponent).join("/")
  return `https://github.com/${encodeURIComponent(repository.owner)}/${encodeURIComponent(repository.name)}/blob/${encodeURIComponent(commitSha)}/${encodedPath}#L${lineStart}-L${lineEnd}`
}

function SourceEvidence({
  repository,
  commitSha,
  citations,
  evidence,
}: {
  repository: RepositoryAnalysis
  commitSha: string
  citations: RagCitation[]
  evidence: RagEvidence[]
}) {
  if (!citations.length && !evidence.length) return null
  const evidenceById = new Map(evidence.map(item => [item.evidence_id, item]))

  return (
    <div className="mt-4 border-t border-white/[0.08] pt-3">
      {citations.length > 0 && (
        <div className="space-y-2">
          <div className="text-[10px] font-mono uppercase tracking-widest text-violet-300">Sources</div>
          {citations.map(citation => (
            <a
              key={citation.evidence_id}
              href={githubFileUrl(repository, commitSha, citation.file_path, citation.line_start, citation.line_end)}
              target="_blank"
              rel="noreferrer"
              className="flex min-w-0 items-start gap-2 rounded-lg border border-violet-400/15 bg-violet-400/[0.04] px-3 py-2 text-xs text-violet-200 hover:border-violet-400/35"
            >
              <Code2 size={13} className="mt-0.5 shrink-0" />
              <span className="min-w-0 break-all font-mono">{citation.file_path}:L{citation.line_start}-L{citation.line_end}</span>
              {citation.symbol_name && <span className="ml-auto shrink-0 text-gray-500">{citation.symbol_name}</span>}
            </a>
          ))}
        </div>
      )}
      {evidence.length > 0 && (
        <details className="mt-3 rounded-lg border border-white/[0.06] bg-black/10">
          <summary className="cursor-pointer px-3 py-2 text-xs text-gray-400">
            View {evidence.length} retrieved {evidence.length === 1 ? "source excerpt" : "source excerpts"}
          </summary>
          <div className="space-y-2 border-t border-white/[0.06] p-2">
            {evidence.map(item => (
              <div key={item.evidence_id} className="overflow-hidden rounded-md border border-white/[0.06]">
                <div className="flex flex-wrap justify-between gap-2 bg-white/[0.03] px-3 py-2 text-[10px] text-gray-500">
                  <span className="break-all font-mono">{item.file_path}:L{item.line_start}-L{item.line_end}</span>
                  <span>{item.language}{item.symbol_name ? ` · ${item.symbol_name}` : ""} · similarity {Math.round(item.similarity * 100)}%</span>
                </div>
                <pre className="max-h-64 overflow-auto p-3 text-xs leading-relaxed text-gray-300"><code>{item.content}</code></pre>
              </div>
            ))}
          </div>
        </details>
      )}
      {citations.some(citation => !evidenceById.has(citation.evidence_id)) && (
        <div className="sr-only">A validated citation has no excerpt in this response.</div>
      )}
    </div>
  )
}

export default function RepositoryChat({ repository }: { repository: RepositoryAnalysis }) {
  const [index, setIndex] = useState<RagIndexStatus | null>(null)
  const [indexing, setIndexing] = useState(false)
  const [indexError, setIndexError] = useState<string | null>(null)
  const [pollError, setPollError] = useState<string | null>(null)
  const [question, setQuestion] = useState("")
  const [messages, setMessages] = useState<ChatMessage[]>([])
  const [pendingAction, setPendingAction] = useState<"chat" | "search" | null>(null)
  const [chatError, setChatError] = useState<string | null>(null)
  const [sessionMessage, setSessionMessage] = useState("")
  const scrollContainer = useRef<HTMLDivElement>(null)
  const actionLock = useRef(false)
  const statusRequestLock = useRef(false)

  const commitSha = repository.coverage?.commit_id ?? ""
  const analysisId = repository.analysis_id ?? ""
  const canChat = Boolean(
    index
    && (index.status === "completed" || index.status === "partial")
    && index.chunks_indexed > 0,
  )
  const isIndexActive = index?.status === "queued" || index?.status === "running"

  useEffect(() => {
    if (!index || !isIndexActive) return
    let cancelled = false
    let timer: number | undefined

    const poll = async () => {
      if (statusRequestLock.current) {
        timer = window.setTimeout(poll, 1800)
        return
      }
      statusRequestLock.current = true
      try {
        const latest = await getRepositoryIndexStatus(index.repository_id, index.commit_sha)
        if (cancelled) return
        setIndex(latest)
        setPollError(null)
        if (latest.status === "queued" || latest.status === "running") {
          timer = window.setTimeout(poll, 1800)
        }
      } catch (error) {
        if (cancelled) return
        setPollError(error instanceof Error ? error.message : "Indexing status could not be refreshed.")
      } finally {
        statusRequestLock.current = false
      }
    }

    timer = window.setTimeout(poll, 1800)
    return () => {
      cancelled = true
      if (timer !== undefined) window.clearTimeout(timer)
    }
  }, [index?.repository_id, index?.commit_sha, index?.status, isIndexActive])

  useEffect(() => {
    const element = scrollContainer.current
    if (element) element.scrollTop = element.scrollHeight
  }, [messages, pendingAction])

  const beginIndexing = async (force = false) => {
    if (actionLock.current || !analysisId || !commitSha) return
    actionLock.current = true
    setIndexing(true)
    setIndexError(null)
    setPollError(null)
    try {
      const next = await indexRepository(analysisId, force)
      setIndex(next)
    } catch (error) {
      setIndexError(error instanceof Error ? error.message : "Repository indexing could not be started.")
    } finally {
      actionLock.current = false
      setIndexing(false)
    }
  }

  const refreshStatus = async () => {
    if (!index || statusRequestLock.current) return
    statusRequestLock.current = true
    setPollError(null)
    try {
      const latest = await getRepositoryIndexStatus(index.repository_id, index.commit_sha)
      setIndex(latest)
    } catch (error) {
      setPollError(error instanceof Error ? error.message : "Indexing status could not be refreshed.")
    } finally {
      statusRequestLock.current = false
    }
  }

  const submitQuestion = async (kind: "chat" | "search") => {
    const submittedQuestion = question.trim()
    if (!submittedQuestion || !canChat || pendingAction) return
    const submittedMessageId = messageId()
    setPendingAction(kind)
    setChatError(null)
    setMessages(previous => [
      ...previous,
      { id: submittedMessageId, role: "user", content: submittedQuestion, kind: kind === "search" ? "search" : undefined },
    ])
    setQuestion("")

    try {
      if (!index) throw new Error("Repository indexing status is unavailable. Refresh the status and retry.")
      if (kind === "search") {
        const result = await searchRepositoryCode({
          repository_id: index.repository_id,
          commit_sha: index.commit_sha,
          query: submittedQuestion,
        })
        const citations: RagCitation[] = result.results.map(item => ({
          evidence_id: item.evidence_id,
          file_path: item.file_path,
          language: item.language,
          symbol_name: item.symbol_name,
          line_start: item.line_start,
          line_end: item.line_end,
        }))
        setMessages(previous => [
          ...previous,
          {
            id: messageId(),
            role: "assistant",
            kind: "search",
            content: result.results.length
              ? `Found ${result.results.length} relevant source ${result.results.length === 1 ? "excerpt" : "excerpts"}.`
              : "Insufficient repository evidence was found for this search.",
            citations,
            evidence: result.results,
          },
        ])
      } else {
        const result = await chatWithRepository({
          repository_id: index.repository_id,
          commit_sha: index.commit_sha,
          question: submittedQuestion,
        })
        setMessages(previous => [
          ...previous,
          {
            id: messageId(),
            role: "assistant",
            content: result.answer,
            citations: result.citations,
            evidence: result.evidence,
            model: result.model,
          },
        ])
      }
    } catch (error) {
      setMessages(previous => previous.filter(message => message.id !== submittedMessageId))
      setChatError(error instanceof Error ? error.message : "The repository request failed. Please retry.")
      setQuestion(submittedQuestion)
    } finally {
      setPendingAction(null)
    }
  }

  const handleComposerKeyDown = (event: KeyboardEvent<HTMLTextAreaElement>) => {
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault()
      void submitQuestion("chat")
    }
  }

  const handleSubmit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    void submitQuestion("chat")
  }

  const progress = index && index.files_total > 0
    ? Math.min(100, Math.round((index.files_processed / index.files_total) * 100))
    : null

  return (
    <div className="space-y-5">
      <section className="rounded-xl border border-white/[0.08] bg-[#0e0e1a] p-4 sm:p-5" aria-labelledby="rag-index-heading">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div className="min-w-0">
            <div className="flex items-center gap-2">
              <div className="flex h-8 w-8 items-center justify-center rounded-lg border border-violet-400/20 bg-violet-400/[0.07] text-violet-300">
                <Code2 size={15} />
              </div>
              <div>
                <h2 id="rag-index-heading" className="text-sm font-semibold text-white">Repository source index</h2>
                <p className="mt-1 break-all font-mono text-xs text-gray-500">{repository.owner}/{repository.name}</p>
              </div>
            </div>
            <p className="mt-3 max-w-2xl text-xs leading-relaxed text-gray-500">
              Chat answers and source search use code indexed from this completed analysis and commit. Repository content is treated as untrusted evidence.
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            {index && !isIndexActive && (
              <button
                type="button"
                onClick={() => void beginIndexing(true)}
                disabled={indexing || !analysisId || !commitSha}
                className="btn-secondary inline-flex items-center gap-2 rounded-lg px-3 py-2 text-xs disabled:opacity-50"
              >
                {indexing ? <Loader2 size={13} className="animate-spin" /> : <RotateCw size={13} />}
                {index.status === "failed" ? "Retry indexing" : "Reindex"}
              </button>
            )}
            {index && isIndexActive && (
              <button
                type="button"
                onClick={() => void refreshStatus()}
                disabled={Boolean(pollError)}
                className="btn-secondary rounded-lg px-3 py-2 text-xs disabled:opacity-50"
              >
                Refresh status
              </button>
            )}
            {!index && (
              <button
                type="button"
                onClick={() => void beginIndexing()}
                disabled={indexing || !analysisId || !commitSha}
                className="btn-primary inline-flex items-center gap-2 rounded-lg px-4 py-2 text-xs disabled:opacity-50"
              >
                {indexing ? <Loader2 size={13} className="animate-spin" /> : <Code2 size={13} />}
                {indexing ? "Checking index…" : "Check / Index Repository"}
              </button>
            )}
          </div>
        </div>

        {(!analysisId || !commitSha) && (
          <div className="mt-4 rounded-lg border border-amber-400/15 bg-amber-400/[0.04] px-3 py-2 text-xs text-amber-200" role="alert">
            This analysis has no persisted analysis ID or commit SHA. Run a completed, persisted repository analysis before using source chat.
          </div>
        )}
        {indexError && <div className="mt-4 rounded-lg border border-red-400/20 bg-red-400/[0.04] px-3 py-2 text-xs text-red-200" role="alert">{indexError}</div>}
        {pollError && (
          <div className="mt-4 flex flex-wrap items-center justify-between gap-2 rounded-lg border border-amber-400/20 bg-amber-400/[0.04] px-3 py-2 text-xs text-amber-100" role="alert">
            <span>{pollError}</span>
            <button type="button" onClick={() => void refreshStatus()} className="rounded border border-amber-300/20 px-2 py-1 text-amber-100">Retry status check</button>
          </div>
        )}
        {index && (
          <div className="mt-4 border-t border-white/[0.06] pt-4">
            <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-xs">
              <span className={`rounded-full border px-2.5 py-1 font-mono ${
                index.status === "completed" ? "border-emerald-400/20 bg-emerald-400/[0.06] text-emerald-300"
                  : index.status === "partial" ? "border-amber-400/20 bg-amber-400/[0.06] text-amber-200"
                    : index.status === "failed" ? "border-red-400/20 bg-red-400/[0.06] text-red-200"
                      : "border-violet-400/20 bg-violet-400/[0.06] text-violet-200"
              }`}>
                {isIndexActive && <Loader2 size={11} className="mr-1 inline animate-spin" />}
                {index.status.toUpperCase()}
              </span>
              <span className="text-gray-500">Commit <code className="font-mono text-gray-400">{index.commit_sha.slice(0, 12)}</code></span>
              <span className="text-gray-500">{index.embedding_model}</span>
            </div>
            {isIndexActive && (
              <div className="mt-3" aria-live="polite">
                <div className="flex justify-between text-[11px] text-gray-500">
                  <span>{progress === null ? "Indexing repository files…" : `${index.files_processed} of ${index.files_total} files processed`}</span>
                  <span>{index.chunks_indexed} of {index.chunks_total} chunks indexed</span>
                </div>
                {progress !== null && (
                  <div className="mt-2 h-1.5 overflow-hidden rounded-full bg-white/[0.06]" role="progressbar" aria-label="Repository indexing progress" aria-valuemin={0} aria-valuemax={100} aria-valuenow={progress}>
                    <div className="h-full rounded-full bg-violet-500 transition-[width] duration-300" style={{ width: `${progress}%` }} />
                  </div>
                )}
              </div>
            )}
            {index.error_message && <p className="mt-3 text-xs text-amber-200">{index.error_message}</p>}
            {index.failures.length > 0 && (
              <p className="mt-2 text-[11px] text-gray-500">Index warnings: {index.failures.join(", ")}</p>
            )}
            {canChat && (
              <p className="mt-2 flex items-center gap-1.5 text-[11px] text-emerald-300">
                <CheckCircle2 size={12} />
                {index.status === "partial" ? "Partial index is searchable; some files were skipped." : "Repository index is ready for search and chat."}
              </p>
            )}
            {index.status === "completed" && index.chunks_indexed === 0 && (
              <p className="mt-2 text-xs text-amber-200">No eligible source chunks were indexed. Review the repository files or retry indexing.</p>
            )}
          </div>
        )}
      </section>

      <section className="overflow-hidden rounded-xl border border-white/[0.08] bg-[#10101c]" aria-label="Repository chat">
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-white/[0.06] px-4 py-3 sm:px-5">
          <div className="flex items-center gap-2">
            <div className="flex h-8 w-8 items-center justify-center rounded-lg border border-cyan-400/20 bg-cyan-400/[0.06] text-cyan-300"><Bot size={16} /></div>
            <div>
              <div className="text-sm font-semibold text-white">Repository Chat</div>
              <div className="text-[10px] text-gray-500">{canChat ? `Evidence grounded · ${index?.repository}` : "Index this repository to start"}</div>
            </div>
          </div>
          <button
            type="button"
            onClick={() => { setMessages([]); setChatError(null); setSessionMessage("Conversation cleared from this page.") }}
            disabled={messages.length === 0 || pendingAction !== null}
            className="inline-flex items-center gap-1.5 rounded-lg border border-white/[0.08] px-2.5 py-1.5 text-[11px] text-gray-400 hover:border-white/15 hover:text-gray-200 disabled:opacity-40"
          >
            <Trash2 size={12} /> Clear conversation
          </button>
        </div>

        <div ref={scrollContainer} className="max-h-[460px] min-h-[240px] space-y-4 overflow-y-auto p-4 sm:p-5" aria-live="polite" aria-relevant="additions text">
          {messages.length === 0 && (
            <div className="flex min-h-[210px] flex-col items-center justify-center text-center">
              <div className="mb-3 flex h-11 w-11 items-center justify-center rounded-xl border border-violet-400/20 bg-violet-400/[0.06] text-violet-300"><Sparkles size={19} /></div>
              <p className="max-w-md text-sm text-gray-300">Ask a question about the indexed repository, or search for source evidence directly.</p>
              <p className="mt-1 text-xs text-gray-600">Each request is answered independently; chat history is kept only in this page.</p>
            </div>
          )}
          {messages.map(message => (
            <article key={message.id} className={`flex gap-3 ${message.role === "user" ? "flex-row-reverse" : ""}`}>
              <div className={`mt-0.5 flex h-7 w-7 shrink-0 items-center justify-center rounded-lg ${
                message.role === "user" ? "bg-violet-500/15 text-violet-300" : "bg-cyan-500/10 text-cyan-300"
              }`}>
                {message.role === "user" ? <UserRound size={14} /> : message.kind === "search" ? <Search size={14} /> : <Bot size={14} />}
              </div>
              <div className={`min-w-0 max-w-[88%] rounded-xl border px-3.5 py-3 sm:max-w-[82%] ${
                message.role === "user"
                  ? "border-violet-400/15 bg-violet-500/[0.08]"
                  : "border-white/[0.07] bg-[#151522]"
              }`}>
                {message.role === "user"
                  ? <p className="whitespace-pre-wrap text-sm leading-relaxed text-violet-50">{message.content}</p>
                  : <MarkdownMessage content={message.content} />}
                {message.model && <div className="mt-2 text-[10px] text-gray-600">Model: {message.model}</div>}
                {index && <SourceEvidence
                  repository={repository}
                  commitSha={index.commit_sha}
                  citations={message.citations ?? []}
                  evidence={message.evidence ?? []}
                />}
              </div>
            </article>
          ))}
          {pendingAction && (
            <div className="flex items-center gap-3 text-xs text-gray-400" role="status">
              <div className="flex h-7 w-7 items-center justify-center rounded-lg bg-cyan-500/10 text-cyan-300">
                <Loader2 size={14} className="animate-spin" />
              </div>
              {pendingAction === "search" ? "Searching indexed source evidence…" : "Reading repository evidence…"}
            </div>
          )}
          {chatError && (
            <div className="flex items-start gap-2 rounded-lg border border-red-400/20 bg-red-400/[0.04] p-3 text-xs text-red-200" role="alert">
              <AlertCircle size={14} className="mt-0.5 shrink-0" /> {chatError}
            </div>
          )}
          {sessionMessage && <div className="sr-only" role="status">{sessionMessage}</div>}
        </div>

        <div className="border-t border-white/[0.06] px-4 py-4 sm:px-5">
          <div className="mb-3 flex flex-wrap gap-2">
            {SUGGESTED_QUESTIONS.map(suggestion => (
              <button
                key={suggestion}
                type="button"
                disabled={!canChat || pendingAction !== null}
                onClick={() => { setQuestion(suggestion); setChatError(null) }}
                className="rounded-full border border-white/[0.08] bg-white/[0.02] px-3 py-1.5 text-left text-[10px] text-gray-400 transition-colors hover:border-violet-400/25 hover:text-violet-200 disabled:cursor-not-allowed disabled:opacity-40"
              >
                {suggestion}
              </button>
            ))}
          </div>
          <form onSubmit={handleSubmit} className="rounded-xl border border-white/[0.1] bg-[#0a0a11] p-2 focus-within:border-violet-400/30">
            <label htmlFor="repository-chat-question" className="sr-only">Ask a question about the repository</label>
            <textarea
              id="repository-chat-question"
              value={question}
              onChange={event => { setQuestion(event.target.value); setChatError(null); setSessionMessage("") }}
              onKeyDown={handleComposerKeyDown}
              disabled={!canChat || pendingAction !== null}
              rows={2}
              maxLength={4000}
              placeholder={canChat ? "Ask about the indexed source code…" : "Index the repository before asking questions…"}
              className="max-h-36 min-h-[52px] w-full resize-y bg-transparent px-2 py-1.5 text-sm text-gray-200 outline-none placeholder:text-gray-600 disabled:cursor-not-allowed"
            />
            <div className="flex flex-wrap items-center justify-between gap-2 border-t border-white/[0.05] px-1 pt-2">
              <span className="text-[10px] text-gray-600">Enter to ask · Shift+Enter for a new line</span>
              <div className="flex gap-2">
                <button
                  type="button"
                  onClick={() => void submitQuestion("search")}
                  disabled={!canChat || !question.trim() || pendingAction !== null}
                  className="btn-secondary inline-flex items-center gap-1.5 rounded-lg px-3 py-2 text-xs disabled:opacity-40"
                >
                  <Search size={13} /> Search code
                </button>
                <button
                  type="submit"
                  disabled={!canChat || !question.trim() || pendingAction !== null}
                  className="btn-primary inline-flex items-center gap-1.5 rounded-lg px-3 py-2 text-xs disabled:opacity-40"
                >
                  <Send size={13} /> Ask
                </button>
              </div>
            </div>
          </form>
        </div>
      </section>
    </div>
  )
}
