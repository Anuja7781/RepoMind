import ast
import hashlib
import json
import re
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import Protocol
from urllib.parse import urlsplit

from app.schemas import (
    DatabaseCapability,
    DatabaseConflict,
    DatabaseCoverage,
    DatabaseEdge,
    DatabaseEvidence,
    DatabaseGraph,
    DatabaseGraphResult,
    DatabaseNode,
    DatabaseUnresolvedReference,
    RepositoryAnalysis,
    SourceFile,
)


DATABASE_GRAPH_RELATIONSHIPS = {
    "CONTAINS",
    "HAS_COLUMN",
    "HAS_FIELD",
    "PRIMARY_KEY",
    "FOREIGN_KEY",
    "REFERENCES",
    "EMBEDS",
    "ONE_TO_ONE",
    "ONE_TO_MANY",
    "MANY_TO_MANY",
    "READS_FROM",
    "WRITES_TO",
    "QUERIES",
    "USES_DATABASE",
    "MAPS_TO",
    "GRAPH_RELATIONSHIP",
    "PARTITIONED_BY",
    "CLUSTERED_BY",
}


@dataclass(frozen=True)
class DetectorContext:
    source_file: SourceFile
    repository: str
    instance_name: str | None = None
    database_name: str | None = None
    database_technology: str | None = None
    identity_scope: str | None = None


class DatabaseDetector(Protocol):
    technology: str
    category: str
    support_level: str
    supported_artifacts: list[str]
    extracted: list[str]
    limitations: list[str]

    def detect(self, context: DetectorContext) -> tuple[list[DatabaseNode], list[DatabaseEdge], list[DatabaseConflict], list[DatabaseUnresolvedReference]]:
        ...


def _stable_id(
    repository: str,
    kind: str,
    technology: str,
    name: str,
    instance_name: str | None = None,
    database_name: str | None = None,
    schema_name: str | None = None,
    identity_scope: str | None = None,
) -> str:
    identity = (
        f"{repository}\0{technology}\0{instance_name or ''}\0"
        f"{database_name or ''}\0{schema_name or ''}\0{kind}\0{name}"
    )
    if identity_scope:
        identity = f"{identity}\0{identity_scope}"
    digest = hashlib.sha256(identity.encode("utf-8")).hexdigest()[:20]
    return f"db:{kind}:{technology}:{digest}"


def _mask_sql_comments_and_strings(source: str) -> str:
    chars = list(source)
    quote: str | None = None
    index = 0
    while index < len(chars):
        char = chars[index]
        next_char = chars[index + 1] if index + 1 < len(chars) else ""
        if quote:
            if char == quote:
                if quote == "'" and index + 1 < len(chars) and chars[index + 1] == "'":
                    chars[index] = " "
                    chars[index + 1] = " "
                    index += 2
                    continue
                quote = None
            if char != "\n":
                chars[index] = " "
            index += 1
            continue
        if char == "'":
            quote = char
            if char != "\n":
                chars[index] = " "
            index += 1
            continue
        if char == "$":
            dollar_match = re.match(r"\$[A-Za-z_0-9]*\$", source[index:])
            if dollar_match:
                delimiter = dollar_match.group(0)
                chars[index:index + len(delimiter)] = [" "] * len(delimiter)
                end = source.find(delimiter, index + len(delimiter))
                if end >= 0:
                    for position in range(index + len(delimiter), end + len(delimiter)):
                        if chars[position] != "\n":
                            chars[position] = " "
                    index = end + len(delimiter)
                    continue
        if char == "-" and next_char == "-":
            chars[index] = chars[index + 1] = " "
            index += 2
            while index < len(chars) and chars[index] != "\n":
                chars[index] = " "
                index += 1
            continue
        if char == "/" and next_char == "*":
            chars[index] = chars[index + 1] = " "
            index += 2
            while index < len(chars):
                if chars[index] == "*" and index + 1 < len(chars) and chars[index + 1] == "/":
                    chars[index] = chars[index + 1] = " "
                    index += 2
                    break
                if chars[index] != "\n":
                    chars[index] = " "
                index += 1
            continue
        index += 1
    return "".join(chars)


def _line(source: str, needle: str) -> tuple[int | None, int | None]:
    if not needle:
        return None, None
    lines = source.splitlines()
    lowered = needle.lower()
    for index, line in enumerate(lines, 1):
        if lowered in line.lower():
            return index, index
    return None, None


def _evidence(
    context: DetectorContext,
    needle: str,
    evidence_type: str,
    detection_method: str,
    confidence: str = "high",
    line_range: tuple[int, int] | None = None,
) -> DatabaseEvidence:
    line_start, line_end = line_range or _line(context.source_file.content, needle)
    excerpt = None
    if line_start:
        lines = context.source_file.content.splitlines()
        excerpt = "\n".join(lines[max(0, line_start - 1):min(len(lines), line_end or line_start)])
        pem_pattern = re.compile(
            r"-----BEGIN (?P<label>(?:[A-Z0-9]+ )*(?:PRIVATE KEY|CERTIFICATE))-----"
            r".*?-----END (?P=label)-----",
            re.I | re.S,
        )
        for pem_match in pem_pattern.finditer(context.source_file.content):
            block_start = context.source_file.content[:pem_match.start()].count("\n") + 1
            block_end = context.source_file.content[:pem_match.end()].count("\n") + 1
            if block_start <= (line_end or line_start) and block_end >= line_start:
                excerpt = (
                    "<redacted-private-key>"
                    if "PRIVATE KEY" in pem_match.group("label").upper()
                    else "<redacted-certificate>"
                )
                break
        if re.search(
            r"-----BEGIN (?:[A-Z0-9]+ )*(?:PRIVATE KEY|CERTIFICATE)-----",
            excerpt,
            re.I,
        ):
            excerpt = (
                "<redacted-private-key>"
                if "PRIVATE KEY" in excerpt.upper()
                else "<redacted-certificate>"
            )
        excerpt = re.sub(
            r"""(?ix)(["']?\b(?:password|pwd|secret|token|api[_-]?key|access[_-]?key|private[_-]?key|client[_-]?secret)\b["']?\s*[:=]\s*)(?:"[^"]*"|'[^']*'|[^\s,;]+)""",
            r"\1<redacted>",
            excerpt,
        )
        excerpt = re.sub(
            r"([a-z][a-z0-9+.-]*://[^:/\s]+):[^@\s]+@",
            r"\1:<redacted>@",
            excerpt,
            flags=re.I,
        )
        excerpt = re.sub(
            r"(?i)\bDATABASE_URL\b\s*[:=]\s*[^\s,;]+",
            "DATABASE_URL=<redacted>",
            excerpt,
        )
        excerpt = re.sub(
            r"(?i)\b(?:mongodb(?:\+srv)?|postgres(?:ql)?|mysql|mariadb|mssql|oracle|redis(?:s)?|cockroachdb)://[^\s\"']+",
            "<redacted-connection-string>",
            excerpt,
        )
        excerpt = re.sub(
            r"-----BEGIN [A-Z0-9 ]*(?:PRIVATE KEY|CERTIFICATE)-----.*?-----END [A-Z0-9 ]*(?:PRIVATE KEY|CERTIFICATE)-----",
            "<redacted-private-key>",
            excerpt,
            flags=re.I | re.S,
        )
    return DatabaseEvidence(
        evidence_type=evidence_type,
        detection_method=detection_method,
        source_file=context.source_file.path,
        line_start=line_start,
        line_end=line_end,
        excerpt=excerpt,
        declared=True,
        confidence=confidence,
    )


def _node(
    context: DetectorContext,
    kind: str,
    technology: str,
    label: str,
    needle: str,
    evidence_type: str,
    detection_method: str,
    line_range: tuple[int, int] | None = None,
    **values,
) -> DatabaseNode:
    values.setdefault("instance_name", context.instance_name)
    values.setdefault("database_name", context.database_name)
    properties = dict(values.get("properties") or {})
    if context.identity_scope:
        properties.setdefault("identity_status", "unknown")
        properties.setdefault("identity_scope", context.identity_scope)
    if properties:
        values["properties"] = properties
    node_id = _stable_id(
        context.repository,
        kind,
        technology,
        label,
        values.get("instance_name"),
        values.get("database_name"),
        values.get("schema_name"),
        properties.get("identity_scope"),
    )
    return DatabaseNode(
        id=node_id,
        label=label,
        node_type=kind,
        technology=technology,
        evidence=_evidence_list(
            context,
            needle,
            evidence_type,
            detection_method,
            line_range=line_range,
        ),
        **values,
    )


def _evidence_list(
    context: DetectorContext,
    needle: str,
    evidence_type: str,
    detection_method: str,
    confidence: str = "high",
    line_range: tuple[int, int] | None = None,
) -> list[DatabaseEvidence]:
    return [
        _evidence(
            context,
            needle,
            evidence_type,
            detection_method,
            confidence,
            line_range,
        )
    ]


def _database_instance_hints(source: str) -> tuple[str | None, str | None, str | None]:
    for match in re.finditer(
        r"(?i)\b(?:DATABASE_URL|DATABASE_URI|CONNECTION_STRING)\b\s*[:=]\s*[\"']?([a-z][a-z0-9+.-]*://[^\"'\s]+)",
        source,
    ):
        hint = _database_url_hints(match.group(1))
        if any(hint):
            return hint
    for match in re.finditer(
        r"(?im)^\s{2}([a-zA-Z0-9_-]+):\s*$",
        source,
    ):
        name = match.group(1)
        block_start = match.start()
        block = source[block_start:block_start + 1200]
        if re.search(r"\b(?:postgres(?:ql)?|mysql|mariadb|mongo(?:db)?|redis|neo4j):(?:[^\n]*|$)", block, re.I):
            return (name, None, None)
    return None, None, None


def _database_url_hints(
    url: str,
) -> tuple[str | None, str | None, str | None]:
    try:
        parsed = urlsplit(url)
        host = parsed.hostname
        if host and parsed.port:
            host = f"{host}:{parsed.port}"
        database = parsed.path.strip("/").split("/", 1)[0] or None
        return host, database, _technology_from_url(url)
    except ValueError:
        return None, None, None


def _technology_from_url(url: str) -> str | None:
    try:
        scheme = urlsplit(url).scheme.lower()
    except ValueError:
        return None
    if scheme.startswith("postgres"):
        return "postgresql"
    if scheme in {"mysql", "mariadb"}:
        return scheme
    if scheme.startswith("mongo"):
        return "mongodb"
    if scheme.startswith("redis"):
        return "redis"
    if scheme.startswith("sqlite"):
        return "sqlite"
    if scheme.startswith("neo4j"):
        return "neo4j"
    if scheme.startswith("cassandra"):
        return "cassandra"
    return "generic-relational" if scheme else None


def _safe_identifier(value: str) -> bool:
    return bool(re.fullmatch(r"[A-Za-z_][A-Za-z0-9_$-]*", value))


def _equivalent_sqlalchemy_types(first: str, second: str) -> bool:
    aliases = {
        "int": "integer",
        "bool": "boolean",
        "str": "string",
        "float": "real",
        "float32": "real",
        "float64": "real",
        "double": "real",
        "varchar": "string",
        "char": "string",
    }

    def normalized(value: str) -> tuple[str, str | None]:
        match = re.fullmatch(r"\s*([A-Za-z_][A-Za-z0-9_]*)\s*(?:\((.*?)\))?\s*", value)
        if not match:
            return value.casefold(), None
        base = match.group(1).casefold()
        return aliases.get(base, base), match.group(2)

    first_base, first_args = normalized(first)
    second_base, second_args = normalized(second)
    return (
        first_base == second_base
        and (first_args or "").casefold() == (second_args or "").casefold()
    )


def _edge(
    context: DetectorContext,
    source: str,
    target: str,
    relationship_type: str,
    technology: str,
    needle: str,
    evidence_type: str,
    detection_method: str,
    cardinality: str | None = None,
    evidence_status: str = "declared",
    line_range: tuple[int, int] | None = None,
) -> DatabaseEdge:
    edge_id = hashlib.sha256(
        f"{source}\0{target}\0{relationship_type}".encode("utf-8")
    ).hexdigest()[:20]
    evidence = _evidence_list(
        context,
        needle,
        evidence_type,
        detection_method,
        line_range=line_range,
    )
    evidence[0].declared = evidence_status == "declared"
    evidence[0].confidence = "high" if evidence_status == "declared" else "medium"
    return DatabaseEdge(
        id=f"db-edge:{edge_id}",
        source=source,
        target=target,
        relationship_type=relationship_type,
        technology=technology,
        cardinality=cardinality,
        evidence_status=evidence_status,
        evidence=evidence,
    )


class RelationalSqlDetector:
    technology = "relational-sql"
    category = "relational"
    support_level = "partial"
    supported_artifacts = [".sql", "CREATE TABLE", "CREATE VIEW", "ALTER TABLE"]
    extracted = ["database hints", "schemas", "tables", "views", "columns", "primary keys", "foreign keys", "unique constraints", "indexes"]
    limitations = ["Dialect-specific DDL may require technology-specific parsing", "Dynamic SQL is unresolved"]

    def detect(self, context):
        source = _mask_sql_comments_and_strings(context.source_file.content)
        path = context.source_file.path.lower()
        extension = path.rsplit(".", 1)[-1]
        if extension in {"cql", "cassandra"}:
            return [], [], [], []
        if not re.search(r"\b(CREATE|ALTER)\b", source, re.I):
            return [], [], [], []

        technology = "generic-relational"
        if "postgres" in source.lower() or "postgres" in path or ".psql" in path:
            technology = "postgresql"
        elif "mysql" in source.lower():
            technology = "mysql"
        elif "mariadb" in source.lower():
            technology = "mariadb"
        elif "sqlserver" in source.lower() or "[dbo]" in source:
            technology = "mssql"
        elif "sqlite" in source.lower():
            technology = "sqlite"
        elif "oracle" in source.lower():
            technology = "oracle"
        elif "cockroach" in source.lower():
            technology = "cockroachdb"

        nodes: list[DatabaseNode] = []
        edges: list[DatabaseEdge] = []
        conflicts: list[DatabaseConflict] = []
        unresolved: list[DatabaseUnresolvedReference] = []
        table_pattern = re.compile(
            r"\bCREATE\s+(?:TABLE|TABLE\s+IF\s+NOT\s+EXISTS)\s+(?:IF\s+NOT\s+EXISTS\s+)?"
            r"(?:(`[^`]+`|\"?[A-Za-z_][\w$]*\"?)\.)?(`[^`]+`|\"?[A-Za-z_][\w$]*\"?)",
            re.I,
        )
        for match in table_pattern.finditer(source):
            qualifier = match.group(1)
            table_name = (match.group(2) or "").strip("`\"")
            schema_name = qualifier.strip("`\".") if qualifier else None
            if not table_name:
                continue
            display_name = f"{schema_name}.{table_name}" if schema_name else table_name
            table = _node(
                context,
                "Table",
                technology,
                display_name,
                match.group(0),
                "ddl",
                "regex-ddl",
                schema_name=schema_name,
            )
            nodes.append(table)

            block_match = re.search(
                rf"{re.escape(match.group(0))}\s*\((.*?)\)\s*(?:;|$)",
                source[match.start():],
                re.I | re.S,
            )
            if not block_match:
                unresolved.append(DatabaseUnresolvedReference(
                    kind="table-body",
                    name=table_name,
                    source_file=context.source_file.path,
                    line_start=_line(source, match.group(0))[0],
                    reason="The CREATE TABLE body could not be parsed into columns.",
                ))
                continue
            body = block_match.group(1)
            body_start = source.find(body, match.start())
            body_line = source[:body_start].count("\n") + 1 if body_start >= 0 else None
            for line in body.split(","):
                stripped = line.strip()
                if not stripped:
                    continue
                column_match = re.match(r'`([^`]+)`|"([^"]+)"|([A-Za-z_][\w]*)\s+([A-Za-z][\w]*(?:\s*\([^)]*\))?)', stripped, re.I)
                if not column_match:
                    continue
                column_name = next((value for value in column_match.groups()[:3] if value), None)
                if not column_name:
                    continue
                if re.match(r"^(PRIMARY|FOREIGN|UNIQUE|CONSTRAINT|CHECK|KEY|INDEX)\b", stripped, re.I):
                    continue
                column_type_match = re.match(
                    r'(?:"[^"]+"|`[^`]+`|[A-Za-z_][\w]*)\s+'
                    r'([A-Za-z][A-Za-z0-9]*(?:\s*\([^)]*\))?(?:\s+(?:UNSIGNED|ZEROFILL))?)',
                    stripped,
                    re.I,
                )
                data_type = column_type_match.group(1) if column_type_match else None
                column = _node(
                    context,
                    "Column",
                    technology,
                    f"{display_name}.{column_name}",
                    column_name,
                    "ddl",
                    "regex-ddl",
                    data_type=data_type,
                    is_primary_key=bool(re.search(r"\bPRIMARY\s+KEY\b", stripped, re.I)),
                    is_unique=bool(re.search(r"\bUNIQUE\b", stripped, re.I)),
                    schema_name=schema_name,
                )
                nodes.append(column)
                edges.append(_edge(context, table.id, column.id, "HAS_COLUMN", technology, column_name, "ddl", "regex-ddl"))
                if re.search(r"\bPRIMARY\s+KEY\b", stripped, re.I):
                    edges.append(_edge(context, table.id, column.id, "PRIMARY_KEY", technology, stripped, "ddl", "regex-ddl"))
            table_constraint = re.search(
                r"\bPRIMARY\s+KEY\s*\(([^)]*)\)",
                body,
                re.I,
            )
            if table_constraint:
                for column_ref in table_constraint.group(1).split(","):
                    column_name = column_ref.strip().strip("`\" ")
                    local_node = next(
                        (
                            node
                            for node in nodes
                            if node.node_type == "Column"
                            and node.label == f"{display_name}.{column_name}"
                        ),
                        None,
                    )
                    if local_node:
                        local_node.is_primary_key = True
                        edges.append(
                            _edge(
                                context,
                                table.id,
                                local_node.id,
                                "PRIMARY_KEY",
                                technology,
                                table_constraint.group(0),
                                "ddl",
                                "regex-ddl",
                            )
                        )
            unique_constraint = re.search(
                r"\bUNIQUE\s*(?:KEY\s*[`\"]?[A-Za-z_][\w]*[`\"]?\s*)?\(([^)]*)\)",
                body,
                re.I,
            )
            if unique_constraint:
                for column_ref in unique_constraint.group(1).split(","):
                    column_name = column_ref.strip().strip("`\" ")
                    local_node = next(
                        (
                            node
                            for node in nodes
                            if node.node_type == "Column"
                            and node.label == f"{display_name}.{column_name}"
                        ),
                        None,
                    )
                    if local_node:
                        local_node.is_unique = True
            for fk in re.finditer(
                r"(?:CONSTRAINT\s+[`\"]?[A-Za-z_][\w]*[`\"]?\s+)?"
                r"FOREIGN\s+KEY\s*\(\s*([`\"]?[A-Za-z_][\w]*[`\"]?)\s*\)"
                r"\s*REFERENCES\s+"
                r"(?:([`\"]?[A-Za-z_][\w]*[`\"]?)\s*\.\s*)?"
                r"([`\"]?[A-Za-z_][\w]*[`\"]?)"
                r"\s*\(\s*([`\"]?[A-Za-z_][\w]*[`\"]?)\s*\)",
                body,
                re.I,
            ):
                local = fk.group(1).strip(" `\"")
                target_schema = (fk.group(2) or "").strip(" `\"")
                target = fk.group(3).strip(" `\"")
                target_column = fk.group(4).strip(" `\"")
                target_display = f"{target_schema}.{target}" if target_schema else target
                local_node = next((node for node in nodes if node.label == f"{display_name}.{local}"), None)
                target_node = next(
                    (
                        node
                        for node in nodes
                        if node.node_type == "Table"
                        and node.label == target_display
                        and node.schema_name == (target_schema or None)
                    ),
                    None,
                )
                if target_node is None:
                    target_node = _node(
                        context,
                        "Table",
                        technology,
                        target_display,
                        fk.group(0),
                        "ddl",
                        "regex-foreign-key",
                        schema_name=target_schema or None,
                    )
                    nodes.append(target_node)
                target_col = next(
                    (
                        node
                        for node in nodes
                        if node.node_type == "Column"
                        and node.label == f"{target_display}.{target_column}"
                        and node.schema_name == (target_schema or None)
                    ),
                    None,
                )
                if target_col is None:
                    target_col = _node(
                        context,
                        "Column",
                        technology,
                        f"{target_display}.{target_column}",
                        fk.group(0),
                        "ddl",
                        "regex-foreign-key",
                        schema_name=target_schema or None,
                    )
                    nodes.append(target_col)
                edges.append(_edge(context, table.id, target_node.id, "REFERENCES", technology, fk.group(0), "ddl", "regex-foreign-key"))
                if local_node:
                    edges.append(_edge(context, local_node.id, target_col.id, "FOREIGN_KEY", technology, fk.group(0), "ddl", "regex-foreign-key", cardinality="many-to-one"))
        for alter in re.finditer(
            r"\bALTER\s+TABLE\s+(?:IF\s+EXISTS\s+)?"
            r"(?:([`\"]?[A-Za-z_][\w]*[`\"]?)\s*\.\s*)?"
            r"([`\"]?[A-Za-z_][\w]*[`\"]?)"
            r"([\s\S]*?)(?:;|$)",
            source,
            re.I,
        ):
            alter_schema = (alter.group(1) or "").strip("`\" ")
            alter_table = alter.group(2).strip("`\" ")
            alter_display = f"{alter_schema}.{alter_table}" if alter_schema else alter_table
            table = next(
                (
                    node
                    for node in nodes
                    if node.node_type == "Table"
                    and node.label == alter_display
                ),
                None,
            )
            if table is None:
                table = _node(
                    context,
                    "Table",
                    technology,
                    alter_display,
                    alter.group(0),
                    "ddl",
                    "regex-ddl",
                    schema_name=alter_schema or None,
                )
                nodes.append(table)
            alter_body = alter.group(3)
            for add_column in re.finditer(
                r"\bADD\s+(?:COLUMN\s+)?"
                r"(?:IF\s+NOT\s+EXISTS\s+)?"
                r"([`\"]?[A-Za-z_][\w]*[`\"]?)\s+"
                r"([A-Za-z][A-Za-z0-9]*(?:\s*\([^)]*\))?(?:\s+[A-Za-z0-9]+)*)",
                alter_body,
                re.I,
            ):
                column_name = add_column.group(1).strip("`\" ")
                data_type = add_column.group(2).strip()
                column = next(
                    (
                        node
                        for node in nodes
                        if node.node_type == "Column"
                        and node.label == f"{alter_display}.{column_name}"
                    ),
                    None,
                )
                if column is None:
                    column = _node(
                        context,
                        "Column",
                        technology,
                        f"{alter_display}.{column_name}",
                        add_column.group(0),
                        "ddl",
                        "regex-ddl",
                        data_type=data_type,
                        schema_name=alter_schema or None,
                    )
                    nodes.append(column)
                    edges.append(
                        _edge(
                            context,
                            table.id,
                            column.id,
                            "HAS_COLUMN",
                            technology,
                            add_column.group(0),
                            "ddl",
                            "regex-ddl",
                        )
                    )
        for view_match in re.finditer(r"\bCREATE\s+(?:OR\s+REPLACE\s+)?VIEW\s+(?:\w+\.)?([A-Za-z_][\w]*)", source, re.I):
            nodes.append(_node(context, "View", technology, view_match.group(1), view_match.group(0), "ddl", "regex-ddl"))
        return nodes, edges, conflicts, unresolved


class PrismaDetector:
    technology = "prisma"
    category = "orm-relational"
    support_level = "partial"
    supported_artifacts = [".prisma"]
    extracted = ["datasource hints", "generator hints", "models", "fields", "relations", "enums"]
    limitations = ["Composite types and multi-field relations are partial", "Prisma schema functions and dynamic values are unresolved"]

    def detect(self, context):
        if not context.source_file.path.lower().endswith(".prisma"):
            return [], [], [], []
        source = context.source_file.content
        nodes: list[DatabaseNode] = []
        edges: list[DatabaseEdge] = []
        unresolved: list[DatabaseUnresolvedReference] = []
        for model_match in re.finditer(r"\bmodel\s+([A-Za-z_]\w*)\s*\{(.*?)\n\}", source, re.I | re.S):
            model_name = model_match.group(1)
            model_body = model_match.group(2)
            model = _node(context, "Entity", "prisma", model_name, model_match.group(0), "schema-model", "prisma-parser")
            nodes.append(model)
            for field_match in re.finditer(r"^\s*([A-Za-z_]\w*)\s+([A-Za-z_][\w]*(?:\[\])?)([^\r\n/]*)$", model_body, re.M):
                field_name = field_match.group(1)
                field_type = field_match.group(2)
                modifiers = field_match.group(3)
                if field_name in {"@@id", "@@unique", "@@index"}:
                    continue
                field = _node(
                    context,
                    "Field",
                    "prisma",
                    f"{model_name}.{field_name}",
                    field_match.group(0),
                    "schema-field",
                    "prisma-parser",
                    data_type=field_type,
                    required="?" not in modifiers,
                    is_primary_key="@id" in modifiers,
                    is_unique="@unique" in modifiers,
                )
                nodes.append(field)
                edges.append(_edge(context, model.id, field.id, "HAS_FIELD", "prisma", field_match.group(0), "schema-field", "prisma-parser"))
                relation = re.search(r"@relation\(([^)]*)\)", modifiers)
                if relation:
                    target_match = re.search(r"@relation\([^)]*fields:\s*\[([^]]*)\].*references:\s*\[([^]]*)\]", modifiers)
                    target = field_type.rstrip("[]")
                    target_entity = _node(context, "Entity", "prisma", target, relation.group(0), "schema-relation", "prisma-relation")
                    nodes.append(target_entity)
                    if target_match:
                        local_field_names = [value.strip() for value in target_match.group(1).split(",")]
                        target_field_names = [value.strip() for value in target_match.group(2).split(",")]
                        for local_name in local_field_names:
                            local_field = next(
                                (node for node in nodes if node.label == f"{model_name}.{local_name}"),
                                None,
                            )
                            if local_field is None:
                                continue
                            for target_name in target_field_names:
                                target_field = _node(
                                    context,
                                    "Field",
                                    "prisma",
                                    f"{target}.{target_name}",
                                    relation.group(0),
                                    "schema-relation",
                                    "prisma-relation",
                                )
                                nodes.append(target_field)
                                reference_edge = _edge(
                                    context,
                                    local_field.id,
                                    target_field.id,
                                    "REFERENCES",
                                    "prisma",
                                    relation.group(0),
                                    "schema-relation",
                                    "prisma-relation",
                                    cardinality="many-to-one",
                                )
                                if "[]" in field_type:
                                    reference_edge.cardinality = "one-to-many"
                                edges.append(reference_edge)
                    else:
                        edges.append(_edge(context, model.id, target_entity.id, "REFERENCES", "prisma", relation.group(0), "schema-relation", "prisma-relation", cardinality="many-to-one"))
                elif field_type and field_type[0].isupper() and "[]" not in field_type:
                    unresolved.append(DatabaseUnresolvedReference(
                        kind="prisma-relation",
                        name=f"{model_name}.{field_name}",
                        source_file=context.source_file.path,
                        line_start=_line(source, field_match.group(0))[0],
                        reason="A model-typed field is present but no explicit relation evidence was found.",
                        confidence="low",
                    ))
        for enum_match in re.finditer(r"\benum\s+([A-Za-z_]\w*)\s*\{(.*?)\n\}", source, re.I | re.S):
            nodes.append(_node(context, "Enum", "prisma", enum_match.group(1), enum_match.group(0), "schema-enum", "prisma-parser"))
        return nodes, edges, [], unresolved


class PythonOrmDetector:
    technology = "python-orm"
    category = "orm"
    support_level = "partial"
    supported_artifacts = [".py"]
    extracted = [
        "SQLAlchemy declarative tables, mapped columns, keys, constraints, indexes, foreign keys, relationships and static migrations",
        "Django ORM models",
        "MongoEngine/Beanie model hints",
    ]
    limitations = [
        "Dynamic SQLAlchemy names and unresolved imports remain explicit unresolved references",
        "Django through-model relations are partial",
    ]

    def detect(self, context):
        if context.source_file.language != "python":
            return [], [], [], []
        try:
            tree = ast.parse(context.source_file.content)
        except SyntaxError:
            return [], [], [], []
        nodes: list[DatabaseNode] = []
        edges: list[DatabaseEdge] = []
        unresolved: list[DatabaseUnresolvedReference] = []
        for node in ast.walk(tree):
            if not isinstance(node, ast.ClassDef):
                continue
            bases = [ast.unparse(base) if hasattr(ast, "unparse") else "" for base in node.bases]
            technology = None
            if any(base in {"models.Model", "django.db.models.Model"} for base in bases):
                technology = "django-orm"
            elif any("MongoEngine" in base or "Document" == base or base.endswith(".Document") for base in bases):
                technology = "mongoengine"
            elif any("Beanie" in base or base.endswith("Document") for base in bases):
                technology = "beanie"
            if not technology:
                continue
            model = _node(context, "Entity", technology, node.name, ast.get_source_segment(context.source_file.content, node) or node.name, "orm-model", f"{technology}-ast")
            nodes.append(model)
            for statement in node.body:
                if not isinstance(statement, (ast.Assign, ast.AnnAssign)):
                    continue
                targets = statement.targets if isinstance(statement, ast.Assign) else [statement.target]
                for target in targets:
                    if not isinstance(target, ast.Name):
                        continue
                    field_name = target.id
                    value = statement.value
                    if value is None:
                        continue
                    call_name = ast.unparse(value.func) if isinstance(value, ast.Call) else ast.unparse(value)
                    if not re.search(r"(Column|Field|ForeignKey|ManyToManyField|EmailField|CharField|IntegerField|StringField|Indexed|Link)", call_name):
                        continue
                    data_type = re.sub(r".*[.:]", "", call_name)
                    is_primary = "@primary_key" in ast.unparse(value).lower() or "primary_key=true" in ast.unparse(value).lower()
                    field = _node(
                        context,
                        "Field" if technology in {"mongoengine", "beanie"} else "Column",
                        technology,
                        f"{node.name}.{field_name}",
                        ast.get_source_segment(context.source_file.content, statement) or field_name,
                        "orm-field",
                        f"{technology}-ast",
                        data_type=data_type,
                        is_primary_key=is_primary,
                    )
                    nodes.append(field)
                    edges.append(_edge(context, model.id, field.id, "HAS_FIELD" if technology in {"mongoengine", "beanie"} else "HAS_COLUMN", technology, field_name, "orm-field", f"{technology}-ast"))
                    if "ForeignKey" in call_name:
                        target_name = ast.unparse(value.args[0]) if value.args else "dynamic"
                        target_name = target_name.strip("'\"")
                        if target_name not in {"", "dynamic"}:
                            target = _node(context, "Entity", technology, target_name, ast.unparse(value), "orm-relation", f"{technology}-ast")
                            nodes.append(target)
                            edges.append(_edge(context, field.id, target.id, "FOREIGN_KEY", technology, ast.unparse(value), "orm-relation", f"{technology}-ast", cardinality="many-to-one"))
        return nodes, edges, [], unresolved


@dataclass(frozen=True)
class _ParsedPythonModule:
    source: SourceFile
    tree: ast.Module
    name: str
    package: str


@dataclass
class _SqlAlchemyColumn:
    attribute_name: str
    column_name: str
    data_type: str | None
    statement: ast.stmt
    context: DetectorContext
    primary_key: bool = False
    unique: bool = False
    required: bool | None = None
    foreign_keys: list[tuple[str, ast.AST]] | None = None
    node: DatabaseNode | None = None


@dataclass
class _SqlAlchemyModel:
    module: _ParsedPythonModule
    declaration: ast.ClassDef
    class_name: str
    table_name: str
    schema_name: str | None
    context: DetectorContext
    table_node: DatabaseNode
    model_node: DatabaseNode
    columns: list[_SqlAlchemyColumn]
    relationships: list[tuple[str, ast.AST]]
    constraints: list[ast.Call]


def _ast_text(node: ast.AST) -> str:
    if hasattr(ast, "unparse"):
        return ast.unparse(node)
    return ""


def _line_range(node: ast.AST) -> tuple[int, int]:
    return (
        getattr(node, "lineno", 1),
        getattr(node, "end_lineno", getattr(node, "lineno", 1)),
    )


def _literal_string(node: ast.AST | None) -> str | None:
    if node is None:
        return None
    try:
        value = ast.literal_eval(node)
    except (ValueError, TypeError, SyntaxError):
        return None
    return value if isinstance(value, str) else None


def _module_name(path: str) -> tuple[str, str]:
    pure_path = PurePosixPath(path)
    if pure_path.suffix.casefold() != ".py":
        return "", ""
    parts = list(pure_path.with_suffix("").parts)
    is_package = bool(parts and parts[-1] == "__init__")
    if is_package:
        parts.pop()
    name = ".".join(parts)
    package = name if is_package else ".".join(parts[:-1])
    return name, package


def _module_import_targets(
    node: ast.Import | ast.ImportFrom,
    module: _ParsedPythonModule,
    module_names: set[str],
) -> tuple[list[str], list[str]]:
    candidates: list[str] = []
    attempted: list[str] = []
    if isinstance(node, ast.Import):
        for alias in node.names:
            attempted.append(alias.name)
            if alias.name in module_names:
                candidates.append(alias.name)
        return candidates, attempted

    if node.level:
        package_parts = module.package.split(".") if module.package else []
        keep = max(0, len(package_parts) - node.level + 1)
        base_parts = package_parts[:keep]
        if node.module:
            base_parts.extend(node.module.split("."))
        base = ".".join(base_parts)
    else:
        base = node.module or ""

    if base:
        attempted.append(base)
        if base in module_names:
            candidates.append(base)
    for alias in node.names:
        if alias.name == "*":
            continue
        submodule = ".".join(part for part in (base, alias.name) if part)
        attempted.append(submodule)
        if submodule in module_names:
            candidates.append(submodule)
    return list(dict.fromkeys(candidates)), attempted


def _ast_import_bindings(
    module: _ParsedPythonModule,
) -> tuple[dict[str, tuple[str, str]], dict[str, str]]:
    symbols: dict[str, tuple[str, str]] = {}
    modules: dict[str, str] = {}
    for node in ast.walk(module.tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                local_name = alias.asname or alias.name.split(".")[0]
                modules[local_name] = alias.name
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                package_parts = module.package.split(".") if module.package else []
                keep = max(0, len(package_parts) - node.level + 1)
                base_parts = package_parts[:keep]
                if node.module:
                    base_parts.extend(node.module.split("."))
                imported_module = ".".join(base_parts)
            else:
                imported_module = node.module or ""
            for alias in node.names:
                if alias.name != "*":
                    symbols[alias.asname or alias.name] = (imported_module, alias.name)
    return symbols, modules


def _resolved_ast_symbol(
    node: ast.AST,
    module: _ParsedPythonModule,
    symbol_imports: dict[str, tuple[str, str]],
    module_imports: dict[str, str],
) -> tuple[str, str] | None:
    if isinstance(node, ast.Name):
        if node.id in symbol_imports:
            return symbol_imports[node.id]
        if node.id in module_imports:
            return module_imports[node.id], ""
        return module.name, node.id
    if isinstance(node, ast.Attribute):
        parent = _resolved_ast_symbol(
            node.value,
            module,
            symbol_imports,
            module_imports,
        )
        return (parent[0], f"{parent[1]}.{node.attr}".strip(".")) if parent else None
    return None


def _call_name(
    node: ast.Call,
    module: _ParsedPythonModule,
    symbol_imports: dict[str, tuple[str, str]],
    module_imports: dict[str, str],
) -> str:
    resolved = _resolved_ast_symbol(
        node.func,
        module,
        symbol_imports,
        module_imports,
    )
    if resolved:
        return ".".join(part for part in resolved if part)
    return _ast_text(node.func)


def _is_call_named(name: str, *expected: str) -> bool:
    short_name = name.rsplit(".", 1)[-1]
    return short_name in expected


class SQLAlchemyRepositoryDetector:
    technology = "python-orm"

    def detect(
        self,
        sources: list[SourceFile],
        repository: str,
    ) -> tuple[
        list[DatabaseNode],
        list[DatabaseEdge],
        list[DatabaseUnresolvedReference],
        list[str],
    ]:
        modules = self._parse_modules(sources)
        if not modules:
            return [], [], [], []

        modules_by_name = {module.name: module for module in modules}
        module_names = set(modules_by_name)
        init_modules = [
            module for module in modules
            if self._is_database_initializer(module)
        ]
        model_modules = [
            module for module in modules
            if self._is_sqlalchemy_module(module)
        ]
        roots = init_modules or model_modules
        if not roots:
            roots = [
                module for module in modules
                if any(
                    part.casefold() in {"migration", "migrations", "migrate"}
                    for part in PurePosixPath(module.source.path).parts[:-1]
                )
            ]
        if not roots:
            return [], [], [], []

        scopes = self._module_scopes(roots, modules_by_name)
        declared_bases = self._declarative_base_symbols(
            modules_by_name.values()
        )
        nodes: list[DatabaseNode] = []
        edges: list[DatabaseEdge] = []
        unresolved: list[DatabaseUnresolvedReference] = []
        emitted_models: list[_SqlAlchemyModel] = []

        for root, reachable in scopes:
            identity, database_name, database_technology, identity_known = (
                self._database_identity(root)
            )
            identity_scope = None
            if not identity_known and len(init_modules) > 1:
                identity_scope = root.source.path
            root_context = DetectorContext(
                source_file=root.source,
                repository=repository,
                instance_name=identity,
                database_name=database_name,
                database_technology=database_technology,
                identity_scope=identity_scope,
            )
            if database_technology:
                config_label = (
                    f"{identity}/{database_name}"
                    if identity and database_name
                    else identity or database_name or f"{database_technology} configuration"
                )
                nodes.append(_node(
                    root_context,
                    "DatabaseInstance",
                    database_technology,
                    config_label,
                    "database configuration",
                    "connection-config",
                    "sqlalchemy-config-ast",
                    line_range=self._database_url_line_range(root),
                    properties={
                        "identity_status": "resolved" if identity_known else "unknown",
                    },
                ))

            for module_name in sorted(reachable):
                module = modules_by_name[module_name]
                context = DetectorContext(
                    source_file=module.source,
                    repository=repository,
                    instance_name=identity,
                    database_name=database_name,
                    database_technology=database_technology,
                    identity_scope=identity_scope,
                )
                unresolved.extend(
                    self._unresolved_local_imports(
                        module,
                        module_names,
                    )
                )
                models, model_unresolved = self._models_in_module(
                    module,
                    context,
                    repository,
                    declared_bases,
                )
                emitted_models.extend(models)
                unresolved.extend(model_unresolved)

            self._emit_model_graph(emitted_models, nodes, edges, unresolved)
            emitted_models.clear()
            unresolved.extend(
                self._extract_migrations(
                    [modules_by_name[name] for name in sorted(reachable)],
                    root_context,
                    nodes,
                    edges,
                )
            )

        # Migration modules need not be imported by application initialization.
        migration_modules = [
            module for module in modules
            if any(
                part.casefold() in {"migration", "migrations", "migrate"}
                for part in PurePosixPath(module.source.path).parts[:-1]
            )
            and module.name not in {
                name for _, reachable in scopes for name in reachable
            }
        ]
        if migration_modules:
            migration_context = DetectorContext(
                source_file=migration_modules[0].source,
                repository=repository,
            )
            unresolved.extend(
                self._extract_migrations(
                    migration_modules,
                    migration_context,
                    nodes,
                    edges,
                )
            )
        return nodes, edges, unresolved, ["python-orm"] if nodes or edges else []

    @staticmethod
    def _parse_modules(sources: list[SourceFile]) -> list[_ParsedPythonModule]:
        parsed: dict[str, _ParsedPythonModule] = {}
        for source in sources:
            if PurePosixPath(source.path).suffix.casefold() != ".py":
                continue
            try:
                tree = ast.parse(source.content)
            except SyntaxError:
                continue
            name, package = _module_name(source.path)
            if not name:
                continue
            current = parsed.get(name)
            if current is None or (
                current.source.language != "python"
                and source.language == "python"
            ):
                parsed[name] = _ParsedPythonModule(
                    source=source,
                    tree=tree,
                    name=name,
                    package=package,
                )
        return list(parsed.values())

    @staticmethod
    def _is_sqlalchemy_module(module: _ParsedPythonModule) -> bool:
        for node in ast.walk(module.tree):
            if isinstance(node, ast.Import):
                if any(alias.name.startswith("sqlalchemy") for alias in node.names):
                    return True
            elif isinstance(node, ast.ImportFrom):
                if (node.module or "").startswith("sqlalchemy"):
                    return True
            elif isinstance(node, ast.Name) and node.id in {
                "DeclarativeBase",
                "declarative_base",
                "mapped_column",
                "Mapped",
                "__tablename__",
            }:
                return True
        return False

    def _is_database_initializer(self, module: _ParsedPythonModule) -> bool:
        if not self._is_sqlalchemy_module(module):
            return False
        symbol_imports, module_imports = _ast_import_bindings(module)
        for node in ast.walk(module.tree):
            if isinstance(node, ast.Call):
                call_name = _call_name(
                    node,
                    module,
                    symbol_imports,
                    module_imports,
                )
                if (
                    _is_call_named(call_name, "create_engine", "sessionmaker")
                    or call_name.endswith(".metadata.create_all")
                ):
                    return True
            if isinstance(node, ast.Name) and node.id in {
                "DATABASE_URL",
                "DATABASE_URI",
                "CONNECTION_STRING",
            }:
                return True
        return False

    def _module_scopes(
        self,
        roots: list[_ParsedPythonModule],
        modules_by_name: dict[str, _ParsedPythonModule],
    ) -> list[tuple[_ParsedPythonModule, set[str]]]:
        all_names = set(modules_by_name)
        scopes = []
        for root in roots:
            reachable = {root.name}
            pending = [root.name]
            while pending:
                current_name = pending.pop()
                current = modules_by_name[current_name]
                for import_node in ast.walk(current.tree):
                    if not isinstance(import_node, (ast.Import, ast.ImportFrom)):
                        continue
                    targets, _ = _module_import_targets(
                        import_node,
                        current,
                        all_names,
                    )
                    for target in targets:
                        target_module = modules_by_name[target]
                        if not self._is_relevant_import(
                            target_module,
                            import_node,
                        ):
                            continue
                        if target not in reachable:
                            reachable.add(target)
                            pending.append(target)
            scopes.append((root, reachable))
        return scopes

    @staticmethod
    def _is_relevant_import(
        target: _ParsedPythonModule,
        import_node: ast.Import | ast.ImportFrom,
    ) -> bool:
        relevant_parts = {
            "db", "database", "databases", "model", "models",
            "migration", "migrations", "schema", "schemas",
        }
        target_parts = {
            part.casefold()
            for part in PurePosixPath(target.source.path).parts[:-1]
        }
        if target_parts & relevant_parts:
            return True
        if SQLAlchemyRepositoryDetector._is_sqlalchemy_module(target):
            return True
        if isinstance(import_node, ast.ImportFrom):
            return any(
                alias.name.casefold() in {"base", "modelbase", "declarativebase"}
                for alias in import_node.names
            )
        return False

    @staticmethod
    def _unresolved_local_imports(
        module: _ParsedPythonModule,
        module_names: set[str],
    ) -> list[DatabaseUnresolvedReference]:
        known_prefixes = {
            ".".join(parts[:index])
            for name in module_names
            for parts in [name.split(".")]
            for index in range(1, len(parts) + 1)
        }
        unresolved = []
        seen: set[tuple[str, int]] = set()
        for node in ast.walk(module.tree):
            if not isinstance(node, (ast.Import, ast.ImportFrom)):
                continue
            targets, attempted = _module_import_targets(
                node,
                module,
                module_names,
            )
            if targets:
                continue
            if isinstance(node, ast.ImportFrom):
                names = {alias.name.casefold() for alias in node.names}
                import_path = attempted[0] if attempted else ""
                relevant = (
                    any(part.casefold() in {"db", "database", "model", "models", "schema", "schemas"} for part in import_path.split("."))
                    or bool(names & {"base", "modelbase", "declarativebase"})
                )
            else:
                import_path = attempted[0] if attempted else ""
                relevant = any(
                    part.casefold() in {"db", "database", "model", "models", "schema", "schemas"}
                    for part in import_path.split(".")
                )
            if not relevant or not any(
                ".".join(import_path.split(".")[:index]) in known_prefixes
                for index in range(1, len(import_path.split(".")) + 1)
            ):
                continue
            line = getattr(node, "lineno", None)
            key = (import_path, line or 0)
            if key in seen:
                continue
            seen.add(key)
            unresolved.append(DatabaseUnresolvedReference(
                kind="orm-import",
                name=import_path,
                source_file=module.source.path,
                line_start=line,
                reason="A statically referenced local ORM module is not present in the analysis snapshot.",
            ))
        return unresolved

    @staticmethod
    def _database_url_line_range(
        module: _ParsedPythonModule,
    ) -> tuple[int, int] | None:
        for node in ast.walk(module.tree):
            if isinstance(node, (ast.Assign, ast.AnnAssign)):
                targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                if any(
                    isinstance(target, ast.Name)
                    and target.id in {"DATABASE_URL", "DATABASE_URI", "CONNECTION_STRING"}
                    for target in targets
                ):
                    return _line_range(node)
        return None

    @staticmethod
    def _database_identity(
        module: _ParsedPythonModule,
    ) -> tuple[str | None, str | None, str | None, bool]:
        for node in ast.walk(module.tree):
            if not isinstance(node, (ast.Assign, ast.AnnAssign)):
                continue
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            if not any(
                isinstance(target, ast.Name)
                and target.id in {"DATABASE_URL", "DATABASE_URI", "CONNECTION_STRING"}
                for target in targets
            ):
                continue
            value = node.value
            if isinstance(value, ast.Call):
                default = value.args[1] if len(value.args) > 1 else None
                if default is None:
                    default = next(
                        (
                            keyword.value
                            for keyword in value.keywords
                            if keyword.arg == "default"
                        ),
                        None,
                    )
                url = _literal_string(default)
                if url:
                    return (None, None, _technology_from_url(url), False)
            url = _literal_string(value)
            if url:
                return (*_database_url_hints(url), True)
        return (None, None, None, False)

    @staticmethod
    def _declarative_base_symbols(
        modules: Iterable[_ParsedPythonModule],
    ) -> set[tuple[str, str]]:
        modules = list(modules)
        symbols: set[tuple[str, str]] = {
            ("sqlalchemy.orm", "DeclarativeBase"),
            ("sqlalchemy.ext.declarative", "DeclarativeBase"),
        }
        class_declarations = []
        for module in modules:
            symbol_imports, module_imports = _ast_import_bindings(module)
            for node in ast.walk(module.tree):
                if isinstance(node, ast.Call) and _is_call_named(
                    _call_name(node, module, symbol_imports, module_imports),
                    "declarative_base",
                ):
                    for parent in ast.walk(module.tree):
                        if isinstance(parent, (ast.Assign, ast.AnnAssign)) and parent.value is node:
                            targets = parent.targets if isinstance(parent, ast.Assign) else [parent.target]
                            symbols.update(
                                (module.name, target.id)
                                for target in targets
                                if isinstance(target, ast.Name)
                            )
                elif isinstance(node, ast.ClassDef):
                    class_declarations.append(
                        (module, node, symbol_imports, module_imports)
                    )

        changed = True
        while changed:
            changed = False
            for module, class_node, symbol_imports, module_imports in class_declarations:
                symbol = (module.name, class_node.name)
                if symbol in symbols:
                    continue
                declares_table_name = any(
                    isinstance(statement, (ast.Assign, ast.AnnAssign))
                    and any(
                        isinstance(target, ast.Name)
                        and target.id == "__tablename__"
                        for target in (
                            statement.targets
                            if isinstance(statement, ast.Assign)
                            else [statement.target]
                        )
                    )
                    for statement in class_node.body
                )
                if declares_table_name:
                    continue
                bases = [
                    _resolved_ast_symbol(
                        base,
                        module,
                        symbol_imports,
                        module_imports,
                    )
                    for base in class_node.bases
                ]
                if any(base in symbols for base in bases if base is not None):
                    symbols.add(symbol)
                    changed = True
        return symbols

    def _models_in_module(
        self,
        module: _ParsedPythonModule,
        context: DetectorContext,
        repository: str,
        declared_bases: set[tuple[str, str]],
    ) -> tuple[list[_SqlAlchemyModel], list[DatabaseUnresolvedReference]]:
        symbol_imports, module_imports = _ast_import_bindings(module)
        class_nodes = [
            node for node in ast.walk(module.tree)
            if isinstance(node, ast.ClassDef)
        ]
        unresolved: list[DatabaseUnresolvedReference] = []
        models: list[_SqlAlchemyModel] = []
        for class_node in class_nodes:
            resolved_bases = [
                _resolved_ast_symbol(
                    base,
                    module,
                    symbol_imports,
                    module_imports,
                )
                for base in class_node.bases
            ]
            if not any(
                base in declared_bases
                for base in resolved_bases
                if base is not None
            ):
                continue
            if (module.name, class_node.name) in declared_bases:
                continue

            table_assignment = next(
                (
                    statement
                    for statement in class_node.body
                    if isinstance(statement, (ast.Assign, ast.AnnAssign))
                    and any(
                        isinstance(target, ast.Name)
                        and target.id == "__tablename__"
                        for target in (
                            statement.targets
                            if isinstance(statement, ast.Assign)
                            else [statement.target]
                        )
                    )
                ),
                None,
            )
            table_value = (
                table_assignment.value
                if table_assignment is not None
                else None
            )
            table_name = _literal_string(table_value)
            if not table_name or not _safe_identifier(table_name):
                unresolved.append(DatabaseUnresolvedReference(
                    kind="dynamic-table-name",
                    name=class_node.name,
                    source_file=module.source.path,
                    line_start=getattr(table_assignment or class_node, "lineno", None),
                    reason="The SQLAlchemy table name is not a safe, statically declared identifier.",
                ))
                continue
            schema_name = self._schema_name(class_node)
            if schema_name and not _safe_identifier(schema_name):
                unresolved.append(DatabaseUnresolvedReference(
                    kind="dynamic-schema-name",
                    name=class_node.name,
                    source_file=module.source.path,
                    line_start=getattr(table_assignment, "lineno", None),
                    reason="The SQLAlchemy schema name is not a safe static identifier.",
                ))
                continue
            class_context = DetectorContext(
                source_file=module.source,
                repository=repository,
                instance_name=context.instance_name,
                database_name=context.database_name,
                database_technology=context.database_technology,
                identity_scope=context.identity_scope,
            )
            table_node = _node(
                class_context,
                "Table",
                "sqlalchemy",
                f"{schema_name}.{table_name}" if schema_name else table_name,
                table_name,
                "orm-table",
                "sqlalchemy-ast",
                line_range=_line_range(table_assignment),
                schema_name=schema_name,
                properties={"orm_class": class_node.name},
            )
            model_node = _node(
                class_context,
                "Entity",
                "sqlalchemy",
                class_node.name,
                class_node.name,
                "orm-model",
                "sqlalchemy-ast",
                line_range=_line_range(class_node),
                schema_name=schema_name,
                properties={"table_name": table_name},
            )
            columns: list[_SqlAlchemyColumn] = []
            relationships: list[tuple[str, ast.AST]] = []
            for statement in class_node.body:
                if not isinstance(statement, (ast.Assign, ast.AnnAssign)):
                    continue
                targets = (
                    statement.targets
                    if isinstance(statement, ast.Assign)
                    else [statement.target]
                )
                attribute = next(
                    (target.id for target in targets if isinstance(target, ast.Name)),
                    None,
                )
                if not attribute or attribute.startswith("__"):
                    continue
                value = statement.value
                annotation = (
                    statement.annotation
                    if isinstance(statement, ast.AnnAssign)
                    else None
                )
                if isinstance(value, ast.Call):
                    call_name = _call_name(
                        value,
                        module,
                        symbol_imports,
                        module_imports,
                    )
                    if _is_call_named(call_name, "relationship"):
                        relationships.append((attribute, value))
                        continue
                is_mapped_annotation = self._is_mapped_annotation(
                    annotation,
                    module,
                    symbol_imports,
                    module_imports,
                )
                is_column_call = (
                    isinstance(value, ast.Call)
                    and _is_call_named(
                        _call_name(value, module, symbol_imports, module_imports),
                        "Column",
                        "mapped_column",
                    )
                )
                if not is_mapped_annotation and not is_column_call:
                    continue
                column_name = attribute
                data_type = self._column_type(
                    value if isinstance(value, ast.Call) else None,
                    annotation,
                    module,
                    symbol_imports,
                    module_imports,
                )
                primary = False
                unique = False
                required = None
                foreign_keys: list[tuple[str, ast.AST]] = []
                if isinstance(value, ast.Call):
                    column_name = self._column_name(value, attribute)
                    for keyword in value.keywords:
                        literal = _literal_string(keyword.value)
                        if keyword.arg == "primary_key":
                            primary = self._literal_bool(keyword.value) is True
                        elif keyword.arg == "unique":
                            unique = self._literal_bool(keyword.value) is True
                        elif keyword.arg == "nullable":
                            required = self._literal_bool(keyword.value) is False
                        elif keyword.arg == "name" and literal:
                            column_name = literal
                    foreign_keys.extend(
                        self._foreign_key_targets(
                            value,
                            module,
                            symbol_imports,
                            module_imports,
                        )
                    )
                if not _safe_identifier(column_name):
                    unresolved.append(DatabaseUnresolvedReference(
                        kind="dynamic-column-name",
                        name=f"{class_node.name}.{attribute}",
                        source_file=module.source.path,
                        line_start=getattr(statement, "lineno", None),
                        reason="The SQLAlchemy column name is not a safe static identifier.",
                    ))
                    continue
                column_context = class_context
                column = _SqlAlchemyColumn(
                    attribute_name=attribute,
                    column_name=column_name,
                    data_type=data_type,
                    statement=statement,
                    context=column_context,
                    primary_key=primary,
                    unique=unique,
                    required=required,
                    foreign_keys=foreign_keys,
                )
                columns.append(column)
            constraints = self._table_constraints(
                class_node,
                module,
                symbol_imports,
                module_imports,
            )
            models.append(_SqlAlchemyModel(
                module=module,
                declaration=class_node,
                class_name=class_node.name,
                table_name=table_name,
                schema_name=schema_name,
                context=class_context,
                table_node=table_node,
                model_node=model_node,
                columns=columns,
                relationships=relationships,
                constraints=constraints,
            ))
        return models, unresolved

    @staticmethod
    def _literal_bool(node: ast.AST) -> bool | None:
        try:
            value = ast.literal_eval(node)
        except (ValueError, TypeError, SyntaxError):
            return None
        return value if isinstance(value, bool) else None

    @staticmethod
    def _is_mapped_annotation(
        annotation: ast.AST | None,
        module: _ParsedPythonModule,
        symbol_imports: dict[str, tuple[str, str]],
        module_imports: dict[str, str],
    ) -> bool:
        if not isinstance(annotation, ast.Subscript):
            return False
        resolved = _resolved_ast_symbol(
            annotation.value,
            module,
            symbol_imports,
            module_imports,
        )
        return bool(resolved and resolved[1].rsplit(".", 1)[-1] == "Mapped")

    def _column_type(
        self,
        call: ast.Call | None,
        annotation: ast.AST | None,
        module: _ParsedPythonModule,
        symbol_imports: dict[str, tuple[str, str]],
        module_imports: dict[str, str],
    ) -> str | None:
        if call:
            for argument in call.args:
                if isinstance(argument, ast.Constant) and isinstance(argument.value, str):
                    continue
                if isinstance(argument, ast.Call) and _is_call_named(
                    _call_name(argument, module, symbol_imports, module_imports),
                    "ForeignKey",
                ):
                    continue
                value = _ast_text(argument)
                if value:
                    return value
        if isinstance(annotation, ast.Subscript):
            return _ast_text(annotation.slice)
        return None

    @staticmethod
    def _column_name(call: ast.Call, default: str) -> str:
        for argument in call.args:
            if isinstance(argument, ast.Constant) and isinstance(argument.value, str):
                return argument.value
            break
        return default

    def _foreign_key_targets(
        self,
        node: ast.AST,
        module: _ParsedPythonModule,
        symbol_imports: dict[str, tuple[str, str]],
        module_imports: dict[str, str],
    ) -> list[tuple[str, ast.AST]]:
        targets = []
        for child in ast.walk(node):
            if not isinstance(child, ast.Call):
                continue
            if not _is_call_named(
                _call_name(child, module, symbol_imports, module_imports),
                "ForeignKey",
            ):
                continue
            target = _literal_string(child.args[0]) if child.args else None
            if target:
                targets.append((target, child))
        return targets

    @staticmethod
    def _schema_name(class_node: ast.ClassDef) -> str | None:
        for statement in class_node.body:
            if not isinstance(statement, (ast.Assign, ast.AnnAssign)):
                continue
            targets = statement.targets if isinstance(statement, ast.Assign) else [statement.target]
            if not any(
                isinstance(target, ast.Name) and target.id == "__table_args__"
                for target in targets
            ):
                continue
            value = statement.value
            candidates = value.elts if isinstance(value, ast.Tuple) else [value]
            for candidate in candidates:
                if not isinstance(candidate, ast.Dict):
                    continue
                for key, item in zip(candidate.keys, candidate.values):
                    if _literal_string(key) == "schema":
                        return _literal_string(item)
        return None

    def _table_constraints(
        self,
        class_node: ast.ClassDef,
        module: _ParsedPythonModule,
        symbol_imports: dict[str, tuple[str, str]],
        module_imports: dict[str, str],
    ) -> list[ast.Call]:
        table_args = next(
            (
                statement.value
                for statement in class_node.body
                if isinstance(statement, (ast.Assign, ast.AnnAssign))
                and any(
                    isinstance(target, ast.Name)
                    and target.id == "__table_args__"
                    for target in (
                        statement.targets
                        if isinstance(statement, ast.Assign)
                        else [statement.target]
                    )
                )
            ),
            None,
        )
        if table_args is None:
            return []
        return [
            node for node in ast.walk(table_args)
            if isinstance(node, ast.Call)
            and _is_call_named(
                _call_name(node, module, symbol_imports, module_imports),
                "UniqueConstraint",
                "PrimaryKeyConstraint",
                "ForeignKeyConstraint",
                "Index",
            )
        ]

    def _emit_model_graph(
        self,
        models: list[_SqlAlchemyModel],
        nodes: list[DatabaseNode],
        edges: list[DatabaseEdge],
        unresolved: list[DatabaseUnresolvedReference],
    ) -> None:
        if not models:
            return
        by_table: dict[tuple[str | None, str], list[_SqlAlchemyModel]] = {}
        by_class: dict[str, list[_SqlAlchemyModel]] = {}
        columns_by_model: dict[int, dict[str, _SqlAlchemyColumn]] = {}

        for model in models:
            by_table.setdefault((model.schema_name, model.table_name), []).append(model)
            by_class.setdefault(model.class_name, []).append(model)
            nodes.extend([model.table_node, model.model_node])
            edges.append(_edge(
                model.context,
                model.model_node.id,
                model.table_node.id,
                "MAPS_TO",
                "sqlalchemy",
                model.table_name,
                "orm-table",
                "sqlalchemy-ast",
                line_range=_line_range(model.declaration),
            ))
            columns: dict[str, _SqlAlchemyColumn] = {}
            qualified_table = (
                f"{model.schema_name}.{model.table_name}"
                if model.schema_name
                else model.table_name
            )
            for column in model.columns:
                physical = _node(
                    column.context,
                    "Column",
                    "sqlalchemy",
                    f"{qualified_table}.{column.column_name}",
                    column.column_name,
                    "orm-field",
                    "sqlalchemy-ast",
                    line_range=_line_range(column.statement),
                    schema_name=model.schema_name,
                    data_type=column.data_type,
                    required=column.required,
                    is_primary_key=column.primary_key,
                    is_unique=column.unique,
                )
                logical = _node(
                    column.context,
                    "Field",
                    "sqlalchemy",
                    f"{model.class_name}.{column.attribute_name}",
                    column.attribute_name,
                    "orm-field",
                    "sqlalchemy-ast",
                    line_range=_line_range(column.statement),
                    schema_name=model.schema_name,
                    data_type=column.data_type,
                    required=column.required,
                    is_primary_key=column.primary_key,
                    is_unique=column.unique,
                )
                column.node = physical
                nodes.extend([physical, logical])
                edges.append(_edge(
                    column.context,
                    model.table_node.id,
                    physical.id,
                    "HAS_COLUMN",
                    "sqlalchemy",
                    column.attribute_name,
                    "orm-field",
                    "sqlalchemy-ast",
                    line_range=_line_range(column.statement),
                ))
                edges.append(_edge(
                    column.context,
                    model.model_node.id,
                    logical.id,
                    "HAS_FIELD",
                    "sqlalchemy",
                    column.attribute_name,
                    "orm-field",
                    "sqlalchemy-ast",
                    line_range=_line_range(column.statement),
                ))
                if column.primary_key:
                    edges.append(_edge(
                        column.context,
                        model.table_node.id,
                        physical.id,
                        "PRIMARY_KEY",
                        "sqlalchemy",
                        column.attribute_name,
                        "orm-constraint",
                        "sqlalchemy-ast",
                        line_range=_line_range(column.statement),
                    ))
                columns[column.attribute_name] = column
                columns[column.column_name] = column
            columns_by_model[id(model)] = columns

        for model in models:
            columns = columns_by_model[id(model)]
            primary_columns = [
                column for column in model.columns if column.primary_key
            ]
            for constraint in model.constraints:
                module = model.module
                symbol_imports, module_imports = _ast_import_bindings(module)
                name = _call_name(
                    constraint,
                    module,
                    symbol_imports,
                    module_imports,
                ).rsplit(".", 1)[-1]
                line_range = _line_range(constraint)
                if name in {"PrimaryKeyConstraint", "UniqueConstraint"}:
                    constraint_columns = [
                        _literal_string(argument)
                        for argument in constraint.args
                    ]
                    constraint_columns = [
                        value for value in constraint_columns
                        if value and _safe_identifier(value)
                    ]
                    if name == "PrimaryKeyConstraint":
                        for column_name in constraint_columns:
                            if column_name in columns:
                                columns[column_name].primary_key = True
                                columns[column_name].node.is_primary_key = True
                        primary_columns = [
                            column for column in model.columns
                            if column.primary_key
                        ]
                    else:
                        for column_name in constraint_columns:
                            if column_name in columns:
                                columns[column_name].unique = True
                                columns[column_name].node.is_unique = True
                    self._emit_constraint(
                        model,
                        constraint,
                        constraint_columns,
                        "primary_key" if name == "PrimaryKeyConstraint" else "unique",
                        nodes,
                        edges,
                    )
                elif name == "ForeignKeyConstraint":
                    if len(constraint.args) >= 2:
                        local_names = self._literal_string_list(constraint.args[0])
                        target_names = self._literal_string_list(constraint.args[1])
                        for local_name, target_name in zip(local_names, target_names):
                            local_column = columns.get(local_name)
                            if local_column:
                                self._emit_foreign_key(
                                    model,
                                    local_column,
                                    target_name,
                                    constraint,
                                    models,
                                    by_table,
                                    edges,
                                    unresolved,
                                )
                    self._emit_constraint(
                        model,
                        constraint,
                        self._literal_string_list(constraint.args[0]) if constraint.args else [],
                        "foreign_key",
                        nodes,
                        edges,
                    )
                elif name == "Index":
                    index_name = (
                        _literal_string(constraint.args[0])
                        if constraint.args else None
                    ) or f"{model.table_name}_index_{constraint.lineno}"
                    if not _safe_identifier(index_name):
                        index_name = f"{model.table_name}_index_{constraint.lineno}"
                    index_columns = [
                        self._index_column_name(argument)
                        for argument in constraint.args[1:]
                    ]
                    index_columns = [
                        value for value in index_columns
                        if value and _safe_identifier(value)
                    ]
                    unique = any(
                        keyword.arg == "unique"
                        and self._literal_bool(keyword.value) is True
                        for keyword in constraint.keywords
                    )
                    index_node = _node(
                        model.context,
                        "Index",
                        "sqlalchemy",
                        f"{model.table_name}.{index_name}",
                        index_name,
                        "orm-index",
                        "sqlalchemy-ast",
                        line_range=line_range,
                        schema_name=model.schema_name,
                        is_unique=unique,
                        properties={"columns": index_columns},
                    )
                    nodes.append(index_node)
                    edges.append(_edge(
                        model.context,
                        model.table_node.id,
                        index_node.id,
                        "CONTAINS",
                        "sqlalchemy",
                        index_name,
                        "orm-index",
                        "sqlalchemy-ast",
                        line_range=line_range,
                    ))
                    for column_name in index_columns:
                        column = columns.get(column_name)
                        if column and column.node:
                            edges.append(_edge(
                                model.context,
                                index_node.id,
                                column.node.id,
                                "CONTAINS",
                                "sqlalchemy",
                                column_name,
                                "orm-index",
                                "sqlalchemy-ast",
                                line_range=line_range,
                            ))

            if primary_columns:
                self._emit_constraint(
                    model,
                    None,
                    [column.column_name for column in primary_columns],
                    "primary_key",
                    nodes,
                    edges,
                    composite=len(primary_columns) > 1,
                )
            for column in model.columns:
                for target, declaration in column.foreign_keys or []:
                    self._emit_foreign_key(
                        model,
                        column,
                        target,
                        declaration,
                        models,
                        by_table,
                        edges,
                        unresolved,
                    )

        for model in models:
            for attribute, relationship_call in model.relationships:
                target_name = (
                    _literal_string(relationship_call.args[0])
                    if relationship_call.args
                    else None
                )
                if target_name is None and relationship_call.args:
                    if isinstance(relationship_call.args[0], ast.Name):
                        target_name = relationship_call.args[0].id
                candidates = (
                    by_class.get(target_name or "", [])
                    or [
                        candidate
                        for candidate in models
                        if candidate.table_name == target_name
                    ]
                )
                line_range = _line_range(relationship_call)
                if len(candidates) != 1:
                    unresolved.append(DatabaseUnresolvedReference(
                        kind="orm-relationship",
                        name=f"{model.class_name}.{attribute}",
                        source_file=model.module.source.path,
                        line_start=line_range[0],
                        reason=(
                            "The explicitly declared SQLAlchemy relationship target "
                            "could not be resolved uniquely."
                        ),
                    ))
                    continue
                target = candidates[0]
                edges.append(_edge(
                    model.context,
                    model.table_node.id,
                    target.table_node.id,
                    "REFERENCES",
                    "sqlalchemy",
                    _ast_text(relationship_call),
                    "orm-relationship",
                    "sqlalchemy-ast",
                    line_range=line_range,
                ))

    def _emit_constraint(
        self,
        model: _SqlAlchemyModel,
        declaration: ast.Call | None,
        columns: list[str],
        constraint_type: str,
        nodes: list[DatabaseNode],
        edges: list[DatabaseEdge],
        composite: bool | None = None,
    ) -> None:
        columns = [column for column in columns if _safe_identifier(column)]
        if not columns:
            return
        name = None
        if declaration:
            name = next(
                (
                    _literal_string(keyword.value)
                    for keyword in declaration.keywords
                    if keyword.arg == "name"
                ),
                None,
            )
        if name and not _safe_identifier(name):
            name = None
        label = f"{model.table_name}.{name or constraint_type}"
        line_range = _line_range(declaration) if declaration else _line_range(model.declaration)
        node = _node(
            model.context,
            "Constraint",
            "sqlalchemy",
            label,
            name or constraint_type,
            "orm-constraint",
            "sqlalchemy-ast",
            line_range=line_range,
            schema_name=model.schema_name,
            properties={
                "constraint_type": constraint_type,
                "columns": columns,
                "composite": len(columns) > 1 if composite is None else composite,
            },
        )
        nodes.append(node)
        edges.append(_edge(
            model.context,
            model.table_node.id,
            node.id,
            "CONTAINS",
            "sqlalchemy",
            name or constraint_type,
            "orm-constraint",
            "sqlalchemy-ast",
            line_range=line_range,
        ))
        column_index = {
            column.column_name: column
            for column in model.columns
        }
        column_index.update({
            column.attribute_name: column
            for column in model.columns
        })
        edge_type = "PRIMARY_KEY" if constraint_type == "primary_key" else "CONTAINS"
        for column_name in columns:
            column = column_index.get(column_name)
            if column and column.node:
                edges.append(_edge(
                    model.context,
                    node.id,
                    column.node.id,
                    edge_type,
                    "sqlalchemy",
                    column_name,
                    "orm-constraint",
                    "sqlalchemy-ast",
                    line_range=line_range,
                ))

    def _emit_foreign_key(
        self,
        model: _SqlAlchemyModel,
        local_column: _SqlAlchemyColumn,
        target_name: str,
        declaration: ast.AST,
        models: list[_SqlAlchemyModel],
        by_table: dict[tuple[str | None, str], list[_SqlAlchemyModel]],
        edges: list[DatabaseEdge],
        unresolved: list[DatabaseUnresolvedReference],
    ) -> None:
        parts = [part.strip(' `"\'' ) for part in target_name.split(".")]
        target_schema = None
        if len(parts) == 2:
            target_table, target_column_name = parts
        elif len(parts) == 3:
            target_schema, target_table, target_column_name = parts
        else:
            unresolved.append(DatabaseUnresolvedReference(
                kind="foreign-key-target",
                name=target_name if all(_safe_identifier(part) for part in parts) else "<redacted>",
                source_file=model.module.source.path,
                line_start=getattr(declaration, "lineno", None),
                reason="The SQLAlchemy foreign-key target is not a statically qualified table and column.",
            ))
            return
        if not all(
            _safe_identifier(part)
            for part in (target_table, target_column_name)
        ) or (target_schema and not _safe_identifier(target_schema)):
            unresolved.append(DatabaseUnresolvedReference(
                kind="foreign-key-target",
                name="<redacted>",
                source_file=model.module.source.path,
                line_start=getattr(declaration, "lineno", None),
                reason="The SQLAlchemy foreign-key target contains an unsafe identifier.",
            ))
            return
        targets = by_table.get((target_schema, target_table), [])
        if target_schema is None:
            targets = [
                candidate for candidate in models
                if candidate.table_name == target_table
            ]
        if len(targets) != 1:
            unresolved.append(DatabaseUnresolvedReference(
                kind="foreign-key-target",
                name=target_name,
                source_file=model.module.source.path,
                line_start=getattr(declaration, "lineno", None),
                reason="The SQLAlchemy foreign-key table target could not be resolved uniquely.",
            ))
            return
        target_model = targets[0]
        target_column = next(
            (
                column for column in target_model.columns
                if column.column_name == target_column_name
                or column.attribute_name == target_column_name
            ),
            None,
        )
        if target_column is None or local_column.node is None or target_column.node is None:
            unresolved.append(DatabaseUnresolvedReference(
                kind="foreign-key-target",
                name=target_name,
                source_file=model.module.source.path,
                line_start=getattr(declaration, "lineno", None),
                reason="The SQLAlchemy foreign-key column target was not declared in the resolved model.",
            ))
            return
        line_range = _line_range(declaration)
        edges.append(_edge(
            model.context,
            model.table_node.id,
            target_model.table_node.id,
            "REFERENCES",
            "sqlalchemy",
            target_name,
            "orm-foreign-key",
            "sqlalchemy-ast",
            line_range=line_range,
        ))
        edges.append(_edge(
            model.context,
            local_column.node.id,
            target_column.node.id,
            "FOREIGN_KEY",
            "sqlalchemy",
            target_name,
            "orm-foreign-key",
            "sqlalchemy-ast",
            cardinality="many-to-one",
            line_range=line_range,
        ))

    @staticmethod
    def _literal_string_list(node: ast.AST) -> list[str]:
        try:
            value = ast.literal_eval(node)
        except (ValueError, TypeError, SyntaxError):
            return []
        if isinstance(value, (list, tuple)):
            return [item for item in value if isinstance(item, str)]
        return []

    @staticmethod
    def _index_column_name(node: ast.AST) -> str | None:
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            return node.value
        if isinstance(node, ast.Name):
            return node.id
        if isinstance(node, ast.Attribute):
            return node.attr
        return None

    def _extract_migrations(
        self,
        modules: list[_ParsedPythonModule],
        context: DetectorContext,
        nodes: list[DatabaseNode],
        edges: list[DatabaseEdge],
    ) -> list[DatabaseUnresolvedReference]:
        unresolved: list[DatabaseUnresolvedReference] = []
        seen: set[tuple[str, str, str, int]] = set()
        for module in modules:
            module_context = DetectorContext(
                source_file=module.source,
                repository=context.repository,
                instance_name=context.instance_name,
                database_name=context.database_name,
                database_technology=context.database_technology,
                identity_scope=context.identity_scope,
            )
            symbol_imports, module_imports = _ast_import_bindings(module)

            def emit(
                table_name: str | None,
                columns_node: ast.AST | None,
                env: dict[str, object],
                table_node: ast.AST,
                column_line_range: tuple[int, int] | None = None,
            ) -> None:
                entries = self._dict_entries(columns_node, env)
                table = table_name.strip("`\"") if table_name else None
                if not table or entries is None:
                    unresolved.append(DatabaseUnresolvedReference(
                        kind="dynamic-schema-migration",
                        name=table_name or "dynamic table",
                        source_file=module.source.path,
                        line_start=getattr(table_node, "lineno", None),
                        reason="The table or column mapping in this schema update is not statically resolvable.",
                    ))
                    return
                schema_name = None
                if "." in table:
                    schema_name, table = table.rsplit(".", 1)
                if (
                    not _safe_identifier(table)
                    or (schema_name and not _safe_identifier(schema_name))
                ):
                    unresolved.append(DatabaseUnresolvedReference(
                        kind="dynamic-schema-migration",
                        name="<redacted>",
                        source_file=module.source.path,
                        line_start=getattr(table_node, "lineno", None),
                        reason="The table identity in this schema update is not a safe static identifier.",
                    ))
                    return
                qualified_table = f"{schema_name}.{table}" if schema_name else table
                table_key = (module.source.path, qualified_table, "table", getattr(table_node, "lineno", 0))
                if table_key not in seen:
                    nodes.append(_node(
                        module_context,
                        "Table",
                        "sqlalchemy",
                        qualified_table,
                        table,
                        "schema-migration",
                        "sqlalchemy-migration-ast",
                        line_range=_line_range(table_node),
                        schema_name=schema_name,
                    ))
                    seen.add(table_key)
                table_graph_node = _node(
                    module_context,
                    "Table",
                    "sqlalchemy",
                    qualified_table,
                    table,
                    "schema-migration",
                    "sqlalchemy-migration-ast",
                    line_range=_line_range(table_node),
                    schema_name=schema_name,
                )
                for column_key, column_node in entries:
                    column_name = _literal_string(column_key)
                    data_type = self._safe_sql_type(self._static_value(column_node, env))
                    if not column_name or not _safe_identifier(column_name) or not data_type:
                        unresolved.append(DatabaseUnresolvedReference(
                            kind="dynamic-schema-column",
                            name=(
                                f"{qualified_table}.{column_name}"
                                if column_name and _safe_identifier(column_name)
                                else f"{qualified_table}.<unresolved>"
                            ),
                            source_file=module.source.path,
                            line_start=getattr(column_key, "lineno", None),
                            reason="A migration column name or SQL type is not a safe static declaration.",
                        ))
                        continue
                    identity = (
                        module.source.path,
                        qualified_table,
                        column_name,
                        getattr(column_key, "lineno", 0),
                    )
                    if identity in seen:
                        continue
                    column = _node(
                        module_context,
                        "Column",
                        "sqlalchemy",
                        f"{qualified_table}.{column_name}",
                        column_name,
                        "schema-migration",
                        "sqlalchemy-migration-ast",
                        line_range=column_line_range or (
                            getattr(column_key, "lineno", 1),
                            getattr(column_node, "end_lineno", getattr(column_node, "lineno", 1)),
                        ),
                        schema_name=schema_name,
                        data_type=data_type,
                    )
                    nodes.append(column)
                    edges.append(_edge(
                        module_context,
                        table_graph_node.id,
                        column.id,
                        "HAS_COLUMN",
                        "sqlalchemy",
                        column_name,
                        "schema-migration",
                        "sqlalchemy-migration-ast",
                        line_range=column_line_range or (
                            getattr(column_key, "lineno", 1),
                            getattr(column_node, "end_lineno", getattr(column_node, "lineno", 1)),
                        ),
                    ))
                    seen.add(identity)

            def scan(statement: ast.stmt, env: dict[str, object]) -> None:
                if isinstance(statement, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    if statement.name == "_ensure_table_columns":
                        return
                    local_env = dict(env)
                    for child in statement.body:
                        scan(child, local_env)
                    return
                if isinstance(statement, ast.For):
                    iterator = statement.iter
                    mapping_node = None
                    if isinstance(iterator, ast.Call) and isinstance(iterator.func, ast.Attribute) and iterator.func.attr == "items":
                        mapping_node = iterator.func.value
                    entries = self._dict_entries(mapping_node, env) if mapping_node else None
                    if entries is not None and isinstance(statement.target, (ast.Tuple, ast.List)) and len(statement.target.elts) == 2:
                        table_target, columns_target = statement.target.elts
                        for key_node, value_node in entries:
                            loop_env = dict(env)
                            if isinstance(table_target, ast.Name):
                                loop_env[table_target.id] = key_node
                            if isinstance(columns_target, ast.Name):
                                loop_env[columns_target.id] = value_node
                            for child in statement.body:
                                scan(child, loop_env)
                    else:
                        for child in statement.body:
                            scan(child, dict(env))
                    for child in statement.orelse:
                        scan(child, dict(env))
                    return
                if isinstance(statement, (ast.Assign, ast.AnnAssign)):
                    value_node = statement.value
                    if value_node is not None:
                        targets = statement.targets if isinstance(statement, ast.Assign) else [statement.target]
                        for target in targets:
                            if isinstance(target, ast.Name):
                                env[target.id] = value_node

                for call in self._calls_in_statement(statement):
                    name = _call_name(
                        call,
                        module,
                        symbol_imports,
                        module_imports,
                    ).rsplit(".", 1)[-1]
                    if name == "_ensure_table_columns" and len(call.args) >= 3:
                        table_name = self._static_string(call.args[1], env)
                        table_evidence = (
                            env.get(call.args[1].id)
                            if isinstance(call.args[1], ast.Name)
                            and isinstance(env.get(call.args[1].id), ast.AST)
                            else call.args[1]
                        )
                        emit(table_name, call.args[2], env, table_evidence)
                    elif name in {"text", "execute"} and call.args:
                        value = _literal_string(call.args[0])
                        if value:
                            alter = re.search(
                                r"(?is)\bALTER\s+TABLE\s+([`\"A-Za-z0-9_.-]+)\s+ADD\s+(?:COLUMN\s+)?([`\"A-Za-z0-9_-]+)\s+([A-Za-z][A-Za-z0-9_]*(?:\s*\([^)]*\))?)",
                                value,
                            )
                            if alter:
                                table_name, column_name, data_type = (
                                    part.strip('`" ')
                                    for part in alter.groups()
                                )
                                emit(
                                    table_name,
                                    ast.Dict(
                                        keys=[ast.Constant(value=column_name)],
                                        values=[ast.Constant(value=data_type)],
                                    ),
                                    {},
                                    call.args[0],
                                    _line_range(call.args[0]),
                                )
                        elif isinstance(call.args[0], ast.JoinedStr) and "ALTER TABLE" in _ast_text(call.args[0]).upper():
                            unresolved.append(DatabaseUnresolvedReference(
                                kind="dynamic-schema-migration",
                                name="ALTER TABLE",
                                source_file=module.source.path,
                                line_start=getattr(call.args[0], "lineno", None),
                                reason="Dynamic SQL interpolation was not evaluated.",
                            ))
                for child in ast.iter_child_nodes(statement):
                    if isinstance(child, ast.stmt):
                        scan(child, dict(env))

            for statement in module.tree.body:
                scan(statement, {})
        return unresolved

    @staticmethod
    def _calls_in_statement(statement: ast.stmt) -> list[ast.Call]:
        calls = []

        def visit(node: ast.AST) -> None:
            if isinstance(node, ast.stmt):
                return
            if isinstance(node, ast.Call):
                calls.append(node)
            for child in ast.iter_child_nodes(node):
                visit(child)

        for child in ast.iter_child_nodes(statement):
            visit(child)
        return calls

    @staticmethod
    def _static_value(node: ast.AST | None, env: dict[str, object]) -> object:
        if node is None:
            return None
        if isinstance(node, ast.Name):
            value = env.get(node.id)
            if isinstance(value, ast.AST):
                return SQLAlchemyRepositoryDetector._static_value(value, env)
            return value
        if isinstance(node, ast.Constant):
            return node.value
        return node

    def _static_string(self, node: ast.AST, env: dict[str, object]) -> str | None:
        value = self._static_value(node, env)
        return value if isinstance(value, str) else None

    @staticmethod
    def _dict_entries(
        node: ast.AST | None,
        env: dict[str, object],
    ) -> list[tuple[ast.AST, ast.AST]] | None:
        if isinstance(node, ast.Name):
            node = env.get(node.id) if isinstance(env.get(node.id), ast.AST) else None
        if not isinstance(node, ast.Dict):
            return None
        if any(key is None for key in node.keys):
            return None
        return list(zip(node.keys, node.values))

    @staticmethod
    def _safe_sql_type(value: object) -> str | None:
        if not isinstance(value, str):
            return None
        candidate = value.strip()
        if len(candidate) > 80 or not re.fullmatch(
            r"[A-Za-z][A-Za-z0-9_]*(?:\s*\(\s*[A-Za-z0-9_,\s]+\s*\))?(?:\s+(?:UNSIGNED|ZEROFILL))?",
            candidate,
        ):
            return None
        return candidate


class DocumentDetector:
    technology = "document-database"
    category = "document"
    support_level = "partial"
    supported_artifacts = [".js", ".jsx", ".ts", ".tsx", ".py", "package.json"]
    extracted = ["Mongoose schemas", "MongoEngine/Beanie/PyMongo collection hints", "Firestore collections", "DynamoDB declarations"]
    limitations = ["Dynamic collection and document names are unresolved", "Firestore nested structures are partial"]

    def detect(self, context):
        source = context.source_file.content
        path = context.source_file.path.lower()
        lower = source.lower()
        nodes: list[DatabaseNode] = []
        edges: list[DatabaseEdge] = []
        unresolved: list[DatabaseUnresolvedReference] = []

        mongoose = re.finditer(r"(?:const\s+\w+\s*=|new\s+)?(?:mongoose\.)?Schema\s*\(\s*\{(.*?)\}\s*(?:,\s*\{.*?\})?\)", source, re.I | re.S)
        for match in mongoose:
            name_match = re.search(r"(?:mongoose\.)?model\s*\(\s*[\"'`]([^\"'`]+)", source[match.end():])
            collection = name_match.group(1) if name_match else "mongoose-dynamic"
            technology = "mongodb"
            collection_node = _node(context, "Collection", technology, collection, match.group(0), "mongoose-schema", "mongoose-regex")
            nodes.append(collection_node)
            for field_match in re.finditer(r"^\s*([A-Za-z_$][\w$]*)\s*:\s*(.+?)\s*,?\s*$", match.group(1), re.M):
                field_name = field_match.group(1)
                declaration = field_match.group(2)
                if field_name in {"required", "default", "unique", "type"}:
                    continue
                data_type_match = re.search(r"\b(?:type\s*:\s*)?(String|Number|Boolean|Date|ObjectId|Buffer|Decimal128|Mixed|Map|Schema\.Types\.[A-Za-z]+)\b", declaration)
                data_type = data_type_match.group(1) if data_type_match else ("EmbeddedDocument" if declaration.strip().startswith("{") else "dynamic")
                required = bool(re.search(r"\brequired\s*:\s*true\b", declaration, re.I))
                field = _node(context, "Field", technology, f"{collection}.{field_name}", field_match.group(0), "mongoose-field", "mongoose-regex", data_type=data_type, required=required)
                nodes.append(field)
                edges.append(_edge(context, collection_node.id, field.id, "HAS_FIELD", technology, field_match.group(0), "mongoose-field", "mongoose-regex"))
                declaration_trimmed = declaration.strip()
                if (
                    declaration_trimmed.startswith("{")
                    and "ref:" not in declaration_trimmed.lower()
                    and not re.search(r"\btype\s*:", declaration_trimmed, re.I)
                    or re.search(r"\b(?:Schema|schema)\b", declaration_trimmed)
                    and "type:" not in declaration_trimmed.lower()
                ):
                    embedded = _node(
                        context,
                        "Document",
                        technology,
                        f"{collection}.{field_name}",
                        field_match.group(0),
                        "mongoose-embedded",
                        "mongoose-regex",
                        properties={"embed_type": "embedded"},
                    )
                    nodes.append(embedded)
                    edges.append(_edge(context, collection_node.id, embedded.id, "EMBEDS", technology, field_match.group(0), "mongoose-embedded", "mongoose-regex"))
                if re.search(r"\[\s*[A-Za-z_$][\w$]*\s*\]|Array\.", declaration_trimmed):
                    field.properties["array"] = True
                ref_match = re.search(r"\bref\s*:\s*[\"']([A-Za-z_$][\w$]*)[\"']", declaration_trimmed, re.I)
                if ref_match:
                    target = _node(
                        context,
                        "Collection",
                        technology,
                        ref_match.group(1),
                        field_match.group(0),
                        "mongoose-reference",
                        "mongoose-reference-regex",
                    )
                    nodes.append(target)
                    edges.append(_edge(context, field.id, target.id, "REFERENCES", technology, field_match.group(0), "mongoose-reference", "mongoose-reference-regex", cardinality="many-to-one"))
            if collection == "mongoose-dynamic":
                unresolved.append(DatabaseUnresolvedReference(kind="collection-name", name=collection, source_file=path, line_start=_line(source, match.group(0))[0], reason="Mongoose model name was not found adjacent to this schema.", confidence="low"))

        for marker, technology, kind in (
            (r"\bcreate_collection\s*\(\s*[\"'`]([^\"'`]+)", "mongodb", "Collection"),
            (r"\bmongo\.db\s*\[\s*[\"'`]([^\"'`]+)", "mongodb", "Collection"),
            (r"collection\s*\(\s*[\"'`]([^\"'`]+)", "firestore", "Collection"),
            (r"db\.collection\s*\(\s*[\"'`]([^\"'`]+)", "mongodb", "Collection"),
            (r"firestore\.(?:collection|collectionGroup)\s*\(\s*[\"'`]([^\"'`]+)", "firestore", "Collection"),
        ):
            for match in re.finditer(marker, source, re.I):
                name = match.group(1)
                node = _node(context, kind, technology, name, match.group(0), "document-access", "document-access-regex")
                nodes.append(node)

        for population in re.finditer(r"\.populate\s*\(\s*[\"']([A-Za-z_$][\w$]*)[\"']", source, re.I):
            field_name = population.group(1)
            unresolved.append(DatabaseUnresolvedReference(
                kind="mongoose-population",
                name=field_name,
                source_file=context.source_file.path,
                line_start=_line(source, population.group(0))[0],
                reason="Population is explicit, but target collection resolution requires model context.",
                confidence="medium",
            ))

        for match in re.finditer(r"db\.collection\s*\(\s*([A-Za-z_$][\w$]*)\s*\)", source, re.I):
            unresolved.append(DatabaseUnresolvedReference(
                kind="collection-name",
                name=match.group(1),
                source_file=context.source_file.path,
                line_start=_line(source, match.group(0))[0],
                reason="Dynamic collection name could not be resolved statically.",
                confidence="low",
            ))

        if (
            re.search(r"\b(?:table|dynamodb)\s*\.(?:table|create_table)", lower, re.I)
            or "tablename" in lower
            or "keyschema" in lower
        ):
            for match in re.finditer(r"TableName\s*[=:]\s*[\"'`]([^\"'`]+)", source):
                nodes.append(_node(context, "Table", "dynamodb", match.group(1), match.group(0), "dynamodb-declaration", "dynamodb-regex"))
            for match in re.finditer(r"\b(?:dynamodb\.)?Table\s*\(\s*[\"'`]([^\"'`]+)", source, re.I):
                nodes.append(_node(context, "Table", "dynamodb", match.group(1), match.group(0), "dynamodb-declaration", "dynamodb-regex"))
            key_schema = re.findall(
                r"KeySchema\s*[=:]\s*\[(.*?)\]",
                source,
                re.I | re.S,
            )
            table_name_match = re.search(r"(?:TableName|table_name)\s*[=:]\s*[\"'`]([^\"'`]+)", source, re.I)
            table_name = table_name_match.group(1) if table_name_match else "dynamodb-table"
            table_node = next(
                (node for node in nodes if node.node_type == "Table" and node.technology == "dynamodb"),
                None,
            )
            for block in key_schema:
                for key_match in re.finditer(r"[\"']?AttributeName[\"']?\s*[:=]\s*[\"'`]([^\"'`]+)", block, re.I):
                    key_name = key_match.group(1)
                    is_partition = bool(re.search(r"[\"']?KeyType[\"']?\s*[:=]\s*[\"'`]HASH[\"'`]", block[max(0, key_match.start() - 100):key_match.end() + 100], re.I))
                    is_sort = bool(re.search(r"[\"']?KeyType[\"']?\s*[:=]\s*[\"'`]RANGE[\"'`]", block[max(0, key_match.start() - 100):key_match.end() + 100], re.I))
                    field = _node(
                        context,
                        "Field",
                        "dynamodb",
                        f"{table_name}.{key_name}",
                        key_match.group(0),
                        "dynamodb-key-schema",
                        "dynamodb-regex",
                        is_partition_key=is_partition,
                        is_clustering_key=is_sort,
                    )
                    nodes.append(field)
                    if table_node:
                        edges.append(_edge(context, table_node.id, field.id, "HAS_FIELD", "dynamodb", key_match.group(0), "dynamodb-key-schema", "dynamodb-regex"))
                        if is_partition:
                            edges.append(_edge(context, table_node.id, field.id, "PARTITIONED_BY", "dynamodb", key_match.group(0), "dynamodb-key-schema", "dynamodb-regex"))
                        if is_sort:
                            edges.append(_edge(context, table_node.id, field.id, "CLUSTERED_BY", "dynamodb", key_match.group(0), "dynamodb-key-schema", "dynamodb-regex"))
        return nodes, edges, [], unresolved


class GraphDatabaseDetector:
    technology = "graph-database"
    category = "graph"
    support_level = "partial"
    supported_artifacts = [".cypher", ".cql", ".py", ".js", ".ts", ".java"]
    extracted = ["Cypher node labels", "relationship types", "MATCH patterns", "constraints", "indexes"]
    limitations = ["Runtime-created graph properties are unresolved", "Amazon Neptune format-specific parsing is partial"]

    def detect(self, context):
        source = context.source_file.content
        lower = source.lower()
        if not any(marker in lower for marker in ("neo4j", "cypher", "match (", "create (", "amazon neptune")):
            return [], [], [], []
        technology = "neo4j" if "neo4j" in lower or "cypher" in lower or "match (" in lower else "neptune"
        nodes: list[DatabaseNode] = []
        edges: list[DatabaseEdge] = []
        unresolved: list[DatabaseUnresolvedReference] = []
        labels = set(re.findall(r"\(\s*\w*\s*:\s*([A-Za-z_][\w]*)", source))
        for label in sorted(labels):
            label_node = _node(context, "NodeLabel", technology, label, f":{label}", "cypher-label", "cypher-regex")
            property_match = re.search(r"\([^)]*:\s*" + re.escape(label) + r"\s*\{([^}]*)\}", source, re.I)
            if property_match:
                label_node.properties = {
                    key.strip(): value.strip()
                    for key, value in re.findall(r"([A-Za-z_]\w*)\s*:\s*([^,}]+)", property_match.group(1))
                }
            nodes.append(label_node)
        for match in re.finditer(r"(?:match|create)\s*\([^)]*:\s*([A-Za-z_]\w*)[^)]*\)-?\[?[^]]*:\s*([A-Za-z_]\w*)[^\]]*\]?->?\([^)]*:\s*([A-Za-z_]\w*)", source, re.I | re.S):
            source_label, relationship, target_label = match.groups()
            source_node = next((node for node in nodes if node.label == source_label), None)
            target_node = next((node for node in nodes if node.label == target_label), None)
            if not source_node:
                source_node = _node(context, "NodeLabel", technology, source_label, match.group(0), "cypher-pattern", "cypher-regex")
                nodes.append(source_node)
            if not target_node:
                target_node = _node(context, "NodeLabel", technology, target_label, match.group(0), "cypher-pattern", "cypher-regex")
                nodes.append(target_node)
            pattern_text = match.group(0)
            direction = "outgoing"
            if "<-" in pattern_text:
                direction = "incoming"
                source_node, target_node = target_node, source_node
            properties_match = re.search(r"\[[^:]*:\s*" + re.escape(relationship) + r"\s*\{([^}]*)\}\]", pattern_text, re.I)
            properties = {}
            if properties_match:
                properties = {
                    key.strip(): value.strip()
                    for key, value in re.findall(r"([A-Za-z_]\w*)\s*:\s*([^,}]+)", properties_match.group(1))
                }
            edge = _edge(context, source_node.id, target_node.id, relationship, technology, pattern_text, "cypher-pattern", "cypher-regex")
            edge.properties = {
                "direction": direction,
                **properties,
            }
            edges.append(edge)
        return nodes, edges, [], unresolved


class RedisDetector:
    technology = "redis"
    category = "key-value"
    support_level = "partial"
    supported_artifacts = [".py", ".js", ".ts", ".java", ".go", ".rb", "docker-compose", "redis config"]
    extracted = ["explicit key literals", "key namespaces", "TTL declarations", "Redis data structure hints"]
    limitations = ["Dynamic and formatted keys are unresolved", "Redis access patterns cannot prove full key topology"]

    def detect(self, context):
        source = context.source_file.content
        if not re.search(r"\b(?:redis|Redis|ioredis|createClient)\b", source):
            return [], [], [], []
        nodes: list[DatabaseNode] = []
        unresolved: list[DatabaseUnresolvedReference] = []
        key_literals = set(re.findall(r"(?:set|setex|hset|sadd|lpush|rpush|get|del|exists)\s*\(\s*[`\"']([^`\"'${]+)", source, re.I))
        key_literals.update(re.findall(r"[`\"']([A-Za-z][\w:-]*:[A-Za-z*][\w:*.-]*)[`\"']", source))
        for key in sorted(key for key in key_literals if key):
            nodes.append(_node(context, "KeyPattern", "redis", key, key, "redis-key", "redis-key-regex"))
            ttl_match = re.search(
                rf"(?:setex)\s*\(\s*[`\"']{re.escape(key)}[`\"']\s*,\s*(\d+)",
                source,
                re.I,
            )
            if ttl_match:
                nodes.append(_node(context, "KeyPattern", "redis", f"{key}#ttl={ttl_match.group(1)}", ttl_match.group(0), "redis-ttl", "redis-ttl-regex"))
        for dynamic in re.findall(r"(?:set|get|hset)\s*\(\s*([A-Za-z_$][\w$]*(?:\s*\+\s*[^\),]+)?)", source, re.I):
            if "${" in dynamic or "+" in dynamic or "f\"" in dynamic:
                unresolved.append(DatabaseUnresolvedReference(kind="dynamic-key", name=dynamic, source_file=context.source_file.path, reason="Redis key is assembled dynamically.", confidence="low"))
        return nodes, [], [], unresolved


class WideColumnDetector:
    technology = "wide-column"
    category = "wide-column"
    support_level = "partial"
    supported_artifacts = [".cql", ".cassandra", ".java", ".py", ".sql"]
    extracted = ["Cassandra keyspaces", "Cassandra tables", "partition and clustering keys"]
    limitations = ["ScyllaDB and HBase DDL patterns are partial", "Materialized views and secondary indexes may be incomplete"]

    def detect(self, context):
        source = context.source_file.content
        extension = context.source_file.path.lower().rsplit(".", 1)[-1]
        if (
            extension not in {"cql", "cassandra"}
            and not re.search(r"\b(CREATE\s+KEYSPACE|CASSANDRA|SCYLLADB|HBASE)\b", source, re.I)
        ):
            return [], [], [], []
        if not re.search(r"\b(CREATE\s+KEYSPACE|CREATE\s+TABLE|Cassandra|Scylla|HBase)\b", source, re.I):
            return [], [], [], []
        technology = "cassandra"
        if re.search(r"scyll[a]?", source, re.I):
            technology = "scylladb"
        elif re.search(r"hbase", source, re.I):
            technology = "hbase"
        nodes: list[DatabaseNode] = []
        edges: list[DatabaseEdge] = []
        keyspace_match = re.search(r"CREATE\s+KEYSPACE\s+(?:IF\s+NOT\s+EXISTS\s+)?([A-Za-z_][\w]*)", source, re.I)
        keyspace = _node(context, "Keyspace", technology, keyspace_match.group(1) if keyspace_match else "unnamed-keyspace", keyspace_match.group(0) if keyspace_match else "Cassandra", "cql-ddl", "cql-regex") if (keyspace_match or technology in {"cassandra", "scylladb"}) else None
        if keyspace:
            nodes.append(keyspace)
        for match in re.finditer(r"CREATE\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?([A-Za-z_][\w]*(?:\.[A-Za-z_][\w]*)?)\s*\((.*?)\)\s*(?:;|$)", source, re.I | re.S):
            table_name = match.group(1)
            table = _node(context, "Table", technology, table_name, match.group(0), "cql-ddl", "cql-regex")
            nodes.append(table)
            if keyspace:
                edges.append(_edge(context, keyspace.id, table.id, "CONTAINS", technology, match.group(0), "cql-ddl", "cql-regex"))
            primary = re.search(
                r"PRIMARY\s+KEY\s*\(\s*\(\s*([^)]+)\s*\)\s*,?\s*([^)]+)\s*\)",
                match.group(2),
                re.I,
            )
            if primary is None:
                simple_primary = re.search(r"PRIMARY\s+KEY\s*\(\s*([^)]+)\s*\)", match.group(2), re.I)
                primary = simple_primary
            partition_names: list[str] = []
            clustering_names: list[str] = []
            if primary:
                if primary.re.pattern.startswith("PRIMARY") and len(primary.groups()) >= 2:
                    partition_names = [value.strip() for value in primary.group(1).split(",")]
                    clustering_names = [value.strip() for value in primary.group(2).split(",")]
                else:
                    partition_names = [value.strip() for value in primary.group(1).split(",")]
            for column_match in re.finditer(r"([A-Za-z_][\w]*)\s+([A-Za-z][\w]*(?:<[^>]+>)?(?:\s*\([^)]*\))?)", match.group(2)):
                column_name = column_match.group(1)
                if column_name.lower() in {"primary", "key"}:
                    continue
                is_partition = column_name in partition_names
                is_clustering = column_name in clustering_names
                column = _node(context, "Column", technology, f"{table_name}.{column_name}", column_match.group(0), "cql-column", "cql-regex", data_type=column_match.group(2), is_partition_key=is_partition, is_clustering_key=is_clustering)
                nodes.append(column)
                edges.append(_edge(context, table.id, column.id, "HAS_COLUMN", technology, column_match.group(0), "cql-column", "cql-regex"))
                if is_partition:
                    edges.append(_edge(context, table.id, column.id, "PARTITIONED_BY", technology, column_match.group(0), "cql-column", "cql-regex"))
                if is_clustering:
                    edges.append(_edge(context, table.id, column.id, "CLUSTERED_BY", technology, column_match.group(0), "cql-column", "cql-regex"))
        return nodes, edges, [], []


class SearchTimeSeriesDetector:
    technology = "search-timeseries"
    category = "search-and-time-series"
    support_level = "partial"
    supported_artifacts = [".json", ".yml", ".yaml", ".py", ".js", ".ts", ".go", ".sql"]
    extracted = ["Elasticsearch/OpenSearch mappings", "Influx measurements", "Timescale hypertable and time column hints"]
    limitations = ["Elasticsearch runtime templates and dynamic mappings are unresolved", "Influx retention policies are partial"]

    def detect(self, context):
        source = context.source_file.content
        lower = source.lower()
        nodes: list[DatabaseNode] = []
        edges: list[DatabaseEdge] = []
        unresolved: list[DatabaseUnresolvedReference] = []
        if "elasticsearch" in lower or "opensearch" in lower or '"mappings"' in lower:
            technology = "opensearch" if "opensearch" in lower else "elasticsearch"
            index_matches = re.findall(
                r'"index"\s*:\s*"([^"]+)'
                r"|\'index\'\s*:\s*\'([^\']+)\'"
                r"|createIndex\(\s*[\"']([^\"']+)",
                source,
                re.I,
            )
            for match in index_matches:
                index_name = next((value for value in match if value), "dynamic-index")
                index = _node(context, "Index", technology, index_name, str(match), "search-mapping", f"{technology}-regex")
                nodes.append(index)
                try:
                    payload = json.loads(context.source_file.content)
                    properties = payload.get("mappings", {}).get("properties", {})
                    for field_name, field_schema in properties.items():
                        data_type = (
                            field_schema.get("type")
                            if isinstance(field_schema, dict)
                            else str(field_schema)
                        )
                        field = _node(
                            context,
                            "Field",
                            technology,
                            f"{index_name}.{field_name}",
                            json.dumps(field_schema),
                            "search-field-mapping",
                            f"{technology}-json",
                            data_type=data_type,
                        )
                        nodes.append(field)
                        edges.append(_edge(context, index.id, field.id, "HAS_FIELD", technology, json.dumps(field_schema), "search-field-mapping", f"{technology}-json"))
                except (json.JSONDecodeError, AttributeError, TypeError):
                    pass
                if index_name == "dynamic-index":
                    unresolved.append(DatabaseUnresolvedReference(kind="dynamic-index", name=index_name, source_file=context.source_file.path, reason="Search index name could not be resolved statically.", confidence="low"))
        if "influx" in lower or "measurement" in lower:
            technology = "influxdb"
            for match in re.findall(r"measurement\s*[=:]\s*[\"']([^\"']+)", source, re.I):
                nodes.append(_node(context, "Measurement", technology, match, match, "measurement-declaration", "influx-regex"))
            for match in re.finditer(r"(?:CREATE\s+RETENTION\s+POLICY|retention[_ -]?policy)\s*[=:]?\s*[\"']?([A-Za-z_][\w]*)", source, re.I):
                nodes.append(_node(context, "Measurement", technology, f"retention:{match.group(1)}", match.group(0), "retention-policy", "influx-regex"))
        if "timescale" in lower or "create_hypertable" in lower:
            technology = "timescaledb"
            for match in re.finditer(r"create_hypertable\s*\(\s*[\"']([^\"']+)[\"']\s*,\s*[\"']([^\"']+)", source, re.I):
                measurement = _node(context, "Measurement", technology, match.group(1), match.group(0), "timescale-hypertable", "timescale-regex")
                nodes.append(measurement)
                timestamp = _node(context, "Column", technology, f"{match.group(1)}.{match.group(2)}", match.group(0), "timescale-time-column", "timescale-regex", data_type="timestamptz")
                nodes.append(timestamp)
                edges.append(_edge(context, measurement.id, timestamp.id, "PARTITIONED_BY", technology, match.group(0), "timescale-time-column", "timescale-regex"))
        return nodes, edges, [], unresolved


class FrameworkAndAccessDetector:
    technology = "data-access-framework"
    category = "orm-access"
    support_level = "partial"
    supported_artifacts = ["package manifests", ".js", ".ts", ".cs", ".java", ".go", ".rb", ".php"]
    extracted = ["framework hints", "model names", "explicit table/collection names", "access calls"]
    limitations = ["Framework-specific decorators and migration semantics are partial", "No database connection is executed"]

    def detect(self, context):
        source = context.source_file.content
        lower = source.lower()
        patterns = (
            ("sequelize", "sequelize", r"(?:sequelize\.define|Model\.init)\s*\(\s*[\"']([^\"']+)"),
            ("typeorm", "typeorm", r"@Entity\s*\(?\s*(?:[\"']([^\"']+)[\"'])?\)?"),
            ("drizzle", "drizzle", r"(?:pgTable|mysqlTable|sqliteTable)\s*\(\s*[\"']([^\"']+)"),
            ("knex", "knex", r"(?:createTable|table)\s*\(\s*[\"']([^\"']+)"),
            ("entity-framework", "entity-framework-core", r"\b(DbSet|Entity)\s*<([^>]+)>"),
            ("hibernate", "hibernate-jpa", r"@(?:Entity|Table)\s*(?:\(\s*[\"']?name\s*=\s*[\"']([^\"']+)|\s*)"),
            ("gorm", "gorm", r"(?:TableName|Table)\s*\(\s*[\w.]*[\"']([^\"']+)|type\s+(\w+)\s+struct"),
            ("rails", "active-record", r"class\s+(\w+)\s*<\s*ApplicationRecord"),
            ("laravel", "eloquent", r"class\s+(\w+)\s+extends\s+Model"),
        )
        nodes: list[DatabaseNode] = []
        edges: list[DatabaseEdge] = []
        unresolved: list[DatabaseUnresolvedReference] = []
        for marker, technology, pattern in patterns:
            if marker not in lower:
                continue
            for match in re.finditer(pattern, source, re.I | re.S):
                name = next((value for value in match.groups() if value), match.group(0))
                nodes.append(_node(context, "Entity", technology, name, match.group(0), "framework-model", f"{technology}-regex"))
        for match in re.finditer(r"\.(find|findAll|select|insert|update|delete|query)\s*\([^)]*[\"']([^\"']+)[\"']", source, re.I):
            unresolved.append(DatabaseUnresolvedReference(
                kind="data-access",
                name=match.group(2),
                source_file=context.source_file.path,
                line_start=_line(source, match.group(0))[0],
                reason="A data-access call was detected, but static correlation to a known table or collection is incomplete.",
                confidence="medium",
            ))
        return nodes, edges, [], unresolved


class DatabaseDetectorRegistry:
    def __init__(self, detectors: Iterable[DatabaseDetector] | None = None) -> None:
        self.detectors = list(detectors or (
            RelationalSqlDetector(),
            PrismaDetector(),
            PythonOrmDetector(),
            DocumentDetector(),
            GraphDatabaseDetector(),
            RedisDetector(),
            WideColumnDetector(),
            SearchTimeSeriesDetector(),
            FrameworkAndAccessDetector(),
        ))

    def register(self, detector: DatabaseDetector) -> None:
        self.detectors.append(detector)

    def capabilities(self) -> list[DatabaseCapability]:
        return [
            DatabaseCapability(
                technology=detector.technology,
                category=detector.category,
                support_level=detector.support_level,
                supported_artifacts=detector.supported_artifacts,
                extracted=detector.extracted,
                limitations=detector.limitations,
            )
            for detector in self.detectors
        ]

    def analyze(self, context: DetectorContext) -> tuple[list[DatabaseNode], list[DatabaseEdge], list[DatabaseConflict], list[DatabaseUnresolvedReference], list[str]]:
        nodes: list[DatabaseNode] = []
        edges: list[DatabaseEdge] = []
        conflicts: list[DatabaseConflict] = []
        unresolved: list[DatabaseUnresolvedReference] = []
        applied: list[str] = []
        for detector in self.detectors:
            detected_nodes, detected_edges, detected_conflicts, detected_unresolved = detector.detect(context)
            if detected_nodes or detected_edges or detected_conflicts or detected_unresolved:
                applied.append(detector.technology)
            nodes.extend(detected_nodes)
            edges.extend(detected_edges)
            conflicts.extend(detected_conflicts)
            unresolved.extend(detected_unresolved)
        return nodes, edges, conflicts, unresolved, applied


class DatabaseGraphAnalyzer:
    def __init__(self, registry: DatabaseDetectorRegistry | None = None) -> None:
        self.registry = registry or DatabaseDetectorRegistry()

    def analyze_repository(self, analysis: RepositoryAnalysis) -> DatabaseGraphResult:
        return self.analyze_sources(
            sources=[
                *analysis.source_files,
                *analysis.runtime_config_files,
                *analysis.database_artifact_files,
            ],
            repository=f"{analysis.owner}/{analysis.name}",
            branch=analysis.coverage.branch or analysis.default_branch,
            source_analysis_id=analysis.analysis_id,
            source_commit_id=analysis.coverage.commit_id,
            discovered_files=list(analysis.structure),
        )

    def analyze_sources(
        self,
        sources: Iterable[SourceFile],
        repository: str,
        branch: str = "",
        source_analysis_id: str | None = None,
        source_commit_id: str | None = None,
        discovered_files: Iterable[object] | None = None,
    ) -> DatabaseGraphResult:
        sources = list(sources)
        nodes: list[DatabaseNode] = []
        edges: list[DatabaseEdge] = []
        conflicts: list[DatabaseConflict] = []
        unresolved: list[DatabaseUnresolvedReference] = []
        applied: list[str] = []
        parse_failed = 0
        languages: set[str] = set()
        hints_by_directory: dict[str, tuple[str | None, str | None, str | None]] = {}
        for source in sources:
            hint = _database_instance_hints(source.content)
            if hint[0] or hint[1]:
                directory = source.path.rsplit("/", 1)[0] if "/" in source.path else ""
                hints_by_directory[directory] = hint
        database_artifact_names = {
            ".sql", ".prisma", ".cypher", ".cql", ".cassandra",
            "docker-compose.yml", "docker-compose.yaml", "compose.yml", "compose.yaml",
            "schema.prisma", "package.json",
        }

        for source in sources:
            languages.add(source.language)
            lower_path = source.path.lower()
            is_database_artifact = (
                lower_path.rsplit(".", 1)[-1] in {value.lstrip(".") for value in database_artifact_names if value.startswith(".")}
                or lower_path.rsplit("/", 1)[-1] in database_artifact_names
                or re.search(r"\b(?:sqlalchemy|django\.db|mongoose|mongoengine|beanie|pymongo|redis|neo4j|cassandra|elasticsearch|opensearch|influxdb|timescale|dynamodb|tablename|keyschema|sequelize|typeorm|prisma|db\.collection|collection\s*\()|[\"']mappings[\"']", source.content, re.I)
            )
            if not is_database_artifact:
                continue
            instance_name, database_name, instance_technology = _database_instance_hints(source.content)
            if not instance_name and not database_name:
                directory = source.path.rsplit("/", 1)[0] if "/" in source.path else ""
                instance_name, database_name, instance_technology = hints_by_directory.get(
                    directory,
                    (None, None, None),
                )
            context = DetectorContext(
                source_file=source,
                repository=repository,
                instance_name=instance_name,
                database_name=database_name,
            )
            if instance_name or database_name:
                instance_label = (
                    f"{instance_name}/{database_name}"
                    if instance_name and database_name
                    else instance_name or database_name or "unknown"
                )
                nodes.append(_node(
                    context,
                    "DatabaseInstance",
                    instance_technology or "unknown",
                    instance_label,
                    source.content,
                    "connection-config",
                    "database-connection-regex",
                    instance_name=instance_name,
                    database_name=database_name,
                ))
            try:
                detected_nodes, detected_edges, detected_conflicts, detected_unresolved, detector_names = self.registry.analyze(context)
            except (SyntaxError, ValueError, TypeError, re.error):
                parse_failed += 1
                continue
            nodes.extend(detected_nodes)
            edges.extend(detected_edges)
            conflicts.extend(detected_conflicts)
            unresolved.extend(detected_unresolved)
            applied.extend(detector_names)

        sqlalchemy_nodes, sqlalchemy_edges, sqlalchemy_unresolved, sqlalchemy_applied = (
            SQLAlchemyRepositoryDetector().detect(sources, repository)
        )
        nodes.extend(sqlalchemy_nodes)
        edges.extend(sqlalchemy_edges)
        unresolved.extend(sqlalchemy_unresolved)
        applied.extend(sqlalchemy_applied)

        # Correlate only explicit literal data-access calls with already resolved entities.
        for source in sources:
            instance_name, database_name, _ = _database_instance_hints(source.content)
            context = DetectorContext(
                source_file=source,
                repository=repository,
                instance_name=instance_name,
                database_name=database_name,
            )
            calls = re.finditer(
                r"\b(find(?:All)?|select|insert|update|delete|query|raw)\s*\(\s*[\"'`]([A-Za-z_$][\w$.*:-]*)[\"'`]",
                source.content,
                re.I,
            )
            for call in calls:
                operation, reference = call.groups()
                matches = [
                    node for node in nodes
                    if node.label.casefold() == reference.casefold()
                    or node.label.rsplit(".", 1)[-1].casefold() == reference.casefold()
                ]
                if len(matches) != 1:
                    unresolved.append(DatabaseUnresolvedReference(
                        kind="usage-correlation",
                        name=reference,
                        source_file=source.path,
                        line_start=_line(source.content, call.group(0))[0],
                        reason="The literal data-access target did not resolve uniquely to one database entity.",
                        confidence="medium",
                    ))
                    continue
                module = _node(
                    context,
                    "RepositoryModule",
                    matches[0].technology,
                    source.path,
                    call.group(0),
                    "source-usage",
                    "literal-access-regex",
                )
                nodes.append(module)
                relationship = (
                    "READS_FROM"
                    if operation.lower() in {"find", "findall", "select", "query", "raw"}
                    else "WRITES_TO"
                )
                edges.append(_edge(context, module.id, matches[0].id, relationship, matches[0].technology, call.group(0), "source-usage", "literal-access-regex", evidence_status="inferred"))

        merged_nodes, node_aliases, merged_conflicts = self._merge_nodes(nodes, repository)
        unique_conflicts = self._merge_conflicts([*conflicts, *merged_conflicts])
        merged_edges = self._merge_edges(edges, node_aliases)
        technologies = sorted({node.technology for node in merged_nodes})
        per_technology: dict[str, dict[str, object]] = {}
        for technology in technologies:
            technology_nodes = [node for node in merged_nodes if node.technology == technology]
            technology_edges = [edge for edge in merged_edges if edge.technology == technology]
            confidence_values = [
                evidence.confidence
                for node in technology_nodes
                for evidence in node.evidence
            ] + [
                evidence.confidence
                for edge in technology_edges
                for evidence in edge.evidence
            ]
            confidence = (
                "high"
                if confidence_values and all(value == "high" for value in confidence_values)
                else "medium"
                if confidence_values
                else "low"
            )
            per_technology[technology] = {
                "node_count": len(technology_nodes),
                "edge_count": len(technology_edges),
                "confidence": confidence,
                "detector_applied": technology in applied,
                "unresolved_count": sum(
                    1 for item in unresolved
                    if technology in item.name.casefold()
                    or technology in item.reason.casefold()
                ),
            }

        discovered_count = len(list(discovered_files or []))
        return DatabaseGraphResult(
            source_analysis_id=source_analysis_id,
            source_commit_id=source_commit_id,
            repository=repository,
            branch=branch,
            graph=DatabaseGraph(nodes=merged_nodes, edges=merged_edges),
            capabilities=self.registry.capabilities(),
            conflicts=unique_conflicts,
            unresolved_references=list({
                (item.kind, item.name, item.source_file, item.line_start): item
                for item in unresolved
            }.values()),
            coverage=DatabaseCoverage(
                status="completed" if not parse_failed else "partially_complete",
                files_discovered=discovered_count,
                artifacts_analyzed=sum(
                    1 for source in sources
                    if source.path.lower().rsplit(".", 1)[-1] in {value.lstrip(".") for value in database_artifact_names if value.startswith(".")}
                    or re.search(r"\b(?:sqlalchemy|django\.db|mongoose|mongoengine|beanie|pymongo|redis|neo4j|cassandra|elasticsearch|opensearch|influxdb|timescale|sequelize|typeorm|prisma)\b", source.content, re.I)
                ),
                artifacts_parse_failed=parse_failed,
                technologies_detected=technologies,
                per_technology=per_technology,
                languages_detected=sorted(languages),
                detectors_applied=sorted(set(applied)),
                unsupported_patterns=[
                    "Dynamic database names",
                    "Database connections and runtime introspection",
                    "Some framework migration and decorator semantics",
                ],
                unresolved_references=len(unresolved),
                conflicts=len(unique_conflicts),
                limitations=[
                    "Static analysis only",
                    "No repository code or database connections are executed",
                    "No credential or raw connection string extraction",
                ],
            ),
        )

    def _merge_nodes(self, nodes: list[DatabaseNode], repository: str) -> tuple[list[DatabaseNode], dict[str, str], list[DatabaseConflict]]:
        merged: dict[tuple[object, ...], DatabaseNode] = {}
        aliases: dict[str, str] = {}
        conflicts: list[DatabaseConflict] = []
        for node in nodes:
            key = (
                node.node_type,
                node.technology,
                node.database_name,
                node.instance_name,
                node.schema_name,
                node.label,
                node.properties.get("identity_scope"),
            )
            if key not in merged:
                merged[key] = node
            else:
                existing = merged[key]
                equivalent_sqlalchemy_type = (
                    existing.technology == "sqlalchemy"
                    and node.technology == "sqlalchemy"
                    and existing.data_type
                    and node.data_type
                    and _equivalent_sqlalchemy_types(
                        existing.data_type,
                        node.data_type,
                    )
                )
                if (
                    existing.data_type
                    and node.data_type
                    and existing.data_type.casefold() != node.data_type.casefold()
                    and not equivalent_sqlalchemy_type
                ):
                    source_files = sorted({
                        evidence.source_file
                        for evidence in [*existing.evidence, *node.evidence]
                    })
                    conflicts.append(DatabaseConflict(
                        kind="conflicting-data-type",
                        name=node.label,
                        description=f"Declared as {existing.data_type} and {node.data_type}.",
                        source_files=source_files,
                        confidence="high",
                    ))
                existing.evidence.extend(node.evidence)
                existing.evidence = self._unique_evidence(existing.evidence)
                if existing.data_type is None:
                    existing.data_type = node.data_type
                existing.is_primary_key = existing.is_primary_key or node.is_primary_key
                existing.is_unique = existing.is_unique or node.is_unique
                existing.is_partition_key = existing.is_partition_key or node.is_partition_key
                existing.is_clustering_key = existing.is_clustering_key or node.is_clustering_key
                for property_name, property_value in node.properties.items():
                    if property_name not in existing.properties:
                        existing.properties[property_name] = property_value
                    elif existing.properties[property_name] != property_value:
                        current_value = existing.properties[property_name]
                        values = current_value if isinstance(current_value, list) else [current_value]
                        if property_value not in values:
                            existing.properties[property_name] = [*values, property_value]
            aliases[node.id] = merged[key].id
        return list(merged.values()), aliases, conflicts

    def _merge_edges(self, edges: list[DatabaseEdge], aliases: dict[str, str]) -> list[DatabaseEdge]:
        merged: dict[tuple[str, str, str], DatabaseEdge] = {}
        for edge in edges:
            source = aliases.get(edge.source, edge.source)
            target = aliases.get(edge.target, edge.target)
            key = (source, target, edge.relationship_type)
            if key not in merged:
                edge.source = source
                edge.target = target
                merged[key] = edge
            else:
                merged[key].evidence.extend(edge.evidence)
                merged[key].evidence = self._unique_evidence(merged[key].evidence)
                if merged[key].cardinality is None:
                    merged[key].cardinality = edge.cardinality
        return list(merged.values())

    @staticmethod
    def _unique_evidence(evidence: list[DatabaseEvidence]) -> list[DatabaseEvidence]:
        return list({
            (item.source_file, item.line_start, item.line_end, item.evidence_type, item.detection_method): item
            for item in evidence
        }.values())

    @staticmethod
    def _merge_conflicts(conflicts: list[DatabaseConflict]) -> list[DatabaseConflict]:
        return list({
            (item.kind, item.name, item.description): item
            for item in conflicts
        }.values())
