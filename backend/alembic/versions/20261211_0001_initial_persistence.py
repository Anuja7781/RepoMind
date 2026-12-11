"""initial presentation persistence tables

Revision ID: 20261211_0001
Revises:
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = "20261211_0001"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "users",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("email", sa.String(320), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_users_email", "users", ["email"], unique=True)

    op.create_table(
        "repositories",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("provider", sa.String(50), nullable=False),
        sa.Column("owner", sa.String(200), nullable=False),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("full_name", sa.String(401), nullable=False),
        sa.Column("normalized_url", sa.String(500), nullable=False),
        sa.Column("default_branch", sa.String(200)),
        sa.Column("metadata_json", postgresql.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("user_id", "full_name", name="uq_repository_user_full_name"),
    )
    op.create_index("ix_repositories_user_updated", "repositories", ["user_id", "updated_at"])

    op.create_table(
        "analysis_runs",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("repository_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("repositories.id", ondelete="CASCADE"), nullable=False),
        sa.Column("analysis_id", sa.String(200)),
        sa.Column("commit_sha", sa.String(100)),
        sa.Column("branch", sa.String(200)),
        sa.Column("status", sa.Enum("running", "completed", "failed", name="analysis_run_status"), nullable=False),
        sa.Column("is_latest_success", sa.Boolean(), nullable=False),
        sa.Column("error_message", sa.Text()),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True)),
        sa.UniqueConstraint("repository_id", "analysis_id", name="uq_analysis_run_repo_analysis"),
    )
    op.create_index("ix_analysis_runs_analysis_id", "analysis_runs", ["analysis_id"])
    op.create_index("ix_analysis_runs_commit_sha", "analysis_runs", ["commit_sha"])
    op.create_index("ix_analysis_runs_user_started", "analysis_runs", ["user_id", "started_at"])

    op.create_table(
        "analysis_results",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("run_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("analysis_runs.id", ondelete="CASCADE"), nullable=False),
        sa.Column("repository_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("repositories.id", ondelete="CASCADE"), nullable=False),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("result_type", sa.String(100), nullable=False),
        sa.Column("commit_sha", sa.String(100)),
        sa.Column("payload", postgresql.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("run_id", "result_type", name="uq_analysis_result_run_type"),
    )
    op.create_index("ix_analysis_results_commit_sha", "analysis_results", ["commit_sha"])
    op.create_index("ix_analysis_results_repo_type", "analysis_results", ["repository_id", "result_type"])

    op.create_table(
        "findings",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("run_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("analysis_runs.id", ondelete="CASCADE"), nullable=False),
        sa.Column("result_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("analysis_results.id", ondelete="CASCADE")),
        sa.Column("finding_external_id", sa.String(200), nullable=False),
        sa.Column("severity", sa.String(30), nullable=False),
        sa.Column("category", sa.String(100)),
        sa.Column("title", sa.String(500), nullable=False),
        sa.Column("file_path", sa.String(1000)),
        sa.Column("line", sa.Integer()),
        sa.Column("evidence", postgresql.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("run_id", "finding_external_id", name="uq_finding_run_external_id"),
    )
    op.create_index("ix_findings_run_severity", "findings", ["run_id", "severity"])

    op.create_table(
        "monitoring_configs",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("repository_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("repositories.id", ondelete="CASCADE"), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("configuration", postgresql.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("user_id", "repository_id", name="uq_monitoring_user_repository"),
    )

    op.create_table(
        "notifications",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("repository_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("repositories.id", ondelete="CASCADE")),
        sa.Column("type", sa.String(100), nullable=False),
        sa.Column("title", sa.String(500), nullable=False),
        sa.Column("message", sa.Text(), nullable=False),
        sa.Column("payload", postgresql.JSON(), nullable=False),
        sa.Column("read_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_notifications_user_created", "notifications", ["user_id", "created_at"])


def downgrade() -> None:
    op.drop_table("notifications")
    op.drop_table("monitoring_configs")
    op.drop_table("findings")
    op.drop_table("analysis_results")
    op.drop_table("analysis_runs")
    op.drop_table("repositories")
    op.drop_table("users")
    op.execute("DROP TYPE IF EXISTS analysis_run_status")
