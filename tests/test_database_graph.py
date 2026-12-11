import base64
from pathlib import Path
from urllib.parse import unquote

from app.schemas import SourceFile
from app.services.database_graph import (
    DatabaseGraphAnalyzer,
    DatabaseDetectorRegistry,
    DetectorContext,
    _evidence,
)
from app.services.github_service import GitHubService
from app.services.github_service import MAX_SOURCE_FILE_BYTES


FIXTURES = Path(__file__).parent / "fixtures" / "database_graph"


def fixture(path: str, language: str) -> SourceFile:
    return SourceFile(
        path=f"fixtures/{path}",
        language=language,
        content=(FIXTURES / path).read_text(encoding="utf-8"),
    )


def vitalsense_style_sources() -> list[SourceFile]:
    fixture_paths = {
        "database.py": "backend/app/db/database.py",
        "models.py": "backend/app/models/models.py",
        "users.py": "backend/app/models/users.py",
        "sessions.py": "backend/app/models/sessions.py",
        "patient_profile.py": "backend/app/models/patient_profile.py",
        "predictions.py": "backend/app/models/predictions.py",
    }
    return [
        SourceFile(
            path=source_path,
            language="python",
            content=(FIXTURES / "vitalsense_style" / fixture_name).read_text(
                encoding="utf-8"
            ),
        )
        for fixture_name, source_path in fixture_paths.items()
    ]


def analyze(*sources: SourceFile):
    return DatabaseGraphAnalyzer().analyze_sources(
        sources,
        repository="octocat/database-demo",
        branch="main",
        source_analysis_id="database-analysis",
        discovered_files=sources,
    )


def test_postgresql_sql_schema_extraction():
    result = analyze(fixture("postgres_schema.sql", "sql"))
    nodes = {node.label: node for node in result.graph.nodes}
    edges = result.graph.edges

    assert "users" in nodes
    assert "orders" in nodes
    assert "users.id" in nodes
    assert nodes["users.id"].is_primary_key is True
    assert nodes["users.email"].is_unique is True
    assert "postgresql" in result.coverage.technologies_detected
    assert any(
        edge.relationship_type == "FOREIGN_KEY"
        and edge.evidence_status == "declared"
        for edge in edges
    )
    assert all(
        evidence.source_file == "fixtures/postgres_schema.sql"
        and evidence.line_start is not None
        for evidence in nodes["orders"].evidence
    )


def test_mongodb_mongoose_extraction():
    result = analyze(fixture("mongoose.js", "javascript"))
    labels = {node.label: node for node in result.graph.nodes}

    assert "User" in labels
    assert "User.email" in labels
    assert labels["User.email"].node_type == "Field"
    assert "mongodb" in result.coverage.technologies_detected
    assert "document-database" in result.coverage.detectors_applied


def test_redis_key_and_ttl_extraction():
    result = analyze(fixture("redis.py", "python"))
    labels = {node.label for node in result.graph.nodes}

    assert "session:123" in labels
    assert "cache:user:42" in labels
    assert "cache:user:42#ttl=3600" in labels
    assert "redis" in result.coverage.technologies_detected


def test_neo4j_cypher_extraction():
    result = analyze(fixture("neo4j.cypher", "cypher"))

    assert {node.label for node in result.graph.nodes if node.node_type == "NodeLabel"} == {"Person"}
    assert any(
        edge.relationship_type in {"KNOWS", "GRAPH_RELATIONSHIP"}
        for edge in result.graph.edges
    )
    assert "neo4j" in result.coverage.technologies_detected


def test_cassandra_keyspace_partition_and_clustering_extraction():
    result = analyze(fixture("cassandra.cql", "cql"))
    labels = {node.label: node for node in result.graph.nodes}

    assert "app" in labels
    assert "app.events" in labels
    assert "app.events.tenant_id" in labels
    assert labels["app.events.tenant_id"].is_partition_key is True
    assert labels["app.events.event_id"].is_clustering_key is True
    assert "cassandra" in result.coverage.technologies_detected


def test_elasticsearch_mapping_extraction():
    result = analyze(fixture("elasticsearch.json", "json"))

    assert any(node.label == "logs" and node.technology == "elasticsearch" for node in result.graph.nodes)
    assert "elasticsearch" in result.coverage.technologies_detected


def test_influxdb_measurement_extraction():
    result = analyze(fixture("influx.py", "python"))

    assert any(node.node_type == "Measurement" and node.technology == "influxdb" for node in result.graph.nodes)
    assert "influxdb" in result.coverage.technologies_detected


def test_prisma_models_fields_enums_and_relation():
    result = analyze(fixture("schema.prisma", "prisma"))
    labels = {node.label: node for node in result.graph.nodes}

    assert "User" in labels
    assert "Post" in labels
    assert "User.email" in labels
    assert "Role" in labels
    assert any(edge.relationship_type == "REFERENCES" for edge in result.graph.edges)
    assert "prisma" in result.coverage.technologies_detected


def test_sqlalchemy_declarative_model_extraction():
    source = SourceFile(
        path="app/models.py",
        language="python",
        content=(
            "from sqlalchemy.orm import DeclarativeBase\n"
            "class Base(DeclarativeBase): pass\n"
            "class Customer(Base):\n"
            "    __tablename__ = 'customers'\n"
            "    id = Column(Integer, primary_key=True)\n"
            "    name = Column(String(100), nullable=False)\n"
        ),
    )
    result = analyze(source)
    labels = {node.label: node for node in result.graph.nodes}

    assert "Customer" in labels
    assert "Customer.id" in labels
    assert "Customer.name" in labels
    assert labels["Customer.id"].is_primary_key is True
    assert "sqlalchemy" in result.coverage.technologies_detected


def test_vitalsense_style_imported_sqlalchemy_schema_and_migrations():
    sources = vitalsense_style_sources()
    result = analyze(*sources)
    nodes = {node.label: node for node in result.graph.nodes}
    nodes_by_id = {node.id: node for node in result.graph.nodes}
    edges = result.graph.edges

    assert {"users", "sessions", "patient_profiles", "predictions"} <= set(nodes)
    assert {
        "sessions.session_id",
        "sessions.user_id",
        "sessions.ai_summary",
        "patient_profiles.allergies",
        "patient_profiles.resting_bpm",
        "predictions.health_score",
        "predictions.ai_insight",
    } <= set(nodes)
    assert nodes["sessions.ai_summary"].evidence[0].evidence_type == "schema-migration"
    expected_migration_columns = {
        "sessions": {
            "ai_summary", "status", "session_phase", "duration_limit_sec",
            "metrics_json", "affect_state", "session_quality", "wellness_score",
            "report_generated",
        },
        "patient_profiles": {
            "allergies", "medical_history", "medications", "blood_group",
            "smoking_status", "alcohol_consumption", "sleep_quality",
            "exercise_frequency", "stress_level", "emergency_contact",
            "cardiac_conditions", "respiratory_conditions",
            "stress_anxiety_history", "resting_bpm", "activity_level",
        },
        "predictions": {
            "respiratory_rate", "hrv_ms", "stress_score", "signal_quality",
            "health_score", "ai_insight",
        },
    }
    for table_name, expected_columns in expected_migration_columns.items():
        actual_columns = {
            node.label.rsplit(".", 1)[-1]
            for node in result.graph.nodes
            if node.node_type == "Column"
            and node.label.startswith(f"{table_name}.")
            and any(
                evidence.evidence_type == "schema-migration"
                for evidence in node.evidence
            )
        }
        assert expected_columns <= actual_columns
    assert any(
        edge.relationship_type == "FOREIGN_KEY"
        and nodes_by_id[edge.source].label == "sessions.user_id"
        and nodes_by_id[edge.target].label == "users.user_id"
        for edge in edges
    )
    assert any(
        edge.relationship_type == "REFERENCES"
        and nodes_by_id[edge.source].label == "users"
        and nodes_by_id[edge.target].label == "sessions"
        for edge in edges
    )
    assert "sqlalchemy" in result.coverage.technologies_detected
    assert "sqlite" in result.coverage.technologies_detected
    assert not any(
        conflict.name == "predictions.health_score"
        for conflict in result.conflicts
    )
    assert any(
        evidence.source_file == "backend/app/models/sessions.py"
        and evidence.line_start == 8
        for evidence in nodes["sessions"].evidence
    )
    migration_evidence = [
        evidence
        for evidence in nodes["sessions.ai_summary"].evidence
        if evidence.source_file == "backend/app/db/database.py"
        and evidence.evidence_type == "schema-migration"
    ]
    assert len(migration_evidence) == 2
    assert all(item.line_start == item.line_end for item in migration_evidence)


def test_vitalsense_database_only_snapshot_reports_unresolved_models_and_migration_schema():
    database = vitalsense_style_sources()[0]

    result = analyze(database)

    labels = {node.label for node in result.graph.nodes}
    assert "sessions.ai_summary" in labels
    assert "patient_profiles.allergies" in labels
    assert "predictions.ai_insight" in labels
    assert any(
        item.kind == "orm-import"
        and item.name == "backend.app.models.models"
        for item in result.unresolved_references
    )
    assert "sqlite" in result.coverage.technologies_detected


def test_unresolved_imports_preserve_each_source_location():
    source = SourceFile(
        path="backend/app/db/database.py",
        language="python",
        content=(
            "from sqlalchemy import create_engine\n"
            "from backend.app.models.models import Base\n"
            "engine = create_engine(os.getenv('DATABASE_URL'))\n"
            "Base.metadata.create_all(bind=engine)\n"
            "def seed():\n"
            "    from backend.app.models.models import UserRecord\n"
            "    return UserRecord\n"
        ),
    )

    result = analyze(source)
    unresolved_imports = [
        item for item in result.unresolved_references
        if item.kind == "orm-import"
        and item.name == "backend.app.models.models"
    ]

    assert sorted(item.line_start for item in unresolved_imports) == [2, 6]


def test_sqlalchemy_qualified_composite_keys_indexes_and_foreign_keys():
    source = SourceFile(
        path="backend/app/models/records.py",
        language="python",
        content=(
            "from sqlalchemy import ForeignKeyConstraint, Index, Integer, PrimaryKeyConstraint, String\n"
            "from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column\n"
            "class Base(DeclarativeBase): pass\n"
            "class User(Base):\n"
            "    __tablename__ = 'users'\n"
            "    __table_args__ = (PrimaryKeyConstraint('tenant_id', 'user_id'), {'schema': 'identity'})\n"
            "    tenant_id: Mapped[int] = mapped_column(Integer)\n"
            "    user_id: Mapped[int] = mapped_column(Integer)\n"
            "class Record(Base):\n"
            "    __tablename__ = 'records'\n"
            "    __table_args__ = (ForeignKeyConstraint(['tenant_id', 'user_id'], ['identity.users.tenant_id', 'identity.users.user_id']), Index('ix_record_status', 'status'))\n"
            "    tenant_id: Mapped[int] = mapped_column(Integer)\n"
            "    user_id: Mapped[int] = mapped_column(Integer)\n"
            "    status: Mapped[str] = mapped_column(String(32))\n"
        ),
    )

    result = analyze(source)
    labels = {node.label: node for node in result.graph.nodes}
    nodes_by_id = {node.id: node for node in result.graph.nodes}

    assert "identity.users" in labels
    assert "identity.users.tenant_id" in labels
    assert "records.tenant_id" in labels
    primary_key = next(
        node for node in result.graph.nodes
        if node.node_type == "Constraint"
        and node.properties.get("constraint_type") == "primary_key"
    )
    assert primary_key.properties["composite"] is True
    assert labels["identity.users.tenant_id"].is_primary_key is True
    assert labels["identity.users.user_id"].is_primary_key is True
    assert any(
        edge.relationship_type == "FOREIGN_KEY"
        and nodes_by_id[edge.source].label == "records.tenant_id"
        and nodes_by_id[edge.target].label == "identity.users.tenant_id"
        for edge in result.graph.edges
    )
    assert any(node.node_type == "Index" and node.label == "records.ix_record_status" for node in result.graph.nodes)


def test_dynamic_sqlalchemy_table_name_is_unresolved_not_invented():
    source = SourceFile(
        path="app/models/dynamic.py",
        language="python",
        content=(
            "from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column\n"
            "def table_name(): return 'users'\n"
            "class Base(DeclarativeBase): pass\n"
            "class DynamicUser(Base):\n"
            "    __tablename__ = table_name()\n"
            "    id: Mapped[int] = mapped_column(primary_key=True)\n"
        ),
    )

    result = analyze(source)

    assert not any(node.node_type == "Table" and node.label == "users" for node in result.graph.nodes)
    assert any(
        item.kind == "dynamic-table-name"
        and item.name == "DynamicUser"
        for item in result.unresolved_references
    )


def test_unknown_sqlalchemy_instances_remain_separate_without_invented_names():
    model = SourceFile(
        path="shared/models.py",
        language="python",
        content=(
            "from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column\n"
            "class Base(DeclarativeBase): pass\n"
            "class User(Base):\n"
            "    __tablename__ = 'users'\n"
            "    id: Mapped[int] = mapped_column(primary_key=True)\n"
        ),
    )
    first = SourceFile(
        path="orders/database.py",
        language="python",
        content=(
            "from sqlalchemy import create_engine\n"
            "from shared.models import Base\n"
            "DATABASE_URL = os.getenv('ORDERS_DATABASE_URL')\n"
            "engine = create_engine(DATABASE_URL)\n"
            "Base.metadata.create_all(bind=engine)\n"
        ),
    )
    second = SourceFile(
        path="identity/database.py",
        language="python",
        content=(
            "from sqlalchemy import create_engine\n"
            "from shared.models import Base\n"
            "DATABASE_URL = os.getenv('IDENTITY_DATABASE_URL')\n"
            "engine = create_engine(DATABASE_URL)\n"
            "Base.metadata.create_all(bind=engine)\n"
        ),
    )

    result = analyze(first, second, model)
    users = [
        node for node in result.graph.nodes
        if node.node_type == "Table" and node.label == "users"
    ]

    assert len(users) == 2
    assert {node.instance_name for node in users} == {None}
    assert len({node.id for node in users}) == 2
    assert {node.properties.get("identity_status") for node in users} == {"unknown"}
    assert {
        node.properties.get("identity_scope") for node in users
    } == {"orders/database.py", "identity/database.py"}


def test_python_alter_table_literal_is_extracted_without_interpolation():
    source = SourceFile(
        path="migrations/versions/add_display_name.py",
        language="python",
        content=(
            "from sqlalchemy import text\n"
            "def upgrade(connection):\n"
            "    connection.execute(text('ALTER TABLE users ADD COLUMN display_name VARCHAR(80)'))\n"
        ),
    )

    result = analyze(source)
    labels = {node.label: node for node in result.graph.nodes}

    assert labels["users.display_name"].data_type == "VARCHAR(80)"
    assert labels["users.display_name"].evidence[0].evidence_type == "schema-migration"
    assert labels["users.display_name"].evidence[0].source_file == source.path
    assert labels["users.display_name"].evidence[0].line_start == 3


def test_sqlalchemy_imports_report_missing_models_and_do_not_execute_source():
    sources = [
        SourceFile(
            path="backend/app/db/database.py",
            language="python",
            content=(
                "from sqlalchemy import create_engine\n"
                "from backend.app.models.missing import Base\n"
                "engine = create_engine(os.getenv('DATABASE_URL'))\n"
                "Base.metadata.create_all(bind=engine)\n"
                "raise RuntimeError('repository code must not execute')\n"
            ),
        ),
    ]

    result = analyze(*sources)

    assert any(
        item.kind == "orm-import"
        and item.name == "backend.app.models.missing"
        for item in result.unresolved_references
    )


def test_environment_database_url_credentials_are_not_in_graph_result():
    source = SourceFile(
        path="backend/app/db/database.py",
        language="python",
        content=(
            "from sqlalchemy import create_engine\n"
            "DATABASE_URL = os.getenv('DATABASE_URL', 'postgresql://alice:sample-pass@db.example/app')\n"
            "engine = create_engine(DATABASE_URL)\n"
        ),
    )

    result = analyze(source)
    serialized = repr(result.model_dump())

    assert "postgresql" in result.coverage.technologies_detected
    assert "alice" not in serialized
    assert "sample-pass" not in serialized
    assert "<redacted-connection-string>" in serialized


def test_mixed_database_monorepository():
    result = analyze(
        fixture("postgres_schema.sql", "sql"),
        fixture("mongoose.js", "javascript"),
        fixture("redis.py", "python"),
        fixture("neo4j.cypher", "cypher"),
    )

    assert {"postgresql", "mongodb", "redis", "neo4j"} <= set(result.coverage.technologies_detected)
    assert len(result.coverage.detectors_applied) >= 4


def test_repository_with_no_database_is_empty():
    source = SourceFile(
        path="src/calculator.py",
        language="python",
        content="def add(left, right):\n    return left + right\n",
    )
    result = analyze(source)

    assert result.graph.nodes == []
    assert result.graph.edges == []
    assert result.coverage.technologies_detected == []


def test_misleading_database_keyword_is_not_a_schema():
    source = SourceFile(
        path="docs/database.md",
        language="markdown",
        content="Database documentation says Redis and PostgreSQL are on the roadmap.\n",
    )
    result = analyze(source)

    assert result.graph.nodes == []
    assert result.coverage.technologies_detected == []


def test_dynamic_collection_name_is_reported_as_unresolved():
    source = SourceFile(
        path="src/data.js",
        language="javascript",
        content='const name = process.env.COLLECTION_NAME;\ndb.collection(name).find({});\n',
    )
    result = analyze(source)

    assert any(item.kind == "document-access" or item.kind == "collection-name" for item in result.unresolved_references)


def test_duplicate_and_conflicting_definitions_are_reported():
    first = SourceFile(
        path="schema_a.sql",
        language="sql",
        content="CREATE TABLE account (id INTEGER PRIMARY KEY);",
    )
    second = SourceFile(
        path="schema_b.sql",
        language="sql",
        content="CREATE TABLE account (id VARCHAR(36) PRIMARY KEY);",
    )
    result = analyze(first, second)

    assert len([node for node in result.graph.nodes if node.label == "account"]) == 1
    assert any(conflict.kind == "conflicting-data-type" for conflict in result.conflicts)
    assert {"schema_a.sql", "schema_b.sql"} <= set(
        file
        for conflict in result.conflicts
        for file in conflict.source_files
    )


def test_capability_registry_is_explicit_and_extensible():
    registry = DatabaseDetectorRegistry()
    capabilities = registry.capabilities()

    assert any(item.technology == "prisma" and item.support_level == "partial" for item in capabilities)
    assert any(item.technology == "redis" and item.category == "key-value" for item in capabilities)


def test_django_orm_model_extraction():
    result = analyze(fixture("django_models.py", "python"))
    labels = {node.label: node for node in result.graph.nodes}

    assert "Customer" in labels
    assert "Customer.email" in labels
    assert "django-orm" in result.coverage.technologies_detected


def test_typeorm_framework_model_extraction():
    result = analyze(fixture("typeorm.ts", "typescript"))

    assert any(node.label == "invoices" and node.technology == "typeorm" for node in result.graph.nodes)


def test_dynamodb_table_extraction():
    result = analyze(fixture("dynamodb.py", "python"))

    assert any(node.label == "Orders" and node.technology == "dynamodb" for node in result.graph.nodes)


def test_timescaledb_hypertable_extraction():
    result = analyze(fixture("timescale.sql", "sql"))
    labels = {node.label: node for node in result.graph.nodes}

    assert "sensor_data" in labels
    assert "sensor_data.recorded_at" in labels
    assert "timescaledb" in result.coverage.technologies_detected


def test_commented_sql_creates_no_schema_entities():
    source = SourceFile(
        path="schema.sql",
        language="sql",
        content=(
            "-- CREATE TABLE commented_users (id BIGINT PRIMARY KEY);\n"
            "/* CREATE TABLE block_users (id BIGINT PRIMARY KEY); */\n"
            "/* FOREIGN KEY (owner_id) REFERENCES secret_users(id) */\n"
            "CREATE TABLE live_users (\n"
            "  id BIGINT PRIMARY KEY,\n"
            "  note TEXT DEFAULT 'CREATE TABLE string_only_fake (id BIGINT)' \n"
            ");\n"
        ),
    )
    result = analyze(source)
    labels = {node.label for node in result.graph.nodes}

    assert "commented_users" not in labels
    assert "block_users" not in labels
    assert "secret_users" not in labels
    assert "string_only_fake" not in labels
    assert "live_users" in labels
    assert result.coverage.artifacts_parse_failed == 0


def test_inline_sql_comment_preserves_line_number():
    source = SourceFile(
        path="schema.sql",
        language="sql",
        content="CREATE TABLE real_table (\n  id BIGINT PRIMARY KEY -- CREATE TABLE fake_inline (id BIGINT)\n);\n",
    )
    result = analyze(source)
    table = next(node for node in result.graph.nodes if node.label == "real_table")

    assert table.evidence[0].line_start == 1
    assert all(node.label != "fake_inline" for node in result.graph.nodes)


def test_qualified_postgresql_foreign_key_is_preserved():
    source = SourceFile(
        path="db.sql",
        language="sql",
        content=(
            "CREATE TABLE sales.orders (\n"
            "  id BIGINT PRIMARY KEY,\n"
            "  customer_id BIGINT,\n"
            "  CONSTRAINT fk_customer FOREIGN KEY (customer_id)\n"
            "    REFERENCES identity.users(id)\n"
            ");\n"
        ),
    )
    result = analyze(source)
    labels = {node.label: node for node in result.graph.nodes}

    assert "sales.orders" in labels
    assert "sales.orders.customer_id" in labels
    assert "identity.users" in labels
    assert "identity.users.id" in labels
    foreign_edges = [
        edge for edge in result.graph.edges
        if edge.relationship_type == "FOREIGN_KEY"
    ]
    assert any(
        edge.source == labels["sales.orders.customer_id"].id
        and edge.target == labels["identity.users.id"].id
        for edge in foreign_edges
    )
    assert not any(edge.relationship_type == "FOREIGN_KEY" and "sales.orders.identity.users" in edge.id for edge in foreign_edges)


def test_duplicate_users_across_explicit_database_instances_do_not_merge():
    first = SourceFile(
        path="orders/database.env",
        language="configuration",
        content="DATABASE_URL=postgresql://orders_db:secret@orders.example/app_orders",
    )
    first_sql = SourceFile(
        path="orders/schema.sql",
        language="sql",
        content="CREATE TABLE public.users (id BIGINT PRIMARY KEY);",
    )
    second = SourceFile(
        path="identity/database.env",
        language="configuration",
        content="DATABASE_URL=postgresql://identity_db:secret@identity.example/app_identity",
    )
    second_sql = SourceFile(
        path="identity/schema.sql",
        language="sql",
        content="CREATE TABLE public.users (id BIGINT PRIMARY KEY);",
    )
    result = analyze(first, first_sql, second, second_sql)
    users = [
        node for node in result.graph.nodes
        if node.node_type == "Table" and node.label == "public.users"
    ]

    assert len(users) == 2
    assert len({node.instance_name for node in users}) == 2
    assert len({node.id for node in users}) == 2


def test_secret_redaction_categories():
    lines = [
        "password=one",
        "pwd=two",
        "secret=three",
        "token=four",
        "api_key=five",
        "access_key=six",
        "private_key=seven",
        "client_secret=eight",
        "DATABASE_URL=postgresql://alice:swordfish@db.example/app",
        "postgresql://bob:fishing@db2.example/app",
        "-----BEGIN PRIVATE KEY-----",
        "certificate-body-secret",
    ]
    source = SourceFile(
        path="config.env",
        language="configuration",
        content="\n".join([
            *lines[:-1],
            "-----BEGIN CERTIFICATE-----",
            lines[-1],
            "-----END CERTIFICATE-----",
        ]),
    )
    context = DetectorContext(source_file=source, repository="owner/repo")
    excerpts = [
        _evidence(context, line, "configuration", "test").excerpt or ""
        for line in lines
    ]
    redacted = "\n".join(excerpts)

    for secret in (
        "one", "two", "three", "four", "five", "six", "seven", "eight",
        "swordfish", "fishing", "certificate-body-secret",
    ):
        assert secret not in redacted
    assert "<redacted>" in redacted
    assert "<redacted-connection-string>" in redacted
    assert "<redacted-private-key>" in redacted
    assert "<redacted-certificate>" in redacted


def test_mongoose_embeds_arrays_and_references():
    source = SourceFile(
        path="models/user.js",
        language="javascript",
        content=(
            "const mongoose = require('mongoose');\n"
            "const userSchema = new mongoose.Schema({\n"
            "  profile: { displayName: String, tags: [String] },\n"
            "  orders: [{ type: mongoose.Schema.Types.ObjectId, ref: 'Order' }]\n"
            "});\n"
            "mongoose.model('User', userSchema);\n"
        ),
    )
    result = analyze(source)
    labels = {node.label: node for node in result.graph.nodes}

    assert "User.profile" in labels
    assert "User.orders" in labels
    assert any(edge.relationship_type == "EMBEDS" for edge in result.graph.edges)
    assert any(edge.relationship_type == "REFERENCES" for edge in result.graph.edges)


def test_neo4j_relationship_type_direction_and_properties():
    source = SourceFile(
        path="graph.cypher",
        language="cypher",
        content=(
            "MATCH (person:Person {name:'Ada'})-[r:KNOWS {since:2020}]->(friend:Person)\n"
            "RETURN person, friend;\n"
        ),
    )
    result = analyze(source)
    edges = [edge for edge in result.graph.edges if edge.relationship_type == "KNOWS"]

    assert edges
    assert edges[0].properties.get("direction") == "outgoing"
    assert edges[0].properties["since"] == "2020"
    person = next(node for node in result.graph.nodes if node.label == "Person")
    assert person.properties.get("name") == "'Ada'"


def test_elasticsearch_fields_and_types_are_extracted():
    result = analyze(fixture("elasticsearch.json", "json"))
    fields = {node.label: node for node in result.graph.nodes if node.node_type == "Field"}

    assert "logs.timestamp" in fields
    assert fields["logs.timestamp"].data_type == "date"
    assert "logs.message" in fields
    assert fields["logs.message"].data_type == "text"


def test_dynamodb_partition_and_sort_keys_are_extracted():
    source = SourceFile(
        path="infra/dynamodb.py",
        language="python",
        content=(
            "TableName='Orders'\n"
            "KeySchema=[\n"
            " {'AttributeName':'customer_id','KeyType':'HASH'},\n"
            " {'AttributeName':'order_id','KeyType':'RANGE'}\n"
            "]\n"
        ),
    )
    result = analyze(source)
    labels = {node.label: node for node in result.graph.nodes}

    assert "Orders.customer_id" in labels
    assert labels["Orders.customer_id"].is_partition_key is True
    assert "Orders.order_id" in labels
    assert labels["Orders.order_id"].is_clustering_key is True


def test_prisma_relation_maps_local_and_referenced_fields():
    result = analyze(fixture("schema.prisma", "prisma"))

    fk_edges = [
        edge for edge in result.graph.edges
        if edge.relationship_type == "REFERENCES"
        and edge.technology == "prisma"
    ]
    assert fk_edges
    nodes = {node.id: node for node in result.graph.nodes}
    assert any(
        nodes.get(edge.source).label == "Post.userId"
        and nodes.get(edge.target).label == "User.id"
        for edge in fk_edges
        if edge.source in nodes and edge.target in nodes
    )


def test_database_artifact_path_discovery_is_bounded_and_targeted():
    is_artifact = GitHubService._is_database_artifact_path

    assert is_artifact("db/schema.sql")
    assert is_artifact("prisma/schema.prisma")
    assert is_artifact("migrations/0001_init.sql")
    assert is_artifact("graph/model.cypher")
    assert is_artifact("init/initdb.sql")
    assert not is_artifact("src/app.py")
    assert not is_artifact("node_modules/package/schema.sql")


def test_database_artifact_discovery_follows_imported_orm_models():
    contents = {
        "backend/app/db/database.py": (
            "from sqlalchemy import create_engine\n"
            "from backend.app.models.models import Base\n"
            "engine = create_engine('sqlite:///example.db')\n"
            "Base.metadata.create_all(bind=engine)\n"
        ),
        "backend/app/models/models.py": (
            "from sqlalchemy.orm import DeclarativeBase\n"
            "class Base(DeclarativeBase): pass\n"
            "from backend.app.models import users\n"
        ),
        "backend/app/models/users.py": (
            "from backend.app.models.models import Base\n"
            "class User(Base):\n"
            "    __tablename__ = 'users'\n"
        ),
    }

    class Response:
        status_code = 200

        def __init__(self, path: str):
            self.path = path

        def json(self):
            return {
                "type": "file",
                "encoding": "base64",
                "content": base64.b64encode(
                    contents[self.path].encode("utf-8")
                ).decode("ascii"),
            }

        def raise_for_status(self):
            return None

    class Client:
        def __init__(self):
            self.paths = []

        async def get(self, url: str):
            path = unquote(url.split("/contents/", 1)[1])
            self.paths.append(path)
            return Response(path)

    client = Client()
    database_source = SourceFile(
        path="backend/app/db/database.py",
        language="python",
        content=contents["backend/app/db/database.py"],
    )
    tree = [
        {"path": path, "type": "blob", "size": len(content)}
        for path, content in contents.items()
    ] + [
        {
            "path": "backend/app/services/unrelated.py",
            "type": "blob",
            "size": 20,
        }
    ]

    import asyncio

    artifacts = asyncio.run(
        GitHubService()._fetch_database_artifact_files(
            client,
            "https://api.github.com/repos/example/project",
            tree,
            [database_source],
        )
    )

    artifact_paths = {source.path for source in artifacts}
    assert "backend/app/models/models.py" in artifact_paths
    assert "backend/app/models/users.py" in artifact_paths
    assert "backend/app/services/unrelated.py" not in artifact_paths


def test_imported_orm_artifacts_respect_source_size_limit():
    class Client:
        async def get(self, url: str):
            raise AssertionError(f"oversized import should not be fetched: {url}")

    database = SourceFile(
        path="backend/app/db/database.py",
        language="python",
        content=(
            "from sqlalchemy import create_engine\n"
            "from backend.app.models.models import Base\n"
            "engine = create_engine(DATABASE_URL)\n"
            "Base.metadata.create_all(bind=engine)\n"
        ),
    )
    service = GitHubService()

    import asyncio

    artifacts = asyncio.run(
        service._fetch_database_artifact_files(
            Client(),
            "https://api.github.com/repos/example/project",
            [
                {"path": database.path, "type": "blob", "size": 20},
                {
                    "path": "backend/app/models/models.py",
                    "type": "blob",
                    "size": MAX_SOURCE_FILE_BYTES + 1,
                },
            ],
            [database],
        )
    )

    assert artifacts == []
    assert any("too large to inspect" in warning for warning in service.runtime_config_warnings)
