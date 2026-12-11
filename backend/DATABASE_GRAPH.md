# Database Graph Backend Foundation

Database Graph is a separate, opt-in static-analysis module. It does not execute repository code,
connect to databases, modify existing repository-analysis responses, or expose credentials.

## Entry point

Use `DatabaseGraphAnalyzer.analyze_repository(RepositoryAnalysis)` or
`DatabaseGraphAnalyzer.analyze_sources(...)`. Database-specific repository artifacts are retained
in the internal `database_artifact_files` snapshot field, which is excluded from public
`/analyze` and transfer responses.

## Dedicated API

`POST /database-graph/analyze` accepts an `analysis_id`, `repository` (`owner/repo`), `branch`,
and optional `commit_sha`. It requires the existing RepoMind analysis access key, resolves the
server-side analysis snapshot, verifies repository and revision identity, then returns a
`database_graph_id` and normalized result. It never accepts source contents in the request or
returns the internal database artifact files. Missing snapshots return `404`; snapshots known to
have expired return `410`; identity mismatches return `409`; and invalid request data returns
`422`.

`GET /database-graph/{database_graph_id}` retrieves a result for the lifetime of the bounded,
in-memory result store (10 minutes by default). Both endpoints disable response caching and apply
secret redaction to graph properties and evidence before storage and response.

## Detector registry

`DatabaseDetectorRegistry` contains the technology-specific detectors. Detectors can be added or
replaced without changing graph normalization.

The normalized graph uses `DatabaseNode`, `DatabaseEdge`, `DatabaseEvidence`,
`DatabaseConflict`, `DatabaseUnresolvedReference`, and `DatabaseCoverage` schemas.

## Technology capability summary

| Technology or family | Support | Proven extraction |
|---|---|---|
| PostgreSQL / MySQL / MariaDB / SQLite / MSSQL / Oracle / CockroachDB | Partial | Generic or hinted SQL DDL tables, views, columns, primary/foreign/unique evidence, and indexes |
| Prisma | Partial | Models, fields, basic relation and enum declarations |
| SQLAlchemy | Partial | Import-reachable declarative models, `__tablename__`, `Column`/`mapped_column`, `Mapped[...]`, keys, constraints, indexes, foreign keys, `relationship()`, and statically declared migration columns |
| Django ORM | Partial | `models.Model` classes and declared field calls |
| MongoDB / Mongoose | Partial | Mongoose collections and fields, Mongo/PyMongo collection access hints |
| MongoEngine / Beanie | Partial | Document class model hints through Python AST |
| DynamoDB | Partial | Explicit `TableName` declarations |
| Firestore | Partial | Collection/access declarations |
| Neo4j / Cypher / Neptune | Partial | Node labels and explicit MATCH/CREATE relationship patterns |
| Redis | Partial | Literal key patterns and explicit setex/expire TTL declarations |
| Cassandra | Partial | Keyspace, table, column, partition-key, and clustering-key declarations |
| ScyllaDB / HBase | Partial | CQL/HBase hints and explicit table structures |
| Elasticsearch / OpenSearch | Partial | Explicit index and mapping declarations |
| InfluxDB | Partial | Measurement and retention-policy declarations |
| TimescaleDB | Partial | `create_hypertable` table/time-column declarations |
| Sequelize / TypeORM / Drizzle / Knex | Partial | Framework model/table declarations visible in source |
| Entity Framework Core / Hibernate-JPA / GORM / Rails / Laravel | Partial | Explicit entity/model names and framework markers |

## Explicit limitations

- Dynamic table, collection, key, index, and document names are reported as unresolved.
- No live database metadata or runtime introspection is performed.
- Dynamic SQLAlchemy declarations and migration expressions are unresolved; static composite keys are represented when explicitly declared.
- Mappings and nested document structures are extracted only when explicitly declared.
- SQL dialect-specific syntax is not assumed beyond evidence in the file.
- Connection strings and credentials are not copied into graph evidence.
- SQL comments and SQL-looking text in strings are masked before DDL parsing.
- Database artifact discovery is bounded to 250 files and restricted by size and ignored directories.

## Hardening status

- SQL comments and SQL strings are masked with line-length-preserving replacement before DDL parsing.
- Database artifacts are retrieved separately and excluded from the existing `/analyze` JSON contract.
- SQLAlchemy initialization imports are followed statically into relevant model and migration modules; repository Python is never imported or executed.
- Literal schema-update dictionaries and literal `ALTER TABLE` statements are reported as `schema-migration` evidence, separately from ORM declarations.
- Environment-based database URLs are not read; only a literal URL or literal fallback may identify a configured technology, and an environment-dependent instance remains unknown.
- Database instance and database name hints are propagated from explicit connection configuration.
- Evidence excerpts redact credentials, URI passwords, connection strings, and private-key content.
- PostgreSQL foreign keys preserve schema-qualified table and column names.
- Mongoose extraction distinguishes fields, embedded documents, arrays, and explicit references.
- Cypher edges preserve relationship names, direction, and explicitly declared properties.
- DynamoDB key schemas, Elasticsearch mapping fields, and Prisma relation field pairs are extracted statically.

## Evidence and confidence

Each node and edge has stable namespaced IDs and evidence containing:

- repository-relative source path
- line range
- evidence type
- detection method
- declared/inferred/unresolved status
- confidence

Only declared relationships are emitted as hard relationship claims. Correlative or dynamic access
calls are emitted as unresolved references or `inferred` evidence, not invented schema facts.
