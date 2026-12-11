"""add history monitoring and change detection

Revision ID: 20261211_0003
Revises: 20261211_0002
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = "20261211_0003"
down_revision: Union[str, None] = "20261211_0002"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute("ALTER TYPE analysis_run_status ADD VALUE IF NOT EXISTS 'scheduled'")
    op.add_column("analysis_runs", sa.Column("trigger_type", sa.String(30), nullable=False, server_default="manual"))
    op.add_column("analysis_runs", sa.Column("duration_seconds", sa.Float(), nullable=True))
    op.add_column("analysis_runs", sa.Column("attempt_number", sa.Integer(), nullable=False, server_default="1"))
    op.add_column("analysis_runs", sa.Column("retry_count", sa.Integer(), nullable=False, server_default="0"))
    op.alter_column("analysis_runs", "trigger_type", server_default=None)
    op.alter_column("analysis_runs", "attempt_number", server_default=None)
    op.alter_column("analysis_runs", "retry_count", server_default=None)

    op.add_column("monitoring_configs", sa.Column("interval_seconds", sa.Integer(), nullable=False, server_default="3600"))
    op.add_column("monitoring_configs", sa.Column("paused_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("monitoring_configs", sa.Column("last_run_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("monitoring_configs", sa.Column("next_run_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("monitoring_configs", sa.Column("running_locked_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("monitoring_configs", sa.Column("last_error", sa.Text(), nullable=True))
    op.add_column("monitoring_configs", sa.Column("retry_count", sa.Integer(), nullable=False, server_default="0"))
    op.alter_column("monitoring_configs", "interval_seconds", server_default=None)
    op.alter_column("monitoring_configs", "retry_count", server_default=None)

    op.add_column("notifications", sa.Column("analysis_run_id", postgresql.UUID(as_uuid=True), nullable=True))
    op.create_foreign_key(
        "fk_notifications_analysis_run",
        "notifications",
        "analysis_runs",
        ["analysis_run_id"],
        ["id"],
        ondelete="SET NULL",
    )

    op.create_table(
        "analysis_changes",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("run_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("analysis_runs.id", ondelete="CASCADE"), nullable=False),
        sa.Column("previous_run_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("analysis_runs.id", ondelete="SET NULL"), nullable=True),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("repository_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("repositories.id", ondelete="CASCADE"), nullable=False),
        sa.Column("change_type", sa.String(100), nullable=False),
        sa.Column("change_category", sa.String(100), nullable=False),
        sa.Column("status", sa.String(30), nullable=False),
        sa.Column("title", sa.String(500), nullable=False),
        sa.Column("details", postgresql.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_analysis_changes_run_type", "analysis_changes", ["run_id", "change_type"])


def downgrade() -> None:
    op.drop_index("ix_analysis_changes_run_type", table_name="analysis_changes")
    op.drop_table("analysis_changes")
    op.drop_constraint("fk_notifications_analysis_run", "notifications", type="foreignkey")
    op.drop_column("notifications", "analysis_run_id")
    op.drop_column("monitoring_configs", "retry_count")
    op.drop_column("monitoring_configs", "last_error")
    op.drop_column("monitoring_configs", "running_locked_at")
    op.drop_column("monitoring_configs", "next_run_at")
    op.drop_column("monitoring_configs", "last_run_at")
    op.drop_column("monitoring_configs", "paused_at")
    op.drop_column("monitoring_configs", "interval_seconds")
    op.drop_column("analysis_runs", "retry_count")
    op.drop_column("analysis_runs", "attempt_number")
    op.drop_column("analysis_runs", "duration_seconds")
    op.drop_column("analysis_runs", "trigger_type")
