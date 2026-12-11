import uuid
from datetime import datetime, timedelta, timezone

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import Base, get_db
from app.models import AnalysisResult, AnalysisRun, Repository, RunStatus, User
from app.routers.dashboard import router as dashboard_router
from app.services.auth import get_authenticated_user


@pytest.fixture
def history_client():
    engine = create_engine(
        "sqlite+pysqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    session_local = sessionmaker(bind=engine, expire_on_commit=False)

    app = FastAPI()
    app.include_router(dashboard_router)

    with session_local() as db:
        user = User(id=uuid.uuid4(), name="Owner", email="owner@example.com", password_hash="hash", account_status="active")
        other = User(id=uuid.uuid4(), name="Other", email="other@example.com", password_hash="hash", account_status="active")
        db.add_all([user, other])
        db.flush()
        repository = Repository(
            user_id=user.id,
            provider="github",
            owner="octocat",
            name="Hello-World",
            full_name="octocat/Hello-World",
            normalized_url="https://github.com/octocat/Hello-World",
            default_branch="master",
        )
        db.add(repository)
        db.flush()

        now = datetime.now(timezone.utc)
        previous = AnalysisRun(
            user_id=user.id,
            repository_id=repository.id,
            analysis_id="analysis-old",
            commit_sha="abc",
            branch="master",
            status=RunStatus.completed,
            is_latest_success=False,
            trigger_type="manual",
            started_at=now - timedelta(hours=1),
            completed_at=now - timedelta(minutes=59),
        )
        current = AnalysisRun(
            user_id=user.id,
            repository_id=repository.id,
            analysis_id="analysis-current",
            commit_sha="def",
            branch="master",
            status=RunStatus.completed,
            is_latest_success=True,
            trigger_type="scheduled",
            started_at=now,
            completed_at=now + timedelta(seconds=3),
        )
        db.add_all([previous, current])
        db.flush()

        previous_payload = {
            "security_analysis": {
                "findings": [
                    {"rule": "sql_concat", "rule_id": "SEC-007", "file": "app.py", "line": 10, "title": "Old title", "severity": "high", "evidence": "new", "confidence": "high"},
                ]
            },
            "architecture_analysis": {"relationships": [{"source_component": "api", "target_component": "db", "relationship_type": "imports"}]},
            "entity_graph": {"nodes": [{"id": "old", "label": "Old", "node_type": "function"}]},
            "database_artifact_files": [{"path": "schema.sql", "content": "CREATE TABLE old(id int);"}],
        }
        current_payload = {
            "security_analysis": {
                "findings": [
                    {"rule": "sql_concat", "rule_id": "SEC-007", "file": "app.py", "line": 10, "title": "New title", "severity": "critical", "evidence": "new", "confidence": "high"},
                    {"rule": "ssrf", "rule_id": "SEC-016", "file": "fetch.py", "line": 4, "title": "Potential SSRF", "severity": "high", "evidence": "requests.get(url)", "confidence": "medium"},
                ]
            },
            "architecture_analysis": {"relationships": [{"source_component": "api", "target_component": "cache", "relationship_type": "imports"}]},
            "entity_graph": {"nodes": [{"id": "new", "label": "New", "node_type": "function"}]},
            "database_artifact_files": [{"path": "schema.sql", "content": "CREATE TABLE new(id int);"}],
        }
        db.add_all([
            AnalysisResult(run_id=previous.id, repository_id=repository.id, user_id=user.id, result_type="repository_analysis", commit_sha="abc", payload=previous_payload),
            AnalysisResult(run_id=current.id, repository_id=repository.id, user_id=user.id, result_type="repository_analysis", commit_sha="def", payload=current_payload),
        ])
        db.commit()

        ids = {
            "user": user.id,
            "other": other.id,
            "repository": repository.id,
            "previous": previous.id,
            "current": current.id,
        }

    def override_db():
        with session_local() as db:
            yield db

    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_authenticated_user] = lambda: User(id=ids["user"], name="Owner", email="owner@example.com", password_hash="hash", account_status="active")

    with TestClient(app) as client:
        yield client, ids


def test_history_detail_returns_readable_snapshot_and_comparison(history_client):
    client, ids = history_client
    response = client.get(f"/dashboard/history/{ids['current']}")

    assert response.status_code == 200
    detail = response.json()
    assert detail["repository"] == "octocat/Hello-World"
    assert detail["snapshot"]["security_analysis"]["findings"][0]["title"] == "New title"
    assert detail["comparison"]["baseline_exists"] is True
    assert len(detail["comparison"]["security"]["new"]) == 1
    assert len(detail["comparison"]["security"]["modified"]) == 1
    assert detail["comparison"]["architecture"]["added"] == ["api|cache|imports"]
    assert detail["comparison"]["database"]["available"] is True


def test_history_detail_rejects_another_users_run(history_client):
    client, ids = history_client
    response = client.get(f"/dashboard/history/{uuid.uuid4()}")
    assert response.status_code == 404
