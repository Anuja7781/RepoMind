import { readFileSync, writeFileSync } from "node:fs"
import { resolve } from "node:path"
import { fileURLToPath } from "node:url"
import { defineConfig, loadEnv, type Plugin } from "vite"
import react from "@vitejs/plugin-react"

const extensionRoot = fileURLToPath(new URL(".", import.meta.url))

function resolveExtensionProxyUrl(value: string): URL {
  let proxyUrl: URL
  try {
    proxyUrl = new URL(value)
  } catch {
    throw new Error("VITE_EXTENSION_PROXY_URL must be an absolute local proxy URL.")
  }

  const isLoopback = ["localhost", "127.0.0.1", "[::1]"].includes(proxyUrl.hostname)
  if (
    proxyUrl.protocol !== "http:" ||
    !isLoopback ||
    proxyUrl.username ||
    proxyUrl.password ||
    proxyUrl.pathname !== "/extension-api" ||
    proxyUrl.search ||
    proxyUrl.hash
  ) {
    throw new Error("VITE_EXTENSION_PROXY_URL must use HTTP on a loopback host and the /extension-api path.")
  }
  return proxyUrl
}

function validateDashboardUrl(value: string): void {
  let dashboardUrl: URL
  try {
    dashboardUrl = new URL(value)
  } catch {
    throw new Error("VITE_DASHBOARD_URL must be an absolute dashboard URL.")
  }

  const isLoopback = ["localhost", "127.0.0.1", "[::1]"].includes(dashboardUrl.hostname)
  if (
    (dashboardUrl.protocol !== "https:" && !(dashboardUrl.protocol === "http:" && isLoopback)) ||
    dashboardUrl.username ||
    dashboardUrl.password ||
    dashboardUrl.search ||
    dashboardUrl.hash
  ) {
    throw new Error("VITE_DASHBOARD_URL must use HTTPS or a loopback HTTP host, without credentials, query, or fragment.")
  }
}

function extensionManifest(proxyOrigin: string): Plugin {
  return {
    name: "repomind-extension-manifest",
    closeBundle() {
      const source = resolve(extensionRoot, "public/manifest.json")
      const output = resolve(extensionRoot, "dist/manifest.json")
      const manifest = JSON.parse(readFileSync(source, "utf8")) as Record<string, unknown>
      manifest.host_permissions = [`${proxyOrigin}/*`]
      writeFileSync(output, `${JSON.stringify(manifest, null, 2)}\n`)
    },
  }
}

export default defineConfig(({ mode }) => {
  const environment = loadEnv(mode, extensionRoot, "")
  const proxyUrl = resolveExtensionProxyUrl(
    environment.VITE_EXTENSION_PROXY_URL || "http://127.0.0.1:8445/extension-api",
  )
  const dashboardUrl = environment.VITE_DASHBOARD_URL || "http://localhost:8445"
  validateDashboardUrl(dashboardUrl)

  return {
    base: "./",
    plugins: [react(), extensionManifest(proxyUrl.origin)],
    define: {
      "import.meta.env.VITE_DASHBOARD_URL": JSON.stringify(dashboardUrl),
      "import.meta.env.VITE_EXTENSION_PROXY_URL": JSON.stringify(proxyUrl.href.replace(/\/$/, "")),
    },
    build: {
      outDir: "dist",
      emptyOutDir: true,
      rollupOptions: {
        input: {
          popup: resolve(extensionRoot, "index.html"),
          background: resolve(extensionRoot, "src/background.ts"),
          content: resolve(extensionRoot, "src/content.ts"),
        },
        output: {
          entryFileNames: chunk => `${chunk.name}.js`,
          chunkFileNames: "chunks/[name]-[hash].js",
          assetFileNames: "assets/[name]-[hash][extname]",
        },
      },
    },
  }
})
