import { useState, useCallback, useRef, useEffect } from "react"
import { analyzeRepository, retrieveTransferredAnalysis, type RepositoryAnalysis } from "@/services/analysisApi"
import {
  beginAnalysisContext,
  clearAnalysisContext,
  getActiveAnalysisReference,
  getActiveStoredAnalysis,
  notifyAnalysisContextChanged,
  restoreActiveAnalysis,
  saveAnalysisContext,
} from "@/services/analysisSession"

export type AnalysisState = "idle" | "running" | "restoring" | "loading-transfer" | "complete" | "error"

const ANALYSIS_PHASES = [
  { id: "request", label: "Request submitted", description: "Waiting for the backend to return a repository analysis", duration: 0 },
  { id: "running", label: "Analysis running", description: "GitHub retrieval and supported analyzers are executing", duration: 0 },
  { id: "complete", label: "Response received", description: "Validating and preparing the returned result", duration: 0 },
] as const

export type AnalysisPhase = (typeof ANALYSIS_PHASES)[number]

export interface AnalysisResult {
  repository: RepositoryAnalysis
  completedAt: string
  persistenceWarning?: string | null
}

function getStoredAnalysisResult(repository: RepositoryAnalysis | null): AnalysisResult | null {
  if (!repository) return null
  return {
    repository,
    completedAt: repository.coverage?.analyzed_at
      ? new Date(repository.coverage.analyzed_at).toLocaleTimeString()
      : "previous session",
  }
}

export interface InitialAnalysisRequest {
  id: string
  repositoryUrl: string
}

export interface UseAnalysisReturn {
  state: AnalysisState
  phases: ReadonlyArray<AnalysisPhase>
  currentPhase: number
  phaseProgress: number
  result: AnalysisResult | null
  error: string | null
  persistenceWarning: string | null
  repoUrl: string
  setRepoUrl: (url: string) => void
  startAnalysis: (repositoryUrl?: string) => Promise<void>
  loadTransferredAnalysis: (resultId: string) => Promise<void>
  reset: () => void
}

let latestRequestId = 0
let activeRequestController: AbortController | null = null

function beginLatestRequest(): { id: number; controller: AbortController } {
  activeRequestController?.abort()
  const controller = new AbortController()
  const id = ++latestRequestId
  activeRequestController = controller
  return { id, controller }
}

function isLatestRequest(id: number, controller: AbortController): boolean {
  return id === latestRequestId && activeRequestController === controller
}

function invalidateRequest(controller: AbortController | null): void {
  if (controller && activeRequestController === controller) {
    controller.abort()
    activeRequestController = null
    latestRequestId += 1
  }
}

export function useAnalysis(
  initialRequest?: InitialAnalysisRequest | null,
  transferRequested = false,
  transferCanStart = false,
): UseAnalysisReturn {
  const storedRepository = initialRequest || transferRequested ? null : getActiveStoredAnalysis()
  const storedReference = initialRequest || transferRequested ? null : getActiveAnalysisReference()
  const [result, setResult] = useState<AnalysisResult | null>(() => getStoredAnalysisResult(storedRepository))
  const [repoUrl, setRepoUrl] = useState(
    initialRequest?.repositoryUrl
      ?? (storedRepository
        ? `https://github.com/${storedRepository.owner}/${storedRepository.name}`
        : storedReference?.normalized_repository_url
          ?? (storedReference?.owner && storedReference.name
            ? `https://github.com/${storedReference.owner}/${storedReference.name}`
            : "")),
  )
  const [state, setState] = useState<AnalysisState>(
    initialRequest
      ? "running"
      : transferCanStart
        ? "loading-transfer"
        : storedRepository
          ? "complete"
          : storedReference
            ? "restoring"
            : "idle",
  )
  const [currentPhase, setCurrentPhase] = useState(0)
  const [phaseProgress, setPhaseProgress] = useState(0)
  const [error, setError] = useState<string | null>(null)
  const [persistenceWarning, setPersistenceWarning] = useState<string | null>(null)
  const requestSequence = useRef(0)
  const requestController = useRef<AbortController | null>(null)
  const transferLoadsStarted = useRef(new Set<string>())
  const restorationStartedFor = useRef<string | null>(null)
  const mounted = useRef(false)

  useEffect(() => {
    mounted.current = true
    return () => {
      mounted.current = false
      const controller = requestController.current
      queueMicrotask(() => {
        if (!mounted.current && requestController.current === controller) {
          invalidateRequest(controller)
        }
      })
    }
  }, [])

  useEffect(() => {
    if (initialRequest || transferRequested || storedRepository || !storedReference) return
    if (restorationStartedFor.current === storedReference.analysis_id) return
    restorationStartedFor.current = storedReference.analysis_id
    const sequence = requestSequence.current
    setState("restoring")
    setError(null)
    void restoreActiveAnalysis()
      .then(repository => {
        if (
          !repository
          || sequence !== requestSequence.current
          || repository.analysis_id !== storedReference.analysis_id
        ) return
        setRepoUrl(`https://github.com/${repository.owner}/${repository.name}`)
        setResult({
          repository,
          completedAt: repository.coverage?.analyzed_at
            ? new Date(repository.coverage.analyzed_at).toLocaleTimeString()
            : "previous session",
        })
        setState("complete")
        notifyAnalysisContextChanged(repository.analysis_id)
      })
      .catch(restoreError => {
        if (sequence !== requestSequence.current) return
        setError(
          restoreError instanceof Error
            ? restoreError.message
            : "The saved repository analysis could not be restored. Run repository analysis again.",
        )
        setState("error")
      })
  }, [initialRequest, storedReference?.analysis_id, storedRepository, transferRequested])

  const startAnalysis = useCallback(async (requestedUrl = repoUrl) => {
    const sequence = ++requestSequence.current
    const { id: requestId, controller } = beginLatestRequest()
    requestController.current = controller
    setRepoUrl(requestedUrl)
    setError(null)
    setPersistenceWarning(null)
    setState("running")
    setCurrentPhase(0)
    setPhaseProgress(0)
    setResult(null)
    beginAnalysisContext(String(requestId))
    notifyAnalysisContextChanged(null)

    try {
      const [repository] = await Promise.all([
        analyzeRepository(requestedUrl, controller.signal),
        new Promise<void>(resolve => window.setTimeout(resolve, 650)),
      ])
      if (sequence !== requestSequence.current || !isLatestRequest(requestId, controller)) return
      const warning = saveAnalysisContext(repository)
      setPersistenceWarning(warning)
      setResult({
        repository,
        completedAt: new Date().toLocaleTimeString(),
        persistenceWarning: warning,
      })
      notifyAnalysisContextChanged(repository.analysis_id ?? null)
      setCurrentPhase(2)
      setState("complete")
    } catch (analysisError) {
      if (sequence !== requestSequence.current || !isLatestRequest(requestId, controller)) return
      setError(analysisError instanceof Error ? analysisError.message : 'Repository analysis failed.')
      setState("error")
    } finally {
      if (sequence === requestSequence.current) {
        requestController.current = null
        if (activeRequestController === controller) activeRequestController = null
      }
    }
  }, [repoUrl])

  const loadTransferredAnalysis = useCallback(async (resultId: string) => {
    if (transferLoadsStarted.current.has(resultId)) return
    const sequence = ++requestSequence.current
    const { id: requestId, controller } = beginLatestRequest()
    requestController.current = controller
    transferLoadsStarted.current.add(resultId)
    setError(null)
    setPersistenceWarning(null)
    setState("loading-transfer")
    setCurrentPhase(0)
    setPhaseProgress(0)
    setResult(null)
    beginAnalysisContext(String(requestId))
    notifyAnalysisContextChanged(null)

    try {
      const repository = await retrieveTransferredAnalysis(resultId, controller.signal)
      if (sequence !== requestSequence.current || !isLatestRequest(requestId, controller)) return
      setRepoUrl(`https://github.com/${repository.owner}/${repository.name}`)
      const warning = saveAnalysisContext(repository)
      setPersistenceWarning(warning)
      setResult({
        repository,
        completedAt: new Date().toLocaleTimeString(),
        persistenceWarning: warning,
      })
      notifyAnalysisContextChanged(repository.analysis_id ?? null)
      setCurrentPhase(2)
      setState("complete")
    } catch (transferError) {
      if (sequence !== requestSequence.current || !isLatestRequest(requestId, controller)) {
        transferLoadsStarted.current.delete(resultId)
        return
      }
      transferLoadsStarted.current.delete(resultId)
      setError(transferError instanceof Error ? transferError.message : "The transferred repository analysis could not be loaded.")
      setState("error")
    } finally {
      if (sequence === requestSequence.current) {
        requestController.current = null
        if (activeRequestController === controller) activeRequestController = null
      }
    }
  }, [])

  const reset = useCallback(() => {
    requestSequence.current += 1
    invalidateRequest(requestController.current)
    requestController.current = null
    setState("idle")
    setCurrentPhase(0)
    setPhaseProgress(0)
    setResult(null)
    setError(null)
    setPersistenceWarning(clearAnalysisContext())
    notifyAnalysisContextChanged(null)
  }, [])

  return {
    state,
    phases: ANALYSIS_PHASES,
    currentPhase,
    phaseProgress,
    result,
    error,
    persistenceWarning,
    repoUrl,
    setRepoUrl,
    startAnalysis,
    loadTransferredAnalysis,
    reset,
  }
}
