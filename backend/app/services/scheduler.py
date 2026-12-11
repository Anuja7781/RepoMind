import asyncio
import hashlib
import logging
import time
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import SessionLocal
from app.models import (
    AnalysisChange,
    AnalysisResult,
    AnalysisRun,
    MonitoringConfig,
    Notification,
    Repository,
    RunStatus,
)
from app.services.database_graph import DatabaseGraphAnalyzer
from app.services.github_service import GitHubService
from app.services.persistence import persist_repository, persist_successful_analysis


logger = logging.getLogger(__name__)
PRODUCTION_INTERVALS = {900, 1800, 3600, 21600, 43200, 86400}
STALE_LOCK_SECONDS = 1800


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def fingerprint_security(analysis) -> set[str]:
    return {
        getattr(item, "fingerprint", None)
        or f"{item.rule_id or item.rule}|{item.file}|{item.line}|{item.evidence}"
        for item in analysis.security_analysis.findings
    }


def fingerprint_architecture(analysis) -> set[str]:
    architecture = analysis.architecture_analysis
    components = {
        f"{item.name}|{item.component_type}|{','.join(sorted(item.files))}"
        for item in architecture.components
    }
    relationships = {
        f"{item.source_component}|{item.target_component}|{item.relationship_type}"
        for item in architecture.relationships
    }
    return components | relationships


def fingerprint_database(analysis) -> set[str]:
    try:
        graph = DatabaseGraphAnalyzer().analyze_repository(analysis)
    except Exception:
        return set()
    nodes = {
        f"{item.technology}|{item.node_type}|{item.label}|{item.database_name}|{item.schema_name}"
        for item in graph.graph.nodes
    }
    edges = {
        f"{item.technology}|{item.source}|{item.target}|{item.relationship_type}"
        for item in graph.graph.edges
    }
    return nodes | edges


def fingerprint_impact(analysis) -> set[str]:
    nodes = {
        f"{item.id}|{item.label}|{item.node_type}"
        for item in analysis.entity_graph.nodes
    }
    edges = {
        f"{item.source}|{item.target}|{item.relationship}"
        for item in analysis.entity_graph.edges
    }
    return nodes | edges


def changes_for_category(previous_payload: dict, current, category: str) -> list[dict]:
    try:
        previous = type(current).model_validate(previous_payload)
    except Exception:
        return []

    if category == "security":
        before = fingerprint_security(previous)
        after = fingerprint_security(current)
    elif category == "architecture":
        before = fingerprint_architecture(previous)
        after = fingerprint_architecture(current)
    elif category == "database":
        before = fingerprint_database(previous)
        after = fingerprint_database(current)
    else:
        before = fingerprint_impact(previous)
        after = fingerprint_impact(current)

    if before == after:
        return []
    return [{
        "new": len(after - before),
        "resolved": len(before - after),
        "changed": len((before ^ after)),
    }]


class ScheduledAnalysisWorker:
    def __init__(self) -> None:
        self.running: set[str] = set()
        self._task: asyncio.Task | None = None

    async def start(self) -> None:
        self._task = asyncio.create_task(self.loop())

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass

    async def loop(self) -> None:
        while True:
            logger.warning("Scheduled analysis worker checking due configurations")
            await self.run_due()
            await asyncio.sleep(15)

    async def run_due(self) -> None:
        if SessionLocal is None:
            return
        with SessionLocal() as db:
            now = utc_now()
            configs = db.scalars(
                select(MonitoringConfig).where(
                    MonitoringConfig.enabled.is_(True),
                    MonitoringConfig.next_run_at.is_not(None),
                    MonitoringConfig.next_run_at <= now,
                )
            ).all()
            for config in configs:
                if (
                    str(config.id) in self.running
                    or (
                        config.running_locked_at is not None
                        and config.running_locked_at
                        > now - timedelta(seconds=STALE_LOCK_SECONDS)
                    )
                ):
                    continue
                config.running_locked_at = now
                db.commit()
                self.running.add(str(config.id))
                await asyncio.to_thread(self._execute, config.id)
                self.running.discard(str(config.id))

    async def execute(self, config_id: uuid.UUID) -> None:
        key = str(config_id)
        try:
            await asyncio.to_thread(self._execute, config_id)
        except Exception as error:
            logger.exception("Scheduled analysis failed: %s", error)
        finally:
            self.running.discard(key)

    def _execute(self, config_id: uuid.UUID) -> None:
        if SessionLocal is None:
            return
        logger.info("Scheduled analysis worker executing config %s", config_id)
        with SessionLocal() as db:
            config = db.get(MonitoringConfig, config_id)
            if config is None or not config.enabled:
                return
            repository = db.get(Repository, config.repository_id)
            if repository is None:
                config.enabled = False
                config.running_locked_at = None
                config.last_error = "Repository no longer exists."
                db.commit()
                return

            previous = db.scalar(
                select(AnalysisRun).where(
                    AnalysisRun.repository_id == repository.id,
                    AnalysisRun.status == RunStatus.completed,
                    AnalysisRun.is_latest_success.is_(True),
                )
            )
            previous_payload = None
            if previous is not None:
                previous_result = db.scalar(
                    select(AnalysisResult).where(
                        AnalysisResult.run_id == previous.id,
                        AnalysisResult.result_type == "repository_analysis",
                    )
                )
                previous_payload = previous_result.payload if previous_result else None

            run = AnalysisRun(
                user_id=config.user_id,
                repository_id=repository.id,
                status=RunStatus.running,
                trigger_type="scheduled",
                attempt_number=config.retry_count + 1,
                retry_count=config.retry_count,
                branch=repository.default_branch,
            )
            db.add(run)
            db.flush()

            started = time.monotonic()
            try:
                analysis = asyncio.run(GitHubService().analyze_repository(repository.normalized_url))
                duration = time.monotonic() - started
                run.analysis_id = analysis.analysis_id
                run.commit_sha = analysis.coverage.commit_id
                run.branch = analysis.coverage.branch or repository.default_branch
                db.flush()
                run = persist_successful_analysis(
                    db,
                    config.user_id,
                    analysis,
                    trigger_type="scheduled",
                    duration_seconds=duration,
                    attempt_number=config.retry_count + 1,
                    retry_count=config.retry_count,
                )
                config.last_run_at = utc_now()
                config.next_run_at = utc_now() + timedelta(seconds=config.interval_seconds)
                config.running_locked_at = None
                config.last_error = None
                config.retry_count = 0

                if previous_payload is not None:
                    self._record_changes(db, previous_payload, analysis, previous, run)
                db.commit()
            except Exception as error:
                run.status = RunStatus.failed
                run.error_message = str(error)
                run.completed_at = utc_now()
                run.duration_seconds = time.monotonic() - started
                run.trigger_type = "scheduled"
                run.retry_count = config.retry_count
                config.retry_count = min(config.retry_count + 1, 3)
                config.last_error = str(error)
                config.last_run_at = utc_now()
                config.next_run_at = utc_now() + timedelta(
                    seconds=60 if config.retry_count < 3 else config.interval_seconds
                )
                config.running_locked_at = None
                db.commit()
                logger.warning("Scheduled analysis failed for repository %s: %s", repository.full_name, error)

    def _record_changes(
        self,
        db: Session,
        previous_payload: dict,
        current,
        previous: AnalysisRun,
        run: AnalysisRun,
    ) -> None:
        for category in ("security", "architecture", "database", "impact"):
            differences = changes_for_category(previous_payload, current, category)
            if not differences:
                continue
            difference = differences[0]
            new_count = difference["new"]
            resolved_count = difference["resolved"]
            status = "changed"
            title = f"{category.title()} analysis changed"
            if new_count and not resolved_count:
                status = "new"
                title = f"New {category} findings detected"
            elif resolved_count and not new_count:
                status = "resolved"
                title = f"{category.title()} findings resolved"

            change = AnalysisChange(
                run_id=run.id,
                previous_run_id=previous.id,
                user_id=run.user_id,
                repository_id=run.repository_id,
                change_type=status,
                change_category=category,
                status=status,
                title=title,
                details=difference,
            )
            db.add(change)
            db.flush()
            db.add(Notification(
                user_id=run.user_id,
                repository_id=run.repository_id,
                analysis_run_id=run.id,
                type=f"{category}_change",
                title=title,
                message=(
                    f"{new_count} new, {resolved_count} resolved, "
                    f"{difference['changed']} changed items in {category} analysis."
                ),
                payload={
                    "analysis_run_id": str(run.id),
                    "previous_run_id": str(previous.id),
                    "change_category": category,
                    "change_status": status,
                },
            ))
