import uuid
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import (
    AnalysisResult,
    AnalysisRun,
    MonitoringConfig,
    Notification,
    Repository,
    RunStatus,
)
from app.services.auth import get_authenticated_user, require_csrf
from app.services.scheduler import PRODUCTION_INTERVALS
from app.models import User
from app.services.security_analyzer import (
    normalized_finding_fingerprint,
    normalize_security_presentation,
)


router = APIRouter(
    prefix="/dashboard",
    dependencies=[Depends(get_authenticated_user)],
)


class MonitoringUpdate(BaseModel):
    interval_seconds: int = Field(default=3600)
    enabled: bool = True

    @field_validator("interval_seconds")
    @classmethod
    def validate_interval(cls, value: int) -> int:
        if value not in PRODUCTION_INTERVALS:
            raise ValueError("Unsupported monitoring interval.")
        return value


@router.get("/history")
def history(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    repository: str | None = None,
    status: str | None = None,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
    search: str | None = None,
    db: Session = Depends(get_db),
    user: User = Depends(get_authenticated_user),
):
    query = (
        select(AnalysisRun)
        .join(Repository, Repository.id == AnalysisRun.repository_id)
        .where(AnalysisRun.user_id == user.id)
    )
    if repository:
        query = query.where(Repository.full_name.ilike(f"%{repository}%"))
    if status:
        try:
            run_status = RunStatus(status)
        except ValueError:
            raise HTTPException(status_code=422, detail="Invalid analysis status.")
        query = query.where(AnalysisRun.status == run_status)
    if date_from:
        query = query.where(AnalysisRun.started_at >= date_from)
    if date_to:
        query = query.where(AnalysisRun.started_at <= date_to)
    if search:
        query = query.where(
            Repository.full_name.ilike(f"%{search}%")
            | AnalysisRun.analysis_id.ilike(f"%{search}%")
            | AnalysisRun.commit_sha.ilike(f"%{search}%")
        )

    total = db.scalar(
        select(func.count()).select_from(query.subquery())
    ) or 0
    runs = db.scalars(
        query.order_by(AnalysisRun.started_at.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()

    output = []
    for run in runs:
        repository_row = db.get(Repository, run.repository_id)
        result = db.scalar(
            select(AnalysisResult).where(
                AnalysisResult.run_id == run.id,
                AnalysisResult.result_type == "repository_analysis",
            )
        )
        payload = result.payload if result else None
        summary = {}
        if payload:
            security = payload.get("security_analysis") or {}
            summary = {
                "security_findings": security.get("total_findings", 0),
                "architecture_components": len(
                    (payload.get("architecture_analysis") or {}).get("components", [])
                ),
                "database_insights": len(payload.get("database_artifact_files", []) or []),
                "change_impact_entities": len(
                    (payload.get("entity_graph") or {}).get("nodes", [])
                ),
            }
        output.append({
            "id": str(run.id),
            "analysis_id": run.analysis_id,
            "repository": repository_row.full_name if repository_row else None,
            "repository_id": str(run.repository_id),
            "branch": run.branch,
            "commit_sha": run.commit_sha,
            "started_at": run.started_at.isoformat(),
            "completed_at": run.completed_at.isoformat() if run.completed_at else None,
            "duration_seconds": run.duration_seconds,
            "analysis_type": run.trigger_type,
            "status": run.status.value,
            "is_latest_success": run.is_latest_success,
            "summary": summary,
        })
    return {
        "items": output,
        "page": page,
        "page_size": page_size,
        "total": total,
        "pages": max(1, (total + page_size - 1) // page_size),
    }


@router.get("/history/{run_id}")
def history_detail(
    run_id: str,
    db: Session = Depends(get_db),
    user: User = Depends(get_authenticated_user),
):
    try:
        run_uuid = uuid.UUID(run_id)
    except ValueError:
        raise HTTPException(status_code=404, detail="Analysis run was not found.")
    run = db.get(AnalysisRun, run_uuid)
    if run is None or run.user_id != user.id:
        raise HTTPException(status_code=404, detail="Analysis run was not found.")
    results = db.scalars(
        select(AnalysisResult).where(
            AnalysisResult.run_id == run.id,
            AnalysisResult.user_id == user.id,
        ).order_by(AnalysisResult.created_at.desc())
    ).all()
    repository_row = db.get(Repository, run.repository_id)
    primary_result = next(
        (result for result in results if result.result_type == "repository_analysis"),
        None,
    )
    payload = primary_result.payload if primary_result is not None else None
    if payload is not None:
        payload = dict(payload)
        payload["security_analysis"] = normalize_security_presentation(
            payload.get("security_analysis"),
            payload.get("coverage"),
        )

    previous_run = db.scalar(
        select(AnalysisRun)
        .where(
            AnalysisRun.repository_id == run.repository_id,
            AnalysisRun.user_id == user.id,
            AnalysisRun.status == RunStatus.completed,
            AnalysisRun.id != run.id,
            AnalysisRun.started_at < run.started_at,
        )
        .order_by(AnalysisRun.started_at.desc())
        .limit(1)
    )
    previous_payload = None
    if previous_run is not None:
        previous_result = db.scalar(
            select(AnalysisResult).where(
                AnalysisResult.run_id == previous_run.id,
                AnalysisResult.user_id == user.id,
                AnalysisResult.result_type == "repository_analysis",
            )
        )
        previous_payload = previous_result.payload if previous_result is not None else None
    if previous_payload is not None:
        previous_payload = dict(previous_payload)
        previous_payload["security_analysis"] = normalize_security_presentation(
            previous_payload.get("security_analysis"),
            previous_payload.get("coverage"),
        )

    def security_fingerprint(finding: dict) -> tuple:
        if finding.get("fingerprint"):
            return (str(finding["fingerprint"]),)
        rule_id = str(finding.get("rule_id") or finding.get("rule") or "")
        file_path = str(finding.get("file") or "")
        line = finding.get("line")
        evidence = str(finding.get("evidence") or "")
        return (
            normalized_finding_fingerprint(
                rule_id,
                file_path,
                int(line) if isinstance(line, int) else None,
                evidence,
            ),
        )

    comparison = {
        "previous_run_id": str(previous_run.id) if previous_run is not None else None,
        "previous_commit_sha": previous_run.commit_sha if previous_run is not None else None,
        "baseline_exists": previous_payload is not None,
        "security": {
            "new": [],
            "resolved": [],
            "modified": [],
        },
        "architecture": {"added": [], "removed": [], "unchanged": []},
        "database": {"added": [], "removed": [], "unchanged": [], "available": False},
        "change_impact": {"added": [], "removed": [], "unchanged": []},
    }
    if payload is not None and previous_payload is not None:
        current_security = (payload.get("security_analysis") or {}).get("findings") or []
        previous_security = (previous_payload.get("security_analysis") or {}).get("findings") or []
        current_by_key = {security_fingerprint(item): item for item in current_security}
        previous_by_key = {security_fingerprint(item): item for item in previous_security}
        current_keys = set(current_by_key)
        previous_keys = set(previous_by_key)

        def group_security(findings: list[dict]) -> list[dict]:
            grouped: dict[str, dict] = {}
            for finding in findings:
                rule_id = str(finding.get("rule_id") or finding.get("rule") or "")
                if rule_id not in grouped:
                    grouped[rule_id] = {
                        "rule_id": rule_id,
                        "title": finding.get("rule_name") or finding.get("title") or rule_id,
                        "severity": finding.get("severity") or "informational",
                        "count": 0,
                        "locations": [],
                    }
                location = str(finding.get("file") or "Unknown file")
                if isinstance(finding.get("line"), int):
                    location += f":{finding['line']}"
                if location not in grouped[rule_id]["locations"]:
                    grouped[rule_id]["locations"].append(location)
                grouped[rule_id]["count"] = int(grouped[rule_id]["count"]) + 1
                severity_order = {"critical": 4, "high": 3, "medium": 2, "low": 1, "informational": 0}
                if severity_order.get(str(finding.get("severity")), 0) > severity_order.get(str(grouped[rule_id]["severity"]), 0):
                    grouped[rule_id]["severity"] = finding.get("severity")
            return sorted(grouped.values(), key=lambda item: item["rule_id"])

        comparison["security"]["new"] = group_security([
            current_by_key[key] for key in sorted(current_keys - previous_keys)
        ])
        comparison["security"]["resolved"] = group_security([
            previous_by_key[key] for key in sorted(previous_keys - current_keys)
        ])
        comparison["security"]["modified"] = []
        for key in sorted(current_keys & previous_keys):
            current_finding = current_by_key[key]
            previous_finding = previous_by_key[key]
            compared_fields = (
                "title",
                "severity",
                "evidence",
                "confidence",
                "recommendation",
                "repo_risk_score",
            )
            if any(
                current_finding.get(field) != previous_finding.get(field)
                for field in compared_fields
            ):
                comparison["security"]["modified"].append({
                    "previous": previous_finding,
                    "current": current_finding,
                })

        current_arch = (payload.get("architecture_analysis") or {}).get("relationships") or []
        previous_arch = (previous_payload.get("architecture_analysis") or {}).get("relationships") or []

        def arch_fingerprint(item: dict) -> str:
            return "|".join([
                str(item.get("source_component") or item.get("source") or ""),
                str(item.get("target_component") or item.get("target") or ""),
                str(item.get("relationship_type") or ""),
            ])

        current_arch_keys = {arch_fingerprint(item) for item in current_arch}
        previous_arch_keys = {arch_fingerprint(item) for item in previous_arch}
        comparison["architecture"]["added"] = sorted(current_arch_keys - previous_arch_keys)
        comparison["architecture"]["removed"] = sorted(previous_arch_keys - current_arch_keys)
        comparison["architecture"]["unchanged"] = sorted(current_arch_keys & previous_arch_keys)

        current_entities = (payload.get("entity_graph") or {}).get("nodes") or []
        previous_entities = (previous_payload.get("entity_graph") or {}).get("nodes") or []

        def entity_fingerprint(item: dict) -> str:
            return f"{item.get('node_type')}|{item.get('label')}|{item.get('id')}"

        current_entity_keys = {entity_fingerprint(item) for item in current_entities}
        previous_entity_keys = {entity_fingerprint(item) for item in previous_entities}
        comparison["change_impact"]["added"] = sorted(current_entity_keys - previous_entity_keys)
        comparison["change_impact"]["removed"] = sorted(previous_entity_keys - current_entity_keys)
        comparison["change_impact"]["unchanged"] = sorted(current_entity_keys & previous_entity_keys)

        current_db = payload.get("database_artifact_files")
        previous_db = previous_payload.get("database_artifact_files")
        if isinstance(current_db, list) and isinstance(previous_db, list):
            current_db_keys = {
                f"{item.get('path')}|{item.get('content')}"
                for item in current_db
                if isinstance(item, dict)
            }
            previous_db_keys = {
                f"{item.get('path')}|{item.get('content')}"
                for item in previous_db
                if isinstance(item, dict)
            }
            comparison["database"] = {
                "added": sorted(current_db_keys - previous_db_keys),
                "removed": sorted(previous_db_keys - current_db_keys),
                "unchanged": sorted(current_db_keys & previous_db_keys),
                "available": True,
            }

    return {
        "id": str(run.id),
        "analysis_id": run.analysis_id,
        "repository_id": str(run.repository_id),
        "branch": run.branch,
        "commit_sha": run.commit_sha,
        "status": run.status.value,
        "trigger_type": run.trigger_type,
        "duration_seconds": run.duration_seconds,
        "started_at": run.started_at.isoformat(),
        "completed_at": run.completed_at.isoformat() if run.completed_at else None,
        "error_message": run.error_message,
        "repository": repository_row.full_name if repository_row else None,
        "owner": repository_row.owner if repository_row else None,
        "repository_name": repository_row.name if repository_row else None,
        "branch": run.branch or (repository_row.default_branch if repository_row else None),
        "comparison": comparison,
        "snapshot": payload,
        "results": [
            {"result_type": result.result_type, "payload": result.payload}
            for result in results
        ],
    }


@router.get("/monitoring")
def monitoring(
    db: Session = Depends(get_db),
    user: User = Depends(get_authenticated_user),
):
    rows = db.scalars(
        select(MonitoringConfig)
        .join(Repository, Repository.id == MonitoringConfig.repository_id)
        .where(MonitoringConfig.user_id == user.id)
        .order_by(MonitoringConfig.updated_at.desc())
    ).all()
    result = []
    for row in rows:
        repository = db.get(Repository, row.repository_id)
        latest_run = db.scalar(
            select(AnalysisRun)
            .where(
                AnalysisRun.user_id == user.id,
                AnalysisRun.repository_id == row.repository_id,
            )
            .order_by(AnalysisRun.started_at.desc())
            .limit(1)
        )
        result.append({
            "id": str(row.id),
            "repository_id": str(row.repository_id),
            "repository": repository.full_name if repository else "Unknown repository",
            "branch": repository.default_branch if repository else None,
            "enabled": row.enabled,
            "interval_seconds": row.interval_seconds,
            "paused_at": row.paused_at.isoformat() if row.paused_at else None,
            "last_run_at": row.last_run_at.isoformat() if row.last_run_at else None,
            "next_run_at": row.next_run_at.isoformat() if row.next_run_at else None,
            "last_error": row.last_error,
            "last_result": (
                latest_run.status.value
                if latest_run is not None
                else "never"
            ),
            "retry_count": row.retry_count,
        })
    return result


@router.post("/monitoring/{repository_id}", dependencies=[Depends(require_csrf)])
def upsert_monitoring(
    repository_id: str,
    payload: MonitoringUpdate,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(get_authenticated_user),
):
    if payload.interval_seconds not in PRODUCTION_INTERVALS:
        raise HTTPException(status_code=422, detail="Unsupported monitoring interval.")
    try:
        repository_uuid = uuid.UUID(repository_id)
    except ValueError:
        raise HTTPException(status_code=404, detail="Repository was not found.")
    repository = db.get(Repository, repository_uuid)
    if repository is None or repository.user_id != user.id:
        raise HTTPException(status_code=404, detail="Repository was not found.")

    config = db.scalar(
        select(MonitoringConfig).where(
            MonitoringConfig.user_id == user.id,
            MonitoringConfig.repository_id == repository.id,
        )
    )
    now = datetime.now(timezone.utc)
    if config is None:
        config = MonitoringConfig(
            user_id=user.id,
            repository_id=repository.id,
            enabled=payload.enabled,
            interval_seconds=payload.interval_seconds,
            next_run_at=now + timedelta(seconds=payload.interval_seconds) if payload.enabled else None,
        )
        db.add(config)
    else:
        config.enabled = payload.enabled
        config.interval_seconds = payload.interval_seconds
        config.paused_at = None if payload.enabled else now
        config.next_run_at = now + timedelta(seconds=payload.interval_seconds) if payload.enabled else None
        config.last_error = None if payload.enabled else config.last_error
    db.commit()
    db.refresh(config)
    return {
        "id": str(config.id),
        "repository_id": str(repository.id),
        "enabled": config.enabled,
        "interval_seconds": config.interval_seconds,
        "next_run_at": config.next_run_at.isoformat() if config.next_run_at else None,
    }


@router.delete("/monitoring/{repository_id}", dependencies=[Depends(require_csrf)])
def disable_monitoring(
    repository_id: str,
    db: Session = Depends(get_db),
    user: User = Depends(get_authenticated_user),
):
    try:
        repository_uuid = uuid.UUID(repository_id)
    except ValueError:
        raise HTTPException(status_code=404, detail="Repository was not found.")
    repository = db.get(Repository, repository_uuid)
    if repository is None or repository.user_id != user.id:
        raise HTTPException(status_code=404, detail="Repository was not found.")
    config = db.scalar(
        select(MonitoringConfig).where(
            MonitoringConfig.user_id == user.id,
            MonitoringConfig.repository_id == repository.id,
        )
    )
    if config is None:
        return {"disabled": True}
    db.delete(config)
    db.commit()
    return {"disabled": True}


@router.get("/notifications")
def notifications(
    unread_only: bool = False,
    db: Session = Depends(get_db),
    user: User = Depends(get_authenticated_user),
):
    query = select(Notification).where(Notification.user_id == user.id)
    if unread_only:
        query = query.where(Notification.read_at.is_(None))
    rows = db.scalars(query.order_by(Notification.created_at.desc()).limit(100)).all()
    return [
        {
            "id": str(row.id),
            "type": row.type,
            "title": row.title,
            "message": row.message,
            "payload": row.payload,
            "read": row.read_at is not None,
            "created_at": row.created_at.isoformat(),
            "analysis_run_id": str(row.analysis_run_id) if row.analysis_run_id else None,
        }
        for row in rows
    ]


@router.post("/notifications/{notification_id}/read", dependencies=[Depends(require_csrf)])
def mark_notification_read(
    notification_id: str,
    db: Session = Depends(get_db),
    user: User = Depends(get_authenticated_user),
):
    try:
        notification_uuid = uuid.UUID(notification_id)
    except ValueError:
        raise HTTPException(status_code=404, detail="Notification was not found.")
    notification = db.get(Notification, notification_uuid)
    if notification is None or notification.user_id != user.id:
        raise HTTPException(status_code=404, detail="Notification was not found.")
    notification.read_at = datetime.now(timezone.utc)
    db.commit()
    return {"id": str(notification.id), "read": True}
