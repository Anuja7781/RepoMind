const ACCESS_KEY_STORAGE_KEY = "repomind.analysisAccessKey"
try {
  sessionStorage.removeItem(ACCESS_KEY_STORAGE_KEY)
} catch {
  // Session storage may be unavailable in a restricted browser context.
}

export function getStoredAnalysisAccessKey(): string {
  sessionStorage.removeItem(ACCESS_KEY_STORAGE_KEY)
  return ""
}

export function saveAnalysisAccessKey(accessKey: string): void {
  sessionStorage.removeItem(ACCESS_KEY_STORAGE_KEY)
}

export function getAnalysisAuthorizationHeader(): string {
  return ""
}
