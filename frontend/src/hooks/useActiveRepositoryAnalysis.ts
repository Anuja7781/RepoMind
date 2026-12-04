import { useEffect, useState } from "react"
import type { RepositoryAnalysis } from "@/services/analysisApi"
import {
  ANALYSIS_CONTEXT_CHANGED_EVENT,
  getActiveStoredAnalysis,
} from "@/services/analysisSession"

export function getAnalysisContextKey(analysis: RepositoryAnalysis | null): string | null {
  if (!analysis?.analysis_id) return null
  const repository = `${analysis.owner}/${analysis.name}`.toLocaleLowerCase()
  const branch = analysis.coverage?.branch ?? analysis.default_branch
  const commit = analysis.coverage?.commit_id ?? ""
  return [analysis.analysis_id, repository, branch, commit].join("|")
}

export function useActiveRepositoryAnalysis(): RepositoryAnalysis | null {
  const [analysis, setAnalysis] = useState(getActiveStoredAnalysis)

  useEffect(() => {
    const refresh = () => {
      const active = getActiveStoredAnalysis()
      setAnalysis(current =>
        getAnalysisContextKey(current) === getAnalysisContextKey(active)
          ? current
          : active,
      )
    }

    window.addEventListener(ANALYSIS_CONTEXT_CHANGED_EVENT, refresh)
    window.addEventListener("storage", refresh)
    return () => {
      window.removeEventListener(ANALYSIS_CONTEXT_CHANGED_EVENT, refresh)
      window.removeEventListener("storage", refresh)
    }
  }, [])

  return analysis
}
