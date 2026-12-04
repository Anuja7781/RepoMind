/// <reference types="vite/client" />

interface ImportMetaEnv {
  readonly VITE_EXTENSION_PROXY_URL?: string
  readonly VITE_DASHBOARD_URL?: string
}

interface ImportMeta {
  readonly env: ImportMetaEnv
}
