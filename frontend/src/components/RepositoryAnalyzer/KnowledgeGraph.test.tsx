// @vitest-environment jsdom

import { act } from "react"
import { createRoot, type Root } from "react-dom/client"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import type { EntityGraph } from "@/services/analysisApi"
import KnowledgeGraph from "./KnowledgeGraph"

function smallRepositoryGraph(): EntityGraph {
  const nodes = Array.from({ length: 89 }, (_, index) => ({
    id: `function:src/module_${index}.py:fn_${index}:1`,
    label: `fn_${index}`,
    node_type: "function",
  }))
  const edges = Array.from({ length: 88 }, (_, index) => ({
    source: nodes[index].id,
    target: nodes[(index + 1) % 88].id,
    relationship: "calls",
  }))
  for (let index = 0; index < 60; index += 1) {
    edges.push({
      source: nodes[index].id,
      target: nodes[(index + 2) % 88].id,
      relationship: "imports",
    })
  }
  return { nodes, edges }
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

describe("KnowledgeGraph overview", () => {
  it("shows a readable connected overview and reports totals, filtered entities, and the current view separately", async () => {
    container = document.createElement("div")
    document.body.append(container)
    root = createRoot(container)
    await act(async () => {
      root?.render(<KnowledgeGraph graph={smallRepositoryGraph()} />)
    })

    const displayedAtStart = container.querySelectorAll('[data-entity-node="true"]').length
    expect(displayedAtStart).toBeGreaterThan(5)
    expect(displayedAtStart).toBeLessThanOrEqual(16)
    expect(container.querySelectorAll('[data-entity-edge="true"]').length).toBeGreaterThan(0)
    expect(container.textContent).toContain("Total: 89 entities · 148 relationships")
    expect(container.textContent).toContain(`Showing: ${displayedAtStart} entities`)
    expect(container.textContent).toContain("Filtered out: 0")
    expect(container.textContent).toContain("Outside this view:")
    expect(container.textContent).toContain("Isolated (not drawn): 1")
    expect(container.querySelector('[data-entity-node="true"] rect')?.getAttribute("width")).toBe("184")
    expect(container?.querySelector('button[aria-label="Zoom in"]')).not.toBeNull()
    expect(container.textContent).toContain("Fit to view")
    const positions = [...container.querySelectorAll<SVGGElement>('[data-entity-node="true"]')]
      .map(node => {
        const match = node.getAttribute("transform")?.match(/translate\(([\d.]+),([\d.]+)\)/)
        return match ? { x: Number(match[1]), y: Number(match[2]) } : null
      })
      .filter((position): position is { x: number; y: number } => position !== null)
    positions.forEach((left, index) => positions.slice(index + 1).forEach(right => {
      const overlapX = left.x < right.x + 184 && left.x + 184 > right.x
      const overlapY = left.y < right.y + 72 && left.y + 72 > right.y
      expect(overlapX && overlapY).toBe(false)
    }))
  })

  it("renders all connected relationships when requested and keeps isolated nodes out of the graph", async () => {
    container = document.createElement("div")
    document.body.append(container)
    root = createRoot(container)
    await act(async () => {
      root?.render(<KnowledgeGraph graph={smallRepositoryGraph()} />)
    })
    await act(async () => {
      [...(container?.querySelectorAll("button") ?? [])].find(button => button.textContent === "All connected")?.dispatchEvent(
        new MouseEvent("click", { bubbles: true }),
      )
    })

    expect(container?.querySelectorAll('[data-entity-node="true"]')).toHaveLength(88)
    expect(container?.querySelectorAll('[data-entity-edge="true"]')).toHaveLength(148)
    expect(container?.textContent).toContain("Isolated (not drawn): 1")
  })

  it("finds matching nodes across the full graph and opens an evidence-backed selected-item overview", async () => {
    const graph = smallRepositoryGraph()
    const repository = {
      analysis_id: "analysis-1",
      owner: "example",
      name: "small-repo",
      source_files: [{ path: "src/module_80.py", language: "python", content: "# Calculates repository metrics\n" }],
      ast_analysis: [{
        path: "src/module_80.py",
        language: "python",
        imports: [],
        classes: [],
        functions: ["fn_80"],
        function_details: [{ name: "fn_80", path: "src/module_80.py", line_number: 1, parameters: ["items"] }],
        class_details: [],
      }],
    }
    container = document.createElement("div")
    document.body.append(container)
    root = createRoot(container)
    await act(async () => {
      root?.render(<KnowledgeGraph graph={graph} repository={repository} />)
    })
    await act(async () => {
      const input = container?.querySelector<HTMLInputElement>('input[placeholder="Search all entities..."]')
      if (input) {
        const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")?.set
        setter?.call(input, "fn_80")
        input.dispatchEvent(new Event("input", { bubbles: true }))
      }
    })
    expect(container.textContent).toContain("fn_80")
    const target = [...(container.querySelectorAll<SVGGElement>('[data-entity-node="true"]'))]
      .find(node => node.getAttribute("aria-label")?.startsWith("fn_80"))
    expect(target).toBeDefined()
    await act(async () => {
      target?.dispatchEvent(new MouseEvent("click", { bubbles: true }))
    })

    expect(container.textContent).toContain("What this item is")
    expect(container.textContent).toContain("parser recorded 1 input parameter")
    expect(container.textContent).toContain("Source documentation")
    expect(container.textContent).toContain("Calculates repository metrics")
    expect(container.textContent).toContain("Incoming")
    expect(container.textContent).toContain("Outgoing")
  })

  it("switches to a bounded local neighborhood when a node is selected", async () => {
    container = document.createElement("div")
    document.body.append(container)
    root = createRoot(container)
    await act(async () => {
      root?.render(<KnowledgeGraph graph={smallRepositoryGraph()} />)
    })

    await act(async () => {
      container?.querySelector<SVGGElement>('[data-entity-node="true"]')?.dispatchEvent(
        new MouseEvent("click", { bubbles: true }),
      )
    })

    const displayed = container.querySelectorAll('[data-entity-node="true"]').length
    expect(displayed).toBeGreaterThan(0)
    expect(displayed).toBeLessThanOrEqual(20)
    expect(container.textContent).toContain("What it connects to")
    expect(container.textContent).toContain("Inferred from extracted parser and graph data.")
  })

  it("resolves module locations from the repository's actual source files", async () => {
    const graph: EntityGraph = {
      nodes: [
        { id: "module:services.pipeline", label: "services.pipeline", node_type: "module" },
        { id: "function:services/pipeline.py:run:1", label: "run", node_type: "function" },
      ],
      edges: [{ source: "module:services.pipeline", target: "function:services/pipeline.py:run:1", relationship: "defines" }],
    }
    container = document.createElement("div")
    document.body.append(container)
    root = createRoot(container)
    await act(async () => {
      root?.render(<KnowledgeGraph graph={graph} repository={{
        owner: "example",
        name: "repo",
        source_files: [{ path: "services/pipeline.py", language: "python", content: "" }],
        ast_analysis: [{ path: "services/pipeline.py", language: "python", imports: ["os"], classes: [], functions: ["run"], function_details: [], class_details: [] }],
      }} />)
    })
    await act(async () => {
      container?.querySelector<SVGGElement>('[aria-label^="services.pipeline,"]')?.dispatchEvent(
        new MouseEvent("click", { bubbles: true }),
      )
    })

    expect(container.textContent).toContain("services/pipeline.py")
    expect(container.textContent).toContain("parser recovered 1 imports, 1 functions, and 0 classes")
    expect(container.textContent).toContain("Why it matters")
  })

  it("keeps node dimensions readable on mobile and exposes overflow for pan exploration", async () => {
    Object.defineProperty(window, "innerWidth", { configurable: true, value: 390 })
    container = document.createElement("div")
    document.body.append(container)
    root = createRoot(container)
    await act(async () => {
      root?.render(<KnowledgeGraph graph={smallRepositoryGraph()} />)
    })
    await act(async () => {
      window.dispatchEvent(new Event("resize"))
    })

    expect(container.querySelectorAll('[data-entity-node="true"]')).toHaveLength(4)
    const svg = container.querySelector("svg")
    expect(Number.parseFloat(svg?.style.width ?? "999")).toBeLessThanOrEqual(335)
    expect(svg?.parentElement?.className).toContain("overflow-auto")
    expect(svg?.querySelector('[data-entity-node="true"] rect')?.getAttribute("width")).toBe("184")
  })

  it("updates the overview limit when the viewport changes without remounting", async () => {
    const rootNode = { id: "module:root", label: "root", node_type: "module" }
    const leafNodes = Array.from({ length: 39 }, (_, index) => ({
      id: `function:src/module_${index}.py:fn_${index}:1`,
      label: `fn_${index}`,
      node_type: "function",
    }))
    const graph: EntityGraph = {
      nodes: [rootNode, ...leafNodes],
      edges: leafNodes.map(node => ({ source: rootNode.id, target: node.id, relationship: "defines" })),
    }
    container = document.createElement("div")
    document.body.append(container)
    root = createRoot(container)
    await act(async () => {
      root?.render(<KnowledgeGraph graph={graph} />)
    })
    expect(container.querySelectorAll('[data-entity-node="true"]')).toHaveLength(16)

    for (const [width, expectedCount] of [[390, 4], [768, 10], [1440, 16]]) {
      await act(async () => {
        Object.defineProperty(window, "innerWidth", { configurable: true, value: width })
        window.dispatchEvent(new Event("resize"))
      })
      expect(container.querySelectorAll('[data-entity-node="true"]')).toHaveLength(expectedCount)
    }
  })
})
