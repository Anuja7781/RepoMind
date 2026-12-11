import uuid
from datetime import datetime, timezone

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.models import (
    AnalysisResult,
    AnalysisRun,
    Finding,
    Repository,
    RunStatus,
    User,
)
from app.schemas import RepositoryAnalysis


def persist_repository(db: Session, user_id: uuid.UUID, analysis: RepositoryAnalysis) -> Repository:
    full_name = f"{analysis.owner}/{analysis.name}"
    repository = db.scalar(
        select(Repository).where(
            Repository.user_id == user_id,
            Repository.full_name == full_name,
        )
    )
    if repository is None:
        repository = Repository(
            user_id=user_id,
            provider="github",
            owner=analysis.owner,
            name=analysis.name,
            full_name=full_name,
            normalized_url=analysis.normalized_repository_url
            or f"https://github.com/{full_name}",
            default_branch=analysis.default_branch,
            metadata_json={
                "description": analysis.description,
                "stars": analysis.stars,
                "forks": analysis.forks,
                "repository_size": analysis.repository_size,
                "languages": analysis.languages,
            },
        )
        db.add(repository)
    else:
        repository.normalized_url = analysis.normalized_repository_url or repository.normalized_url
        repository.default_branch = analysis.default_branch
        repository.metadata_json = {
            "description": analysis.description,
            "stars": analysis.stars,
            "forks": analysis.forks,
            "repository_size": analysis.repository_size,
            "languages": analysis.languages,
        }
    db.flush()
    return repository


def persist_successful_analysis(
    db: Session,
    user_id: uuid.UUID,
    analysis: RepositoryAnalysis,
    trigger_type: str = "manual",
    duration_seconds: float | None = None,
    attempt_number: int = 1,
    retry_count: int = 0,
) -> AnalysisRun:
    repository = persist_repository(db, user_id, analysis)
    commit_sha = analysis.coverage.commit_id

    run = db.scalar(
        select(AnalysisRun).where(
            AnalysisRun.repository_id == repository.id,
            AnalysisRun.analysis_id == analysis.analysis_id,
        )
    )
    if run is None:
        run = AnalysisRun(
            user_id=user_id,
            repository_id=repository.id,
            analysis_id=analysis.analysis_id,
            commit_sha=commit_sha,
            branch=analysis.coverage.branch or analysis.default_branch,
            status=RunStatus.running,
            trigger_type=trigger_type,
            duration_seconds=duration_seconds,
            attempt_number=attempt_number,
            retry_count=retry_count,
        )
        db.add(run)
        db.flush()

    run.status = RunStatus.completed
    run.trigger_type = trigger_type
    run.duration_seconds = duration_seconds
    run.attempt_number = attempt_number
    run.retry_count = retry_count
    run.commit_sha = commit_sha
    run.branch = analysis.coverage.branch or analysis.default_branch
    run.completed_at = datetime.now(timezone.utc)
    run.error_message = None

    db.execute(
        update(AnalysisRun)
        .where(
            AnalysisRun.repository_id == repository.id,
            AnalysisRun.status == RunStatus.completed,
            AnalysisRun.is_latest_success == True,
            AnalysisRun.id != run.id,
        )
        .values(is_latest_success=False)
    )

    run.is_latest_success = True

    result_payload = analysis.model_dump(mode="json")
    result = db.scalar(
        select(AnalysisResult).where(
            AnalysisResult.run_id == run.id,
            AnalysisResult.result_type == "repository_analysis",
        )
    )
    if result is None:
        result = AnalysisResult(
            run_id=run.id,
            repository_id=repository.id,
            user_id=user_id,
            result_type="repository_analysis",
            commit_sha=commit_sha,
            payload=result_payload,
        )
        db.add(result)
        db.flush()
    else:
        result.payload = result_payload
        result.commit_sha = commit_sha

    security = analysis.security_analysis
    for finding in security.findings:
        external_id = finding.id or f"security-{finding.rule}-{finding.file}-{finding.line}"
        existing = db.scalar(
            select(Finding).where(
                Finding.run_id == run.id,
                Finding.finding_external_id == external_id,
            )
        )
        evidence = {
            "description": finding.description,
            "impact": finding.impact,
            "recommendation": finding.recommendation,
            "evidence": finding.evidence,
            "cwe": finding.cwe,
            "owasp": finding.owasp,
        }
        if existing is None:
            db.add(Finding(
                run_id=run.id,
                result_id=result.id,
                finding_external_id=external_id,
                severity=finding.severity,
                category=finding.category,
                title=finding.title,
                file_path=finding.file,
                line=finding.line,
                evidence=evidence,
            ))
        else:
            existing.severity = finding.severity
            existing.category = finding.category
            existing.title = finding.title
            existing.file_path = finding.file
            existing.line = finding.line
            existing.evidence = evidence

    db.commit()
    db.refresh(run)
    return run
