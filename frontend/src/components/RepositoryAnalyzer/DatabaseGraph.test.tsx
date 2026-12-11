// @vitest-environment jsdom

import { act } from "react"

import { createRoot, type Root } from "react-dom/client"

import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

import type { RepositoryAnalysis } from "@/services/analysisApi"

import type {
  DatabaseGraphApiResponse,
  DatabaseGraphResult,
} from "@/services/databaseGraphApi"

const apiMocks = vi.hoisted(() => ({
  analyzeDatabaseGraph: vi.fn(),
}))

vi.mock("@/services/databaseGraphApi", () => ({
  analyzeDatabaseGraph: apiMocks.analyzeDatabaseGraph,

  DatabaseGraphApiError: class DatabaseGraphApiError extends Error {
    constructor(
      message: string,
      readonly status: number,
      readonly kind: string,
    ) {
      super(message)
    }
  },
}))

import DatabaseGraph from "./DatabaseGraph"

function evidence(path: string, line: number, excerpt: string) {
  return {
    evidence_type: "declaration",

    detection_method: "test-fixture",

    source_file: path,

    line_start: line,

    line_end: line,

    excerpt,

    declared: true,

    confidence: "high",
  }
}

function graphResult(
  overrides: Partial<DatabaseGraphResult> = {},
): DatabaseGraphResult {
  return {
    database_graph_version: "database-graph-1",

    source_analysis_id: "analysis-1",

    source_commit_id: "commit-1",

    repository: "octocat/database-demo",

    branch: "main",

    graph: { nodes: [], edges: [] },

    capabilities: [],

    conflicts: [],

    unresolved_references: [],

    coverage: {
      status: "completed",

      files_discovered: 5,

      artifacts_analyzed: 3,

      artifacts_parse_failed: 0,

      technologies_detected: [],

      per_technology: {},

      languages_detected: ["sql"],

      detectors_applied: [],

      unsupported_patterns: [],

      unresolved_references: 0,

      conflicts: 0,

      limitations: [],
    },

    ...overrides,
  }
}

function response(result: DatabaseGraphResult): DatabaseGraphApiResponse {
  return { database_graph_id: "graph-1", result }
}

function sqlGraph(): DatabaseGraphResult {
  return graphResult({
    graph: {
      nodes: [
        {
          id: "pg-db",

          label: "app",

          node_type: "DatabaseInstance",

          technology: "postgresql",

          database_name: "app",

          instance_name: "primary",

          schema_name: null,

          properties: {},

          data_type: null,

          required: null,

          is_primary_key: false,

          is_partition_key: false,

          is_clustering_key: false,

          is_unique: false,

          evidence_status: "declared",

          evidence: [evidence("db/schema.sql", 1, "CREATE DATABASE app;")],
        },

        {
          id: "users",

          label: "public.users",

          node_type: "Table",

          technology: "postgresql",

          database_name: "app",

          instance_name: "primary",

          schema_name: "public",

          properties: {},

          data_type: null,

          required: null,

          is_primary_key: false,

          is_partition_key: false,

          is_clustering_key: false,

          is_unique: false,

          evidence_status: "declared",

          evidence: [
            evidence(
              "db/schema.sql",
              2,
              "CREATE TABLE public.users (id BIGINT PRIMARY KEY);",
            ),
          ],
        },

        {
          id: "users-id",

          label: "id",

          node_type: "Column",

          technology: "postgresql",

          database_name: "app",

          instance_name: "primary",

          schema_name: "public",

          properties: {},

          data_type: "BIGINT",

          required: true,

          is_primary_key: true,

          is_partition_key: false,

          is_clustering_key: false,

          is_unique: false,

          evidence_status: "declared",

          evidence: [evidence("db/schema.sql", 2, "id BIGINT PRIMARY KEY")],
        },
      ],

      edges: [
        {
          id: "contains-users",

          source: "pg-db",

          target: "users",

          relationship_type: "CONTAINS",

          technology: "postgresql",

          cardinality: null,

          properties: {},

          evidence_status: "declared",

          evidence: [evidence("db/schema.sql", 2, "CREATE TABLE public.users")],
        },

        {
          id: "users-id",

          source: "users",

          target: "users-id",

          relationship_type: "HAS_COLUMN",

          technology: "postgresql",

          cardinality: null,

          properties: {},

          evidence_status: "declared",

          evidence: [evidence("db/schema.sql", 2, "id BIGINT PRIMARY KEY")],
        },
      ],
    },

    capabilities: [
      {
        technology: "postgresql",

        category: "relational",

        support_level: "partial",

        supported_artifacts: [".sql"],

        extracted: ["tables", "columns"],

        limitations: ["Dynamic SQL is unresolved"],
      },
    ],

    coverage: {
      ...graphResult().coverage,

      technologies_detected: ["postgresql"],

      per_technology: {
        postgresql: { node_count: 3, edge_count: 2, confidence: "high" },
      },

      limitations: ["Static analysis only"],
    },
  })
}

function foreignKeyGraph(): DatabaseGraphResult {
  const base = sqlGraph()

  const posts: DatabaseGraphResult["graph"]["nodes"][number] = {
    ...base.graph.nodes[1],

    id: "posts",

    label: "public.posts",

    schema_name: "public",

    evidence: [
      evidence(
        "db/schema.sql",
        6,
        "CREATE TABLE public.posts (user_id BIGINT REFERENCES public.users(id));",
      ),
    ],
  }

  const postUserId: DatabaseGraphResult["graph"]["nodes"][number] = {
    ...base.graph.nodes[2],

    id: "posts-user-id",

    label: "user_id",

    is_primary_key: false,

    evidence: [
      evidence(
        "db/schema.sql",
        6,
        "user_id BIGINT REFERENCES public.users(id)",
      ),
    ],
  }

  return {
    ...base,

    graph: {
      nodes: [...base.graph.nodes, posts, postUserId],

      edges: [
        ...base.graph.edges,

        {
          id: "posts-contains",

          source: "pg-db",

          target: "posts",

          relationship_type: "CONTAINS",

          technology: "postgresql",

          cardinality: null,

          properties: {},

          evidence_status: "declared",

          evidence: [evidence("db/schema.sql", 6, "CREATE TABLE public.posts")],
        },

        {
          id: "posts-user-id-column",

          source: "posts",

          target: "posts-user-id",

          relationship_type: "HAS_COLUMN",

          technology: "postgresql",

          cardinality: null,

          properties: {},

          evidence_status: "declared",

          evidence: [
            evidence(
              "db/schema.sql",
              6,
              "user_id BIGINT REFERENCES public.users(id)",
            ),
          ],
        },

        {
          id: "posts-user-fk",

          source: "posts-user-id",

          target: "users-id",

          relationship_type: "FOREIGN_KEY",

          technology: "postgresql",

          cardinality: null,

          properties: {
            referenced_table: "public.users",
            referenced_column: "id",
          },

          evidence_status: "declared",

          evidence: [
            evidence(
              "db/schema.sql",
              6,
              "FOREIGN KEY (user_id) REFERENCES public.users(id)",
            ),
          ],
        },
      ],
    },
  }
}

function mongoGraph(): DatabaseGraphResult {
  return graphResult({
    graph: {
      nodes: [
        {
          id: "users-collection",

          label: "users",

          node_type: "Collection",

          technology: "mongodb",

          database_name: "identity",

          instance_name: null,

          schema_name: null,

          properties: {},

          data_type: null,

          required: null,

          is_primary_key: false,

          is_partition_key: false,

          is_clustering_key: false,

          is_unique: false,

          evidence_status: "declared",

          evidence: [
            evidence("models/user.js", 4, "mongoose.model('User', schema);"),
          ],
        },

        {
          id: "user-document",

          label: "User",

          node_type: "Document",

          technology: "mongodb",

          database_name: "identity",

          instance_name: null,

          schema_name: null,

          properties: {},

          data_type: null,

          required: null,

          is_primary_key: false,

          is_partition_key: false,

          is_clustering_key: false,

          is_unique: false,

          evidence_status: "declared",

          evidence: [
            evidence("models/user.js", 4, "mongoose.model('User', schema);"),
          ],
        },

        {
          id: "user-profile",

          label: "profile",

          node_type: "EmbeddedDocument",

          technology: "mongodb",

          database_name: "identity",

          instance_name: null,

          schema_name: null,

          properties: {},

          data_type: "object",

          required: false,

          is_primary_key: false,

          is_partition_key: false,

          is_clustering_key: false,

          is_unique: false,

          evidence_status: "declared",

          evidence: [
            evidence("models/user.js", 3, "profile: { city: String }"),
          ],
        },
      ],

      edges: [
        {
          id: "collection-doc",

          source: "users-collection",

          target: "user-document",

          relationship_type: "CONTAINS",

          technology: "mongodb",

          cardinality: null,

          properties: {},

          evidence_status: "declared",

          evidence: [],
        },

        {
          id: "embedded-profile",

          source: "user-document",

          target: "user-profile",

          relationship_type: "EMBEDS",

          technology: "mongodb",

          cardinality: null,

          properties: {},

          evidence_status: "declared",

          evidence: [
            evidence("models/user.js", 3, "profile: { city: String }"),
          ],
        },
      ],
    },

    coverage: {
      ...graphResult().coverage,

      technologies_detected: ["mongodb"],

      per_technology: {
        mongodb: { node_count: 3, edge_count: 2, confidence: "medium" },
      },
    },
  })
}

function graphResponse(
  result: DatabaseGraphResult,

  analysisId = "analysis-1",
): DatabaseGraphApiResponse {
  return {
    ...response(result),

    result: { ...result, source_analysis_id: analysisId },
  }
}

function repository(analysisId: string, name: string): RepositoryAnalysis {
  return {
    analysis_id: analysisId,

    owner: "octocat",

    name,

    default_branch: "main",

    coverage: { branch: "main", commit_id: `commit-${analysisId}` },
  } as RepositoryAnalysis
}

let root: Root | null = null

let container: HTMLDivElement | null = null

async function mount(analysis: RepositoryAnalysis): Promise<void> {
  container = document.createElement("div")

  document.body.append(container)

  root = createRoot(container)

  await act(async () => {
    root?.render(<DatabaseGraph analysis={analysis} />)

    await Promise.resolve()
  })
}

beforeEach(() => {
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true)

  apiMocks.analyzeDatabaseGraph.mockReset()

  apiMocks.analyzeDatabaseGraph.mockImplementation(async () =>
    response(sqlGraph()),
  )
})

afterEach(() => {
  if (root) act(() => root?.unmount())

  root = null

  container?.remove()

  container = null

  vi.unstubAllGlobals()
})

describe("DatabaseGraph", () => {
  it("shows loading then renders relational graph entities and coverage", async () => {
    let resolveRequest: (value: DatabaseGraphApiResponse) => void

    apiMocks.analyzeDatabaseGraph.mockReturnValue(
      new Promise((resolve) => {
        resolveRequest = resolve
      }),
    )

    await mount(repository("analysis-1", "database-demo"))

    expect(container?.textContent).toContain("Analyzing database artifacts")

    await act(async () => {
      resolveRequest(graphResponse(sqlGraph()))
    })

    expect(container?.textContent).toContain("public.users")

    expect(container?.textContent).toContain("Table")

    expect(container?.textContent).toContain("postgresql")

    expect(container?.textContent).toContain("Coverage & warnings")

    expect(container?.textContent).toContain("Partial coverage reported")
  })

  it("renders MongoDB entities without turning them into relational tables", async () => {
    apiMocks.analyzeDatabaseGraph.mockResolvedValue(response(mongoGraph()))

    await mount(repository("analysis-1", "database-demo"))

    expect(container?.textContent).toContain("Collection")

    expect(container?.textContent).toContain("EmbeddedDocument")

    expect(container?.textContent).toContain("mongodb")

    expect(container?.querySelector('[data-node-type="Table"]')).toBeNull()

    expect(
      container?.querySelector('[data-node-type="EmbeddedDocument"]'),
    ).not.toBeNull()
  })

  it("renders a successful empty graph and provides a retry action", async () => {
    apiMocks.analyzeDatabaseGraph.mockResolvedValue(response(graphResult()))

    await mount(repository("analysis-1", "database-demo"))

    expect(container?.textContent).toContain("No database graph entities found")

    expect(
      container?.querySelector('[aria-label="Database Graph coverage"]'),
    ).not.toBeNull()
  })

  it("renders table columns in-card and shows complete table evidence when selected", async () => {
    await mount(repository("analysis-1", "database-demo"))

    expect(
      container?.querySelectorAll('[data-node-type="Column"]'),
    ).toHaveLength(0)

    expect(
      container?.querySelector('[data-erd-column="users-id"]'),
    ).not.toBeNull()

    expect(container?.textContent).toContain("PK")

    expect(
      container?.querySelector('[data-relationship-type="HAS_COLUMN"]'),
    ).toBeNull()

    await act(async () => {
      container
        ?.querySelector<HTMLButtonElement>(
          '[aria-label="Collapse columns for public.users"]',
        )
        ?.click()
    })

    expect(container?.querySelector('[data-erd-column="users-id"]')).toBeNull()

    await act(async () => {
      container
        ?.querySelector<HTMLButtonElement>(
          '[aria-label="Expand columns for public.users"]',
        )
        ?.click()
    })

    expect(
      container?.querySelector('[data-erd-column="users-id"]'),
    ).not.toBeNull()

    await act(async () => {
      container
        ?.querySelector<SVGGElement>(
          '[data-database-node][aria-label^="public.users"]',
        )
        ?.dispatchEvent(new MouseEvent("click", { bubbles: true }))
    })

    expect(container?.textContent).toContain("public.users")

    expect(container?.textContent).toContain("Instance primary")

    expect(container?.textContent).toContain("Schema public")

    expect(container?.textContent).toContain("Columns")

    expect(container?.textContent).toContain("BIGINT")

    expect(container?.textContent).toContain("db/schema.sql:2")

    expect(container?.textContent).toContain("Source evidence")
  })

  it("removes Overview and opens a compact, interactive table-column graph", async () => {
    apiMocks.analyzeDatabaseGraph.mockResolvedValue(response(foreignKeyGraph()))
    await mount(repository("analysis-1", "database-demo"))

    expect(container?.querySelector('button[aria-label="Overview"]')).toBeNull()
    expect(container?.querySelector('[aria-label="Database overview"]')).toBeNull()
    const activeMode = container?.querySelector(
      '[aria-label="Database graph viewing modes"] button[aria-pressed="true"]',
    )
    expect(activeMode?.textContent).toBe("ER Diagram")

    await act(async () => {
      [...(container?.querySelectorAll("button") ?? [])]
        .find((button) => button.textContent === "Table Details")
        ?.click()
    })

    expect(
      container?.querySelector('[aria-label="Database table details view"]'),
    ).not.toBeNull()
    expect(container?.querySelector("[data-table-graph]")).not.toBeNull()
    expect(container?.querySelector("[data-table-graph-table]")).not.toBeNull()
    expect(container?.querySelectorAll("[data-table-graph-column]")).toHaveLength(1)
    expect(container?.querySelectorAll("[data-table-column-edge]")).toHaveLength(1)
    const detailPanel = container?.querySelector(
      '[aria-label="Selected column details"]',
    )
    expect(detailPanel?.textContent).toContain("Select a column node")

    await act(async () => {
      container
        ?.querySelector<HTMLButtonElement>('[data-table-graph-column="users-id"]')
        ?.click()
    })
    expect(detailPanel?.textContent).toContain("Column ·")
    expect(detailPanel?.textContent).toContain("db/schema.sql:2")

    await act(async () => {
      container
        ?.querySelector<HTMLButtonElement>('[data-table-selector="posts"]')
        ?.click()
    })
    expect(
      container?.querySelector('[data-table-graph-table="posts"]'),
    ).not.toBeNull()

    await act(async () => {
      container
        ?.querySelector<HTMLButtonElement>('[data-table-graph-column="posts-user-id"]')
        ?.click()
    })
    expect(container?.textContent).toContain("user_id")
    expect(container?.textContent).toContain("db/schema.sql:6")
    expect(container?.querySelectorAll('[aria-label="Source evidence"]')).toHaveLength(1)
    expect(container?.querySelectorAll("pre")).toHaveLength(1)
  })

  it("explains when no declared foreign-key relationships exist", async () => {
    await mount(repository("analysis-1", "database-demo"))

    expect(container?.textContent).toContain(
      "No declared foreign-key relationships found.",
    )
    expect(container?.querySelectorAll("[data-database-edge]")).toHaveLength(0)
  })

  it("redacts credential-like properties and evidence before displaying them", async () => {
    const result = sqlGraph()

    result.graph.nodes[1].properties = {
      password: "direct-password-secret",

      config: { client_secret: "nested-client-secret" },

      note: "DATABASE_URL=postgresql://alice:uri-password-secret@db/app",
    }

    result.graph.nodes[1].evidence[0].excerpt = [
      "api_key TEXT DEFAULT 'sql-default-secret'",

      "-----BEGIN PRIVATE KEY-----",

      "private-pem-secret",

      "-----END PRIVATE KEY-----",
    ].join("\n")

    apiMocks.analyzeDatabaseGraph.mockResolvedValue(response(result))

    await mount(repository("analysis-1", "database-demo"))

    await act(async () => {
      container
        ?.querySelector<SVGGElement>(
          '[data-database-node][aria-label^="public.users"]',
        )
        ?.dispatchEvent(new MouseEvent("click", { bubbles: true }))
    })

    for (const secret of [
      "direct-password-secret",

      "nested-client-secret",

      "uri-password-secret",

      "sql-default-secret",

      "private-pem-secret",
    ]) {
      expect(container?.textContent).not.toContain(secret)
    }

    expect(container?.textContent).toContain("<redacted>")
  })

  it("draws table-to-table orthogonal foreign-key links and shows their evidence", async () => {
    apiMocks.analyzeDatabaseGraph.mockResolvedValue(response(foreignKeyGraph()))

    await mount(repository("analysis-1", "database-demo"))

    const relationship = container?.querySelector<SVGGElement>(
      '[data-database-edge][aria-label^="FOREIGN_KEY"]',
    )

    expect(relationship).not.toBeNull()

    expect(relationship?.querySelector("path")?.getAttribute("d")).toMatch(
      /[HV]/,
    )

    expect(
      container?.querySelector('[data-erd-column="posts-user-id"]')
        ?.textContent,
    ).toContain("FK")

    expect(
      container?.querySelector('[data-relationship-type="HAS_COLUMN"]'),
    ).toBeNull()

    await act(async () => {
      relationship?.dispatchEvent(new MouseEvent("click", { bubbles: true }))
    })

    expect(container?.textContent).toContain("FOREIGN_KEY")

    expect(container?.textContent).toContain("Directed from")

    expect(container?.textContent).toContain("Directed to")

    expect(container?.textContent).toContain("Declared")

    expect(container?.textContent).toContain("db/schema.sql:6")
  })

  it("filters by technology and search and removes the entity type filter row", async () => {
    apiMocks.analyzeDatabaseGraph.mockResolvedValue(
      response(
        graphResult({
          ...mongoGraph(),

          graph: {
            nodes: [...sqlGraph().graph.nodes, ...mongoGraph().graph.nodes],

            edges: [...sqlGraph().graph.edges, ...mongoGraph().graph.edges],
          },

          coverage: {
            ...graphResult().coverage,

            technologies_detected: ["postgresql", "mongodb"],
          },
        }),
      ),
    )

    await mount(repository("analysis-1", "database-demo"))

    expect(container?.querySelectorAll("[data-database-node]")).toHaveLength(4)

    await act(async () => {
      ;[...(container?.querySelectorAll("button") ?? [])]

        .find((button) => button.textContent === "mongodb")

        ?.dispatchEvent(new MouseEvent("click", { bubbles: true }))
    })

    expect(container?.querySelectorAll("[data-database-node]")).toHaveLength(3)

    expect(container?.textContent).not.toContain("public.users")
    expect(container?.textContent).not.toContain("Entity type")
    expect(container?.textContent).not.toContain("All types")

    await act(async () => {
      const input = container?.querySelector<HTMLInputElement>(
        'input[aria-label="Search database graph"]',
      )

      if (!input) return

      const setter = Object.getOwnPropertyDescriptor(
        HTMLInputElement.prototype,
        "value",
      )?.set

      setter?.call(input, "profile")

      input.dispatchEvent(new Event("input", { bubbles: true }))
    })

    expect(container?.textContent).toContain("profile")

    expect(container?.querySelectorAll("[data-database-node]")).toHaveLength(1)
  })

  it("shows unresolved references and preserves inferred status as unconfirmed", async () => {
    const result = foreignKeyGraph()

    result.coverage.unresolved_references = 1

    result.unresolved_references = [
      {
        kind: "dynamic-table",

        name: "table_name",

        source_file: "src/repository.ts",

        line_start: 14,

        reason: "Table name is built dynamically.",

        confidence: "low",
      },
    ]

    const foreignKey = result.graph.edges.find(
      (edge) => edge.relationship_type === "FOREIGN_KEY",
    )

    if (foreignKey) foreignKey.evidence_status = "inferred"

    apiMocks.analyzeDatabaseGraph.mockResolvedValue(response(result))

    await mount(repository("analysis-1", "database-demo"))

    expect(container?.textContent).not.toContain("Unresolved references")

    expect(container?.textContent).not.toContain("Table name is built dynamically")

    expect(container?.textContent).toContain("Inferred · not confirmed")

    expect(
      container?.querySelector(
        '[data-database-edge] path[stroke-dasharray="6 4"]',
      ),
    ).not.toBeNull()
  })

  it("removes zoom/reset controls and pans/selects without accidental dragging", async () => {
    await mount(repository("analysis-1", "database-demo"))

    const graph = container?.querySelector<HTMLElement>("[data-erd-graph]")
    const viewport = container?.querySelector<HTMLDivElement>(
      '[aria-label="ER diagram canvas"]',
    )
    expect(viewport).not.toBeNull()
    if (!viewport) return
    expect(container?.textContent).not.toContain("Zoom in")
    expect(container?.textContent).not.toContain("Zoom out")
    expect(container?.textContent).not.toContain("Reset")
    expect(container?.textContent).not.toContain("Fit")

    const beforePan = graph?.style.transform
    await act(async () => {
      viewport.dispatchEvent(
        new MouseEvent("pointerdown", {
          bubbles: true,
          button: 0,
          clientX: 20,
          clientY: 20,
        }),
      )
      viewport.dispatchEvent(
        new MouseEvent("pointermove", {
          bubbles: true,
          clientX: 80,
          clientY: 50,
        }),
      )
      viewport.dispatchEvent(
        new MouseEvent("pointerup", { bubbles: true, button: 0 }),
      )
    })
    expect(graph?.style.transform).not.toBe(beforePan)

    const beforeNodeClick = graph?.style.transform
    const userNode = container?.querySelector<HTMLElement>(
      '[data-erd-table="users"]',
    )
    await act(async () => {
      userNode?.dispatchEvent(
        new MouseEvent("pointerdown", {
          bubbles: true,
          button: 0,
          clientX: 30,
          clientY: 30,
        }),
      )
      viewport.dispatchEvent(
        new MouseEvent("pointermove", {
          bubbles: true,
          clientX: 90,
          clientY: 80,
        }),
      )
      userNode?.dispatchEvent(
        new MouseEvent("pointerup", { bubbles: true, button: 0 }),
      )
      userNode?.click()
    })
    expect(graph?.style.transform).toBe(beforeNodeClick)
    expect(userNode?.className).toContain("ring-1")

  })

  it("aborts old requests and never renders stale graph data after repository switching", async () => {
    const requests: Array<{
      analysisId: string

      signal?: AbortSignal

      resolve: (value: DatabaseGraphApiResponse) => void
    }> = []

    apiMocks.analyzeDatabaseGraph.mockImplementation(
      (analysis: RepositoryAnalysis, signal?: AbortSignal) =>
        new Promise((resolve) =>
          requests.push({
            analysisId: analysis.analysis_id ?? "",

            signal,

            resolve,
          }),
        ),
    )

    await mount(repository("analysis-a", "repo-a"))

    expect(requests).toHaveLength(1)

    const oldRequest = requests[0]

    await act(async () => {
      root?.render(
        <DatabaseGraph analysis={repository("analysis-b", "repo-b")} />,
      )
    })

    expect(requests).toHaveLength(2)

    expect(oldRequest.signal?.aborted).toBe(true)

    await act(async () => {
      oldRequest.resolve(graphResponse(sqlGraph(), "analysis-a"))

      requests[1].resolve(graphResponse(mongoGraph(), "analysis-b"))
    })

    expect(container?.textContent).toContain("users")

    expect(container?.textContent).toContain("mongodb")

    expect(container?.textContent).not.toContain("public.users")
  })

  it("renders expired snapshot guidance and retryable API errors", async () => {
    const Expired = (await import("@/services/databaseGraphApi"))
      .DatabaseGraphApiError

    apiMocks.analyzeDatabaseGraph.mockRejectedValueOnce(
      new Expired(
        "The repository analysis snapshot has expired. Run repository analysis again.",
        410,
        "snapshot_expired",
      ),
    )

    await mount(repository("analysis-1", "database-demo"))

    expect(container?.textContent).toContain("Analysis snapshot expired")

    expect(container?.textContent).toContain("Run repository analysis again")

    expect(container?.querySelector("button")).toBeNull()

    apiMocks.analyzeDatabaseGraph.mockRejectedValueOnce(
      new Error("Temporary database graph failure"),
    )

    await act(async () => {
      root?.render(
        <DatabaseGraph analysis={repository("analysis-2", "database-demo")} />,
      )

      await Promise.resolve()
    })

    expect(container?.textContent).toContain("Temporary database graph failure")

    await act(async () => {
      ;[...(container?.querySelectorAll("button") ?? [])]

        .find((button) => button.textContent?.includes("Retry"))

        ?.click()
    })

    expect(container?.textContent).toContain("public.users")
  })
})
