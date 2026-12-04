// @vitest-environment jsdom

import { act } from "react"
import { createRoot, type Root } from "react-dom/client"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import type { ArchitectureAnalysis } from "@/services/analysisApi"
import ArchitectureGraph from "./ArchitectureGraph"

const architecture: ArchitectureAnalysis = {
  components: [
    {
      id: "algorithms",
      name: "Algorithms",
      component_type: "Algorithms",
      files: ["src/algorithms/optimizer.py"],
      source_file_count: 1,
      representative_path: "src/algorithms/optimizer.py",
      confidence: "medium",
      evidence: ["Path/file convention supports Algorithms."],
    },
    {
      id: "data",
      name: "Data",
      component_type: "Data",
      files: ["src/models.py"],
      source_file_count: 1,
      representative_path: "src/models.py",
      confidence: "medium",
      evidence: ["Path/file convention supports Data."],
    },
  ],
  relationships: [],
  architecture_pattern: "Repository structure",
  confidence: "medium",
  entry_point: null,
  primary_language: "python",
  description: "Recovered from source paths.",
  evidence: ["Algorithms path", "Model definitions"],
  architecture_basis: "Source-recovered architecture",
  documentation_available: false,
}

let root: Root | null = null
let container: HTMLDivElement | null = null

beforeEach(() => {
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true)
})

afterEach(() => {
  if (root) act(() => root?.unmount())
  root = null
  container?.remove()
  container = null
  Object.defineProperty(window, "innerWidth", { configurable: true, value: 1024 })
  vi.unstubAllGlobals()
})

describe("ArchitectureGraph", () => {
  it("uses only recovered categories and fits small repositories without forced layers", async () => {
    container = document.createElement("div")
    document.body.append(container)
    root = createRoot(container)
    await act(async () => {
      root?.render(<ArchitectureGraph analysis={architecture} />)
    })

    expect(container.querySelectorAll('[data-architecture-node="true"]')).toHaveLength(2)
    expect(container.textContent).toContain("Algorithms")
    expect(container.textContent).toContain("Data")
    expect(container.textContent).not.toContain("ML / Processing")
    expect(container.textContent).toContain("Architecture components recovered, but no evidence-backed dependency relationships were found.")
    expect(container.querySelector("svg")?.getAttribute("viewBox")).toBe("0 0 532 240")
  })

  it("shows confidence and classification evidence when a component is selected", async () => {
    container = document.createElement("div")
    document.body.append(container)
    root = createRoot(container)
    await act(async () => {
      root?.render(<ArchitectureGraph analysis={architecture} repository={{
        source_files: [{ path: "src/algorithms/optimizer.py", language: "python", content: "# Optimizes the selected schedule\n" }],
      }} />)
    })

    await act(async () => {
      container?.querySelector<SVGGElement>('[data-architecture-node="true"]')?.dispatchEvent(
        new MouseEvent("click", { bubbles: true }),
      )
    })

    expect(container.textContent).toContain("Classification evidence")
    expect(container.textContent).toContain("Path/file convention supports Algorithms.")
    expect(container.textContent).toContain("Confidence")
    expect(container.textContent).toContain("What this group represents")
    expect(container.textContent).toContain("inferred from recovered repository structure")
    expect(container.textContent).toContain("Optimizes the selected schedule")
    expect(container.textContent).toContain("No evidence-backed component relationships were recovered.")
  })

  it("fits readable component dimensions in a mobile viewport", async () => {
    Object.defineProperty(window, "innerWidth", { configurable: true, value: 390 })
    container = document.createElement("div")
    document.body.append(container)
    root = createRoot(container)
    await act(async () => {
      root?.render(<ArchitectureGraph analysis={architecture} />)
    })
    await act(async () => {
      window.dispatchEvent(new Event("resize"))
    })

    expect(container.querySelectorAll('[data-architecture-node="true"]')).toHaveLength(2)
    const svg = container.querySelector<SVGSVGElement>('svg[aria-label="Recovered software architecture diagram"]')
    expect(Number.parseFloat(svg?.style.width ?? "999")).toBeLessThanOrEqual(335)
    expect(svg?.parentElement?.className).toContain("overflow-auto")
    expect(svg?.querySelector('[data-architecture-node="true"] rect')?.getAttribute("width")).toBe("220")
  })

  it("reflows the component layout when the viewport changes without remounting", async () => {
    container = document.createElement("div")
    document.body.append(container)
    root = createRoot(container)
    await act(async () => {
      root?.render(<ArchitectureGraph analysis={architecture} />)
    })

    const svg = () => container?.querySelector<SVGSVGElement>('svg[aria-label="Recovered software architecture diagram"]')
    expect(svg()?.getAttribute("viewBox")).toBe("0 0 532 240")

    await act(async () => {
      Object.defineProperty(window, "innerWidth", { configurable: true, value: 390 })
      window.dispatchEvent(new Event("resize"))
    })
    expect(svg()?.getAttribute("viewBox")).toBe("0 0 284 328")
    expect(svg()?.parentElement?.className).toContain("overflow-auto")

    await act(async () => {
      Object.defineProperty(window, "innerWidth", { configurable: true, value: 768 })
      window.dispatchEvent(new Event("resize"))
    })
    expect(svg()?.getAttribute("viewBox")).toBe("0 0 532 240")
  })
})
