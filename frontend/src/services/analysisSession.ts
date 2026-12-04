import {
  isRepositoryAnalysis,
  retrieveAnalysisSnapshot,
  type RepositoryAnalysis,
} from "./analysisApi"

const LEGACY_ANALYSIS_KEY = "repomind.currentRepositoryAnalysis"
const ACTIVE_ANALYSIS_ID_KEY = "repomind.activeAnalysisId"
const ACTIVE_ANALYSIS_REFERENCE_KEY = "repomind.activeAnalysisReference"
const LEGACY_ANALYSIS_HISTORY_PREFIX = "repomind.analysis."
export const ANALYSIS_CONTEXT_CHANGED_EVENT = "repomind-analysis-context-changed"

export interface ActiveAnalysisReference {
  analysis_id: string
  normalized_repository_url?: string
  owner?: string
  name?: string
  default_branch?: string
  branch?: string
  commit_id?: string | null
}

interface StoredAnalysisReference extends ActiveAnalysisReference {
  version: 1
  state: "active"
}

const analyses = new Map<string, RepositoryAnalysis>()
let activeAnalysisIdInMemory: string | null = null
let restorationInFlight: {
  analysisId: string
  promise: Promise<RepositoryAnalysis>
} | null = null

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value)
}

function parseAnalysis(raw: string | null): RepositoryAnalysis | null {
  if (!raw) return null
  let value: unknown
  try {
    value = JSON.parse(raw)
  } catch (error) {
    if (error instanceof SyntaxError) return null
    throw error
  }
  if (!isRecord(value) || !isRecord(value.coverage)) return null

  const analysisId = value.analysis_id
  const owner = value.owner
  const name = value.name
  const branch = value.default_branch
  const normalizedUrl = value.normalized_repository_url
  const coverageRepository = value.coverage.repository
  const coverageBranch = value.coverage.branch
  if (
    typeof analysisId !== "string"
    || !analysisId
    || typeof owner !== "string"
    || !owner
    || typeof name !== "string"
    || !name
    || typeof branch !== "string"
    || !branch
    || (normalizedUrl !== undefined && normalizedUrl !== null && typeof normalizedUrl !== "string")
    || (coverageRepository !== undefined && coverageRepository !== null && typeof coverageRepository !== "string")
    || (coverageBranch !== undefined && coverageBranch !== null && typeof coverageBranch !== "string")
  ) return null

  const repositoryPath = `${owner}/${name}`.toLocaleLowerCase()
  const expectedUrl = `https://github.com/${owner}/${name}`.toLocaleLowerCase()
  if (
    (typeof normalizedUrl === "string" && normalizedUrl.toLocaleLowerCase() !== expectedUrl)
    || (typeof coverageRepository === "string" && coverageRepository.toLocaleLowerCase() !== repositoryPath)
    || (typeof coverageBranch === "string" && coverageBranch !== branch)
  ) return null

  const legacyNormalizedValue = {
    ...value,
    normalized_repository_url: normalizedUrl ?? `https://github.com/${owner}/${name}`,
  }
  return isRepositoryAnalysis(legacyNormalizedValue)
    ? legacyNormalizedValue
    : null
}

function parseReference(raw: string | null): ActiveAnalysisReference | null {
  if (!raw) return null
  let value: unknown
  try {
    value = JSON.parse(raw)
  } catch (error) {
    if (error instanceof SyntaxError) return null
    throw error
  }
  if (!isRecord(value) || value.version !== 1 || value.state !== "active") return null
  if (typeof value.analysis_id !== "string" || !value.analysis_id) return null

  const optionalStrings = [
    "normalized_repository_url",
    "owner",
    "name",
    "default_branch",
    "branch",
  ] as const
  if (optionalStrings.some(key => value[key] !== undefined && typeof value[key] !== "string")) {
    return null
  }
  if (value.commit_id !== undefined && value.commit_id !== null && typeof value.commit_id !== "string") {
    return null
  }
  return {
    analysis_id: value.analysis_id,
    normalized_repository_url: value.normalized_repository_url as string | undefined,
    owner: value.owner as string | undefined,
    name: value.name as string | undefined,
    default_branch: value.default_branch as string | undefined,
    branch: value.branch as string | undefined,
    commit_id: value.commit_id as string | null | undefined,
  }
}

function referenceForAnalysis(repository: RepositoryAnalysis): StoredAnalysisReference {
  return {
    version: 1,
    state: "active",
    analysis_id: repository.analysis_id ?? "",
    normalized_repository_url: repository.normalized_repository_url ?? "",
    owner: repository.owner,
    name: repository.name,
    default_branch: repository.default_branch,
    branch: repository.coverage?.branch || repository.default_branch,
    commit_id: repository.coverage?.commit_id ?? null,
  }
}

function matchesReference(
  repository: RepositoryAnalysis,
  reference: ActiveAnalysisReference,
): boolean {
  if (repository.analysis_id !== reference.analysis_id) return false
  if (
    reference.normalized_repository_url
    && repository.normalized_repository_url?.toLocaleLowerCase()
      !== reference.normalized_repository_url.toLocaleLowerCase()
  ) return false
  if (reference.owner && repository.owner.toLocaleLowerCase() !== reference.owner.toLocaleLowerCase()) {
    return false
  }
  if (reference.name && repository.name.toLocaleLowerCase() !== reference.name.toLocaleLowerCase()) {
    return false
  }
  if (reference.default_branch && repository.default_branch !== reference.default_branch) return false
  if (
    reference.branch
    && (repository.coverage?.branch || repository.default_branch) !== reference.branch
  ) return false
  if (
    reference.commit_id !== undefined
    && (repository.coverage?.commit_id ?? null) !== reference.commit_id
  ) return false
  return true
}

function rememberAnalysis(repository: RepositoryAnalysis): void {
  const analysisId = repository.analysis_id
  if (!analysisId) return
  analyses.delete(analysisId)
  analyses.set(analysisId, repository)
  while (analyses.size > 8) {
    const oldestId = analyses.keys().next().value
    if (oldestId === undefined) break
    analyses.delete(oldestId)
  }
}

function activeAnalysisId(): string | null {
  const reference = parseReference(sessionStorage.getItem(ACTIVE_ANALYSIS_REFERENCE_KEY))
  if (reference) return reference.analysis_id

  const legacyId = sessionStorage.getItem(ACTIVE_ANALYSIS_ID_KEY)
  if (legacyId && !legacyId.startsWith("pending:")) return legacyId
  return activeAnalysisIdInMemory
}

export function getActiveAnalysisReference(): ActiveAnalysisReference | null {
  const reference = parseReference(sessionStorage.getItem(ACTIVE_ANALYSIS_REFERENCE_KEY))
  if (reference) return reference

  const activeId = activeAnalysisId()
  if (!activeId) return null
  const legacy = parseAnalysis(
    sessionStorage.getItem(`${LEGACY_ANALYSIS_HISTORY_PREFIX}${activeId}`),
  ) ?? parseAnalysis(sessionStorage.getItem(LEGACY_ANALYSIS_KEY))
  if (legacy?.analysis_id === activeId) return referenceForAnalysis(legacy)
  return { analysis_id: activeId }
}

export function hasActiveAnalysisReference(): boolean {
  return getActiveAnalysisReference() !== null
}

export function getActiveStoredAnalysis(): RepositoryAnalysis | null {
  const activeId = activeAnalysisId()
  if (!activeId) return null
  const cached = analyses.get(activeId)
  if (cached) return cached

  const legacy = parseAnalysis(
    sessionStorage.getItem(`${LEGACY_ANALYSIS_HISTORY_PREFIX}${activeId}`),
  ) ?? parseAnalysis(sessionStorage.getItem(LEGACY_ANALYSIS_KEY))
  return legacy?.analysis_id === activeId ? legacy : null
}

export function restoreActiveAnalysis(): Promise<RepositoryAnalysis | null> {
  const reference = getActiveAnalysisReference()
  if (!reference) return Promise.resolve(null)

  const cached = analyses.get(reference.analysis_id)
  if (cached && matchesReference(cached, reference)) return Promise.resolve(cached)

  if (restorationInFlight?.analysisId === reference.analysis_id) {
    return restorationInFlight.promise
  }

  let promise: Promise<RepositoryAnalysis>
  promise = retrieveAnalysisSnapshot(reference.analysis_id)
    .then(repository => {
      const currentReference = getActiveAnalysisReference()
      if (
        !currentReference
        || currentReference.analysis_id !== reference.analysis_id
        || !matchesReference(repository, reference)
      ) {
        throw new Error("The saved analysis no longer matches the active repository, branch, and commit.")
      }
      rememberAnalysis(repository)
      notifyAnalysisContextChanged(repository.analysis_id ?? null)
      return repository
    })
    .finally(() => {
      if (restorationInFlight?.promise === promise) restorationInFlight = null
    })
  restorationInFlight = { analysisId: reference.analysis_id, promise }
  return promise
}

function cleanupLegacyAnalysisPayloads(): string[] {
  const failures: string[] = []
  try {
    for (let index = sessionStorage.length - 1; index >= 0; index -= 1) {
      const key = sessionStorage.key(index)
      if (
        key === LEGACY_ANALYSIS_KEY
        || key?.startsWith(LEGACY_ANALYSIS_HISTORY_PREFIX)
      ) {
        try {
          sessionStorage.removeItem(key)
        } catch (error) {
          failures.push(describeStorageError(error))
        }
      }
    }
  } catch (error) {
    failures.push(describeStorageError(error))
  }
  return failures
}

function describeStorageError(error: unknown): string {
  if (error instanceof Error) return `${error.name}: ${error.message}`
  return String(error)
}

export function beginAnalysisContext(requestId: string): string | null {
  analyses.clear()
  activeAnalysisIdInMemory = null
  cleanupLegacyAnalysisPayloads()
  try {
    sessionStorage.removeItem(ACTIVE_ANALYSIS_REFERENCE_KEY)
    sessionStorage.removeItem(ACTIVE_ANALYSIS_ID_KEY)
    sessionStorage.setItem(ACTIVE_ANALYSIS_ID_KEY, `pending:${requestId}`)
    return null
  } catch (error) {
    return `Browser storage could not mark the new analysis as active (${describeStorageError(error)}).`
  }
}

export function clearAnalysisContext(): string | null {
  analyses.clear()
  activeAnalysisIdInMemory = null
  try {
    sessionStorage.removeItem(ACTIVE_ANALYSIS_REFERENCE_KEY)
    sessionStorage.setItem(ACTIVE_ANALYSIS_ID_KEY, "")
    return null
  } catch (error) {
    return `Browser storage could not clear the active analysis reference (${describeStorageError(error)}).`
  }
}

export function saveAnalysisContext(repository: RepositoryAnalysis): string | null {
  const analysisId = repository.analysis_id
  if (!analysisId) return "The analysis response did not contain an analysis ID."

  rememberAnalysis(repository)
  activeAnalysisIdInMemory = analysisId
  const cleanupFailures = cleanupLegacyAnalysisPayloads()
  const reference = referenceForAnalysis(repository)
  try {
    sessionStorage.setItem(ACTIVE_ANALYSIS_REFERENCE_KEY, JSON.stringify(reference))
    sessionStorage.setItem(ACTIVE_ANALYSIS_ID_KEY, analysisId)
    return cleanupFailures.length > 0
      ? `Analysis completed; some old browser-storage entries could not be removed (${cleanupFailures.join("; ")}).`
      : null
  } catch (error) {
    const detail = describeStorageError(error)
    try {
      sessionStorage.setItem(ACTIVE_ANALYSIS_ID_KEY, analysisId)
      return cleanupFailures.length > 0
        ? `Analysis completed; some old browser-storage entries could not be removed (${cleanupFailures.join("; ")}).`
        : null
    } catch (fallbackError) {
      return `Analysis completed and is available in this page, but browser storage could not save its restore reference (${detail}; fallback: ${describeStorageError(fallbackError)}).`
    }
  }
}

export function notifyAnalysisContextChanged(analysisId: string | null): void {
  window.dispatchEvent(new CustomEvent(ANALYSIS_CONTEXT_CHANGED_EVENT, {
    detail: { analysisId },
  }))
}
