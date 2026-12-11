import { useCallback, useEffect, useState } from "react"
import Nav from "@/components/sections/Nav"
import Hero from "@/components/sections/Hero"
import RepositoryAnalyzer from "@/components/RepositoryAnalyzer"
import Features from "@/components/sections/Features"
import HowItWorks from "@/components/sections/HowItWorks"
import UseCases from "@/components/sections/UseCases"
import Research from "@/components/sections/Research"
import FinalCTA from "@/components/sections/FinalCTA"
import Footer from "@/components/sections/Footer"
import ImpactAnalysis from "@/components/features/ImpactAnalysis"
import ArchitectureDrift from "@/components/features/ArchitectureDrift"
import { GitBranch, Zap, GitMerge, Home, Eye, EyeOff, LogOut, History, Radar, Bell } from "lucide-react"
import {
  getActiveAnalysisReference,
  getActiveStoredAnalysis,
  notifyAnalysisContextChanged,
  restoreActiveAnalysis,
} from "@/services/analysisSession"
import type { InitialAnalysisRequest } from "@/hooks/useAnalysis"
import AnalysisHistory from "@/components/dashboard/AnalysisHistory"
import RepositoryMonitoring from "@/components/dashboard/RepositoryMonitoring"
import NotificationsPanel from "@/components/dashboard/NotificationsPanel"
import {
  loginUser,
  logoutUser,
  registerUser,
  restoreSession,
  loadAnalysisHistory,
  loadPersistedRepositories,
  type AuthUser,
  type PersistedAnalysisRun,
  type PersistedRepository,
} from "@/services/userApi"

type Page = "home" | "analyze" | "impact" | "drift" | "history" | "monitoring" | "notifications"

function AuthPage({ onAuthenticated }: { onAuthenticated: (user: AuthUser) => void }) {
  const [mode, setMode] = useState<"login" | "register">("login")
  const [fullName, setFullName] = useState("")
  const [email, setEmail] = useState("")
  const [password, setPassword] = useState("")
  const [confirmPassword, setConfirmPassword] = useState("")
  const [showPassword, setShowPassword] = useState(false)
  const [submitting, setSubmitting] = useState(false)
  const [error, setError] = useState("")

  const validate = () => {
    if (!email.trim() || !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email.trim())) return "Enter a valid email address."
    if (!password) return "Enter your password."
    if (mode === "register") {
      if (fullName.trim().length < 2) return "Enter your full name."
      if (password.length < 12) return "Password must be at least 12 characters."
      if (!/[A-Z]/.test(password) || !/[a-z]/.test(password) || !/[0-9]/.test(password) || !/[^\w\s]/.test(password)) {
        return "Use uppercase, lowercase, a number, and a symbol."
      }
      if (password !== confirmPassword) return "Passwords do not match."
    }
    return ""
  }

  const submit = async () => {
    const validationError = validate()
    if (validationError) {
      setError(validationError)
      return
    }
    setError("")
    setSubmitting(true)
    try {
      const user = mode === "register"
        ? await registerUser(fullName, email, password, confirmPassword)
        : await loginUser(email, password)
      onAuthenticated(user)
    } catch (submitError) {
      setError(submitError instanceof Error ? submitError.message : "The request could not be completed.")
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <main className="min-h-screen px-5 py-10 flex items-center justify-center" style={{ background: "radial-gradient(circle at 50% 20%, rgba(91,80,240,0.12), transparent 38%), #0d0d18" }}>
      <div className="w-full max-w-md">
        <div className="mb-8 text-center">
          <div className="font-black text-white text-xl">RepoMind <span className="text-violet-400">AI</span></div>
          <div className="mt-2 text-xs font-mono uppercase tracking-[0.24em] text-gray-500">Account access</div>
        </div>
        <section className="rounded-2xl border border-violet-500/15 bg-[#12121f] p-7 shadow-2xl shadow-violet-950/20">
          <h1 className="text-2xl font-black text-white">{mode === "login" ? "Welcome back" : "Create your account"}</h1>
          <p className="mt-2 text-sm text-gray-500">
            {mode === "login" ? "Sign in to access your repositories and analysis history." : "Start organizing repository intelligence securely."}
          </p>
          <div className="mt-6 space-y-4">
            {mode === "register" && (
              <label className="block">
                <span className="mb-2 block text-xs font-medium text-gray-400">Full name</span>
                <input value={fullName} onChange={event => setFullName(event.target.value)} autoComplete="name" placeholder="Ada Lovelace"
                  className="w-full rounded-lg border border-white/[0.08] bg-[#0a0a0f] px-4 py-3 text-sm text-white outline-none focus:border-violet-500/50" />
              </label>
            )}
            <label className="block">
              <span className="mb-2 block text-xs font-medium text-gray-400">Email address</span>
              <input type="email" value={email} onChange={event => setEmail(event.target.value)} autoComplete="email" placeholder="you@company.com"
                className="w-full rounded-lg border border-white/[0.08] bg-[#0a0a0f] px-4 py-3 text-sm text-white outline-none focus:border-violet-500/50" />
            </label>
            <label className="block">
              <span className="mb-2 block text-xs font-medium text-gray-400">Password</span>
              <div className="relative">
                <input type={showPassword ? "text" : "password"} value={password} onChange={event => setPassword(event.target.value)} autoComplete={mode === "login" ? "current-password" : "new-password"} placeholder="••••••••••••"
                  onKeyDown={event => event.key === "Enter" && submit()}
                  className="w-full rounded-lg border border-white/[0.08] bg-[#0a0a0f] px-4 py-3 pr-11 text-sm text-white outline-none focus:border-violet-500/50" />
                <button type="button" onClick={() => setShowPassword(value => !value)} aria-label={showPassword ? "Hide password" : "Show password"}
                  className="absolute right-3 top-1/2 -translate-y-1/2 text-gray-500 hover:text-gray-300">
                  {showPassword ? <EyeOff size={16} /> : <Eye size={16} />}
                </button>
              </div>
            </label>
            {mode === "register" && (
              <label className="block">
                <span className="mb-2 block text-xs font-medium text-gray-400">Confirm password</span>
                <input type={showPassword ? "text" : "password"} value={confirmPassword} onChange={event => setConfirmPassword(event.target.value)} autoComplete="new-password" placeholder="••••••••••••"
                  className="w-full rounded-lg border border-white/[0.08] bg-[#0a0a0f] px-4 py-3 text-sm text-white outline-none focus:border-violet-500/50" />
              </label>
            )}
            {mode === "register" && (
              <p className="text-xs leading-relaxed text-gray-600">Use 12+ characters with uppercase, lowercase, a number, and a symbol.</p>
            )}
            {error && <div role="alert" className="rounded-lg border border-red-500/20 bg-red-500/[0.06] px-3 py-2 text-xs text-red-300">{error}</div>}
            <button disabled={submitting} onClick={submit}
              className="btn-primary w-full rounded-lg px-4 py-3 text-sm font-semibold text-white disabled:cursor-not-allowed disabled:opacity-50">
              {submitting ? (mode === "login" ? "Signing in..." : "Creating account...") : (mode === "login" ? "Sign in" : "Create account")}
            </button>
          </div>
          <button onClick={() => { setMode(mode === "login" ? "register" : "login"); setError("") }}
            className="mt-5 w-full text-center text-xs text-gray-400 hover:text-violet-300">
            {mode === "login" ? "New to RepoMind? Create an account" : "Already have an account? Sign in"}
          </button>
        </section>
      </div>
    </main>
  )
}

// ─── Problem section ──────────────────────────────────────────────────────────
function Problem() {
  const problems = [
    { icon: "⬡", title: "Complex Codebases", desc: "Thousands of files and modules make repositories difficult to understand without spending weeks on them." },
    { icon: "◻", title: "Missing Documentation", desc: "Documentation is often incomplete, outdated, or disconnected from the actual code that matters." },
    { icon: "⬟", title: "Hidden Dependencies", desc: "Important relationships between modules and functions are impossible to discover by reading files." },
    { icon: "◈", title: "Too Many Tools", desc: "Developers need multiple separate tools to understand architecture, quality, security, and technical debt." },
  ]
  return (
    <section className="py-24 relative overflow-hidden" style={{ background: "#0d0d18" }}>
      <div className="max-w-7xl mx-auto px-6">
        <div className="text-center mb-14">
          <div className="section-label mb-4">The Problem</div>
          <h2 className="font-black text-white" style={{ fontSize: "clamp(1.8rem,4vw,3rem)" }}>
            Repositories Were Never Meant to<br /><span className="text-gradient">Be Understood Manually.</span>
          </h2>
        </div>
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4 mb-10">
          {problems.map(p => (
            <div key={p.title} className="card-hover rounded-xl p-6 bg-[#12121f]">
              <div className="text-violet-400 text-2xl mb-4 font-mono">{p.icon}</div>
              <h3 className="font-semibold text-white mb-2 text-sm">{p.title}</h3>
              <p className="text-gray-500 text-xs leading-relaxed">{p.desc}</p>
            </div>
          ))}
        </div>
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
          <div className="rounded-xl p-7 bg-[#12121f] border border-red-900/20">
            <div className="flex items-center gap-2 mb-5">
              <span className="w-2 h-2 rounded-full bg-red-500 animate-pulse-soft" />
              <span className="font-mono text-xs text-red-400 uppercase tracking-widest">Without RepoMind</span>
            </div>
            {["1000+ Files to navigate","Multiple separate tools","Outdated documentation","Hidden dependencies","Manual architecture mapping","Hours of onboarding"].map((item, i) => (
              <div key={i} className="flex items-center gap-3 py-1.5">
                <span className="font-mono text-xs text-red-500/50">✕</span>
                <span className="text-sm text-gray-500">{item}</span>
              </div>
            ))}
          </div>
          <div className="rounded-xl p-7 bg-[#12121f] border border-violet-900/25">
            <div className="flex items-center gap-2 mb-5">
              <span className="w-2 h-2 rounded-full bg-violet-400 animate-pulse-soft" />
              <span className="font-mono text-xs text-violet-400 uppercase tracking-widest">With RepoMind</span>
            </div>
            {["One repository, one intelligence layer","Instant structural insights","Auto-generated documentation","Visual dependency graph","Recovered architecture in minutes","Minutes to understand any repo"].map((item, i) => (
              <div key={i} className="flex items-center gap-3 py-1.5">
                <span className="text-xs text-violet-400/60">→</span>
                <span className="text-sm text-gray-300">{item}</span>
              </div>
            ))}
          </div>
        </div>
      </div>
    </section>
  )
}

// ─── Architecture section ─────────────────────────────────────────────────────
function ArchSection() {
  const layers = [
    { title: "User Layer",         items: ["GitHub","Chrome Extension"],                                                                                color: "#818cf8", icon: "⬡" },
    { title: "Backend Layer",      items: ["FastAPI Backend","REST API"],                                                                               color: "#7c3aed", icon: "◈" },
    { title: "Intelligence Layer", items: ["AST Parser","Dependency Analyzer","Metrics Extractor","Security Analyzer","Bug Prediction","Doc Generator"], color: "#06b6d4", icon: "⬟" },
    { title: "AI Layer",           items: ["Optional AI Reasoning","Provider Status"],                                                               color: "#a78bfa", icon: "◈" },
    { title: "Knowledge Layer",    items: ["Knowledge Graph","Entity Relationships"],                                                               color: "#34d399", icon: "⬡" },
    { title: "Insight Layer",      items: ["Dashboard","Reports","Graphs","AI Chat"],                                                                   color: "#f472b6", icon: "⬟" },
  ]
  return (
    <section id="architecture" className="py-24 relative grid-bg">
      <div className="max-w-7xl mx-auto px-6">
        <div className="text-center mb-16">
          <div className="section-label mb-4">Technical Architecture</div>
          <h2 className="font-black text-white" style={{ fontSize: "clamp(1.8rem,4vw,3rem)" }}>
            Built for <span className="text-gradient">Repository-Level Intelligence</span>
          </h2>
        </div>
        <div className="flex flex-col items-center gap-0">
          {layers.map((layer, i) => (
            <div key={layer.title} className="w-full max-w-2xl">
              <div className="card-hover rounded-xl px-6 py-4 bg-[#12121f] flex items-center gap-4">
                <div className="w-8 h-8 rounded-lg flex items-center justify-center shrink-0"
                  style={{ background: `${layer.color}15`, border: `1px solid ${layer.color}25` }}>
                  <span className="font-mono text-xs" style={{ color: layer.color }}>{layer.icon}</span>
                </div>
                <div className="flex-1">
                  <div className="font-mono text-xs mb-1.5 font-semibold" style={{ color: layer.color }}>{layer.title}</div>
                  <div className="flex flex-wrap gap-1.5">
                    {layer.items.map(item => (
                      <span key={item} className="text-xs px-2 py-0.5 rounded-md border text-gray-400"
                        style={{ borderColor: `${layer.color}18`, backgroundColor: `${layer.color}07` }}>
                        {item}
                      </span>
                    ))}
                  </div>
                </div>
              </div>
              {i < layers.length - 1 && (
                <div className="flex justify-center my-1.5">
                  <div className="flex flex-col items-center gap-0.5">
                    <div className="w-px h-3" style={{ background: `linear-gradient(to bottom, ${layer.color}50, ${layers[i+1].color}50)` }} />
                    <svg viewBox="0 0 10 7" width="10" height="7">
                      <polygon points="0,0 5,7 10,0" fill={layers[i+1].color} opacity="0.4" />
                    </svg>
                  </div>
                </div>
              )}
            </div>
          ))}
        </div>
      </div>
    </section>
  )
}

// ─── Feature launcher cards ────────────────────────────────────────────────────
const FEATURE_PAGES: { key: Page; label: string; icon: React.ReactNode; desc: string; color: string }[] = [
  { key: "analyze",  label: "Repository Analyzer",     icon: <GitBranch size={15} />,  desc: "Analyze a GitHub repository using source, graph and static-analysis evidence", color: "#818cf8" },
  { key: "impact",   label: "Change Impact Analysis",  icon: <Zap size={15} />,        desc: "Predict the blast radius of any code change before it happens", color: "#06b6d4" },
  { key: "drift",    label: "Architecture Drift",      icon: <GitMerge size={15} />,   desc: "Compare documented architecture vs. actual implementation", color: "#fbbf24" },
]

function FeatureLauncher({
  onNavigate,
  repositorySelected,
  repositories,
  history,
  onRepository,
}: {
  onNavigate: (p: Page) => void
  repositorySelected: boolean
  repositories: PersistedRepository[]
  history: PersistedAnalysisRun[]
  onRepository: (url: string) => void
}) {
  return (
    <section className="py-24 relative" style={{ background: "#0d0d18" }}>
      <div className="absolute inset-0 pointer-events-none"
        style={{ background: "radial-gradient(ellipse at 50% 0%, rgba(91,80,240,0.06) 0%, transparent 60%)" }} />
      <div className="max-w-7xl mx-auto px-6 relative z-10">
        <div className="text-center mb-12">
          <div className="section-label mb-4">Implemented Tools</div>
          <h2 className="font-black text-white mb-3" style={{ fontSize: "clamp(1.8rem,4vw,3rem)" }}>
            Try <span className="text-gradient">RepoMind AI</span> Live
          </h2>
          <p className="text-gray-500 max-w-lg mx-auto text-sm leading-relaxed">
            Repository analysis, architecture drift and impact analysis use protected backend results.
          </p>
        </div>
        {(repositories.length > 0 || history.length > 0) && (
          <div className="mb-6 grid grid-cols-1 gap-4 lg:grid-cols-2">
            {repositories.length > 0 && (
              <div className="rounded-xl border border-white/[0.08] bg-[#12121f] p-5">
                <div className="mb-3 text-xs font-mono uppercase tracking-widest text-violet-300">Saved repositories</div>
                <div className="space-y-2">
                  {repositories.slice(0, 5).map(repository => (
                    <button key={repository.id} onClick={() => onRepository(repository.normalized_url)}
                      className="flex w-full items-center justify-between rounded-lg border border-white/[0.06] bg-white/[0.02] px-3 py-2 text-left hover:border-violet-500/30">
                      <span className="text-xs text-gray-300">{repository.full_name}</span>
                      <span className="text-[10px] text-gray-600">{repository.default_branch || "default"}</span>
                    </button>
                  ))}
                </div>
              </div>
            )}
            {history.length > 0 && (
              <div className="rounded-xl border border-white/[0.08] bg-[#12121f] p-5">
                <div className="mb-3 text-xs font-mono uppercase tracking-widest text-cyan-300">Analysis history</div>
                <div className="space-y-2">
                  {history.slice(0, 5).map(run => (
                    <div key={run.id} className="flex items-center justify-between rounded-lg border border-white/[0.06] bg-white/[0.02] px-3 py-2">
                      <span className="truncate text-xs text-gray-300">{run.analysis_id || "Analysis run"}</span>
                      <span className={`text-[10px] ${run.status === "completed" ? "text-emerald-400" : run.status === "failed" ? "text-red-400" : "text-yellow-400"}`}>{run.status}</span>
                    </div>
                  ))}
                </div>
              </div>
            )}
          </div>
        )}
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4">
          {FEATURE_PAGES.filter(p => p.key === "analyze" || repositorySelected).map(p => (
            <button key={p.key} onClick={() => onNavigate(p.key)}
              className="card-hover rounded-xl p-5 text-left group relative overflow-hidden">
              <div className="absolute inset-0 opacity-0 group-hover:opacity-100 transition-opacity duration-300"
                style={{ background: `radial-gradient(circle at 30% 30%, ${p.color}08, transparent 70%)` }} />
              <div className="w-10 h-10 rounded-xl flex items-center justify-center mb-3 transition-all group-hover:scale-110"
                style={{ background: `${p.color}15`, border: `1px solid ${p.color}25`, color: p.color }}>
                {p.icon}
              </div>
              <div className="font-semibold text-white text-sm mb-1.5">{p.label}</div>
              <div className="text-xs text-gray-500 leading-relaxed mb-3">{p.desc}</div>
              <div className="text-xs font-mono font-semibold group-hover:underline" style={{ color: p.color }}>
                Launch →
              </div>
            </button>
          ))}
        </div>
      </div>
    </section>
  )
}

function RepositoryContextRequired() {
  return (
    <div className="max-w-5xl mx-auto px-6 py-16">
      <div className="rounded-xl border border-white/[0.08] bg-[#12121f] p-8 text-center">
        <div className="text-sm font-semibold text-white">Repository analysis required</div>
        <p className="mt-2 text-xs text-gray-500">Run an analysis before opening repository-specific results.</p>
      </div>
    </div>
  )
}

// ─── Feature nav bar ──────────────────────────────────────────────────────────
function FeatureNav({ current, onChange, repositorySelected }: { current: Page; onChange: (p: Page) => void; repositorySelected: boolean }) {
  return (
    <div className="sticky top-0 z-30" style={{ background: "rgba(10,10,15,0.96)", borderBottom: "1px solid #1e1e35", backdropFilter: "blur(16px)" }}>
      <div className="max-w-7xl mx-auto px-4 flex items-center gap-0.5 overflow-x-auto py-0" style={{ scrollbarWidth: "none" }}>
        <button onClick={() => onChange("home")}
          className={`flex items-center gap-1.5 px-3 py-3.5 text-xs font-medium whitespace-nowrap border-b-2 transition-colors ${current === "home" ? "border-violet-500 text-violet-400" : "border-transparent text-gray-500 hover:text-gray-300"}`}>
          <Home size={12} />Home
        </button>
        <div className="w-px h-4 bg-[#1e1e35] mx-1 shrink-0" />
        {FEATURE_PAGES.map(p => (
          <button key={p.key} onClick={() => onChange(p.key)}
            className={`flex items-center gap-1.5 px-3 py-3.5 text-xs font-medium whitespace-nowrap border-b-2 transition-all ${current === p.key ? "border-violet-500 text-violet-400" : "border-transparent text-gray-500 hover:text-gray-300"}`}>
            <span style={{ color: current === p.key ? undefined : p.color }}>{p.icon}</span>
            {p.label}
          </button>
        ))}
        {([
          { key: "history", label: "Analysis History", icon: <History size={12} /> },
          { key: "monitoring", label: "Monitoring", icon: <Radar size={12} /> },
          { key: "notifications", label: "Notifications", icon: <Bell size={12} /> },
        ] as const).map(p => (
          <button key={p.key} onClick={() => onChange(p.key)}
            className={`flex items-center gap-1.5 px-3 py-3.5 text-xs font-medium whitespace-nowrap border-b-2 transition-all ${current === p.key ? "border-violet-500 text-violet-400" : "border-transparent text-gray-500 hover:text-gray-300"}`}>
            {p.icon}{p.label}
          </button>
        ))}
      </div>
    </div>
  )
}

// ─── App ──────────────────────────────────────────────────────────────────────
export default function App() {
  const [currentUser, setCurrentUser] = useState<AuthUser | null>(null)
  const [identityReady, setIdentityReady] = useState(false)
  const [persistedRepositories, setPersistedRepositories] = useState<PersistedRepository[]>([])
  const [analysisHistory, setAnalysisHistory] = useState<PersistedAnalysisRun[]>([])
  const [repositorySelected, setRepositorySelected] = useState(
    () => getActiveAnalysisReference() !== null || getActiveStoredAnalysis() !== null,
  )
  const [transferRequest] = useState(() => {
    const params = new URLSearchParams(window.location.search)
    return {
      requested: params.has("analysisResult"),
      resultId: params.get("analysisResult"),
    }
  })
  const [page, setPage] = useState<Page>(() => transferRequest.requested ? "analyze" : "home")
  const [initialAnalysisRequest, setInitialAnalysisRequest] = useState<InitialAnalysisRequest | null>(null)

  useEffect(() => {
    const restore = async () => {
      try {
        const user = await restoreSession()
        setCurrentUser(user)
      } catch {
        setCurrentUser(null)
      } finally {
        setIdentityReady(true)
      }
    }
    void restore()
  }, [])

  useEffect(() => {
    if (!currentUser) {
      setPersistedRepositories([])
      setAnalysisHistory([])
      return
    }
    void Promise.all([
      loadPersistedRepositories(),
      loadAnalysisHistory(),
    ]).then(([repositories, history]) => {
      setPersistedRepositories(repositories)
      setAnalysisHistory(history)
    }).catch(() => {
      setPersistedRepositories([])
      setAnalysisHistory([])
    })
  }, [currentUser])

  useEffect(() => {
    if (!transferRequest.requested) return
    const currentUrl = new URL(window.location.href)
    currentUrl.searchParams.delete("analysisResult")
    window.history.replaceState(window.history.state, "", `${currentUrl.pathname}${currentUrl.search}${currentUrl.hash}`)
  }, [transferRequest])

  useEffect(() => {
    const syncContext = (event?: Event) => {
      const requestedId = (event as CustomEvent<{ analysisId?: string | null }> | undefined)?.detail?.analysisId
      if (requestedId === null) {
        setRepositorySelected(false)
        return
      }
      if (requestedId) {
        const reference = getActiveAnalysisReference()
        const active = getActiveStoredAnalysis()
        setRepositorySelected(
          reference
            ? reference.analysis_id === requestedId
            : !active || active.analysis_id === requestedId,
        )
        return
      }
      const active = getActiveStoredAnalysis()
      setRepositorySelected(getActiveAnalysisReference() !== null || active !== null)
    }
    window.addEventListener("repomind-analysis-context-changed", syncContext)
    syncContext()
    return () => window.removeEventListener("repomind-analysis-context-changed", syncContext)
  }, [])

  useEffect(() => {
    if (transferRequest.requested || getActiveStoredAnalysis()) return
    let active = true
    void restoreActiveAnalysis()
      .then(repository => {
        if (active) setRepositorySelected(repository !== null)
      })
      .catch(() => {
        if (active) setRepositorySelected(getActiveAnalysisReference() !== null)
      })
    return () => {
      active = false
    }
  }, [transferRequest.requested])

  const goAnalyze = (url?: string) => {
    if (url) {
      const id = crypto.randomUUID()
      setInitialAnalysisRequest({ id, repositoryUrl: url })
      setRepositorySelected(false)
      notifyAnalysisContextChanged(null)
    }
    setPage("analyze")
  }
  const consumeInitialAnalysisRequest = useCallback((id: string) => {
    setInitialAnalysisRequest(current => current?.id === id ? null : current)
  }, [])

  if (!identityReady) {
    return (
      <div className="fixed inset-0 flex items-center justify-center bg-[#0d0d18] text-sm text-gray-500">
        Restoring account session...
      </div>
    )
  }

  if (identityReady && !currentUser) {
    return <AuthPage onAuthenticated={setCurrentUser} />
  }

  const logout = async () => {
    try {
      await logoutUser()
    } finally {
      setCurrentUser(null)
      setPersistedRepositories([])
      setAnalysisHistory([])
    }
  }

  if (page !== "home") {
    return (
      <div className="min-h-screen overflow-x-hidden" style={{ background: "#0d0d18", color: "#e2e8f0" }}>
        {currentUser && (
          <div className="fixed right-4 top-[72px] z-[70] flex items-center gap-2 rounded-lg border border-white/[0.08] bg-[#12121f]/95 px-3 py-2 shadow-xl">
            <span className="text-xs text-gray-300">{currentUser.name}</span>
            <button onClick={logout} className="flex items-center gap-1 text-[10px] font-mono text-violet-300 hover:text-violet-200"><LogOut size={11} />Log out</button>
          </div>
        )}
        <FeatureNav
          current={page}
          onChange={nextPage => {
            if (nextPage === "analyze") setInitialAnalysisRequest(null)
            setPage(nextPage)
          }}
          repositorySelected={repositorySelected}
        />
        {page === "analyze" && (
          <RepositoryAnalyzer
            initialAnalysisRequest={initialAnalysisRequest}
            onInitialAnalysisRequestConsumed={consumeInitialAnalysisRequest}
            initialTransferId={transferRequest.requested ? transferRequest.resultId : undefined}
          />
        )}
        {page === "impact"   && (repositorySelected ? <ImpactAnalysis /> : <RepositoryContextRequired />)}
        {page === "drift"    && (repositorySelected ? <ArchitectureDrift /> : <RepositoryContextRequired />)}
        {page === "history" && <AnalysisHistory />}
        {page === "monitoring" && (
          <RepositoryMonitoring
            repositories={persistedRepositories}
            onAnalyzeRepository={() => setPage("analyze")}
          />
        )}
        {page === "notifications" && (
          <NotificationsPanel onOpenAnalysis={() => setPage("history")} />
        )}
      </div>
    )
  }

  return (
    <div className="min-h-screen overflow-x-hidden" style={{ background: "#0d0d18", color: "#e2e8f0" }}>
      {currentUser && (
        <div className="fixed right-4 top-[72px] z-[70] flex items-center gap-2 rounded-lg border border-white/[0.08] bg-[#12121f]/95 px-3 py-2 shadow-xl">
          <span className="text-xs text-gray-300">{currentUser.name}</span>
          <button onClick={logout} className="flex items-center gap-1 text-[10px] font-mono text-violet-300 hover:text-violet-200"><LogOut size={11} />Log out</button>
        </div>
      )}
      <Nav onAnalyze={goAnalyze} />
      <Hero onAnalyze={goAnalyze} />
      <Problem />
      <FeatureLauncher
        onNavigate={setPage}
        repositorySelected={repositorySelected}
        repositories={persistedRepositories}
        history={analysisHistory}
        onRepository={goAnalyze}
      />
      <Features />
      <HowItWorks />
      <ArchSection />
      <UseCases />
      <Research />
      <FinalCTA onAnalyze={goAnalyze} />
      <Footer />
    </div>
  )
}
