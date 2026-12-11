from datetime import datetime, timezone
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select, exists
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import AnalysisRun, AuthSession, Repository, RunStatus, User
from app.services.auth import (
    CSRF_COOKIE,
    SESSION_COOKIE,
    create_session,
    get_authenticated_user,
    hash_password,
    login_limiter,
    normalize_email,
    require_csrf,
    validate_password,
    verify_password,
)


router = APIRouter(prefix="/auth", tags=["authentication"])


class RegisterRequest(BaseModel):
    full_name: str = Field(min_length=2, max_length=200)
    email: str = Field(min_length=3, max_length=320)
    password: str = Field(min_length=12, max_length=128)
    confirm_password: str

    @field_validator("email")
    @classmethod
    def valid_email(cls, value: str) -> str:
        import re
        if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", value.strip()):
            raise ValueError("Enter a valid email address.")
        return value.strip()


class LoginRequest(BaseModel):
    email: str = Field(min_length=3, max_length=320)
    password: str = Field(min_length=1, max_length=128)


class AuthUserResponse(BaseModel):
    id: str
    name: str
    email: str


def user_response(user: User) -> dict:
    return {"id": str(user.id), "name": user.name, "email": user.email}


@router.post("/register", response_model=AuthUserResponse)
def register(payload: RegisterRequest, response: Response, db: Session = Depends(get_db)):
    if payload.password != payload.confirm_password:
        raise HTTPException(status_code=422, detail="Passwords do not match.")
    strength_error = validate_password(payload.password)
    if strength_error:
        raise HTTPException(status_code=422, detail=strength_error)

    email = normalize_email(payload.email)
    existing = db.scalar(select(User).where(User.email == email))
    if existing is not None:
        if existing.password_hash is None:
            existing.name = payload.full_name.strip()
            existing.password_hash = hash_password(payload.password)
            existing.account_status = "active"
            existing.email_verified_at = None
            db.commit()
            db.refresh(existing)
            create_session(db, existing, response)
            return user_response(existing)
        raise HTTPException(status_code=409, detail="An account already exists for this email.")

    user = User(
        name=payload.full_name.strip(),
        email=email,
        password_hash=hash_password(payload.password),
        account_status="active",
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    create_session(db, user, response)
    return user_response(user)


@router.post("/login", response_model=AuthUserResponse)
def login(payload: LoginRequest, request: Request, response: Response, db: Session = Depends(get_db)):
    retry_after = login_limiter.retry_after(normalize_email(payload.email))
    if retry_after is not None:
        raise HTTPException(
            status_code=429,
            detail="Too many sign-in attempts. Try again shortly.",
            headers={"Retry-After": str(retry_after)},
        )

    user = db.scalar(select(User).where(User.email == normalize_email(payload.email)))
    valid = verify_password(user.password_hash if user else None, payload.password)
    if user is None or not valid or user.account_status != "active":
        raise HTTPException(status_code=401, detail="Email or password is incorrect.")
    create_session(db, user, response)
    return user_response(user)


@router.get("/session", response_model=AuthUserResponse)
def session(user: Annotated[User, Depends(get_authenticated_user)]):
    return user_response(user)


@router.post("/logout")
def logout(
    response: Response,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(get_authenticated_user),
):
    require_csrf(request)
    session = getattr(request.state, "auth_session", None)
    if session is not None:
        session.revoked_at = datetime.now(timezone.utc)
        db.commit()
    response.delete_cookie(SESSION_COOKIE, path="/")
    response.delete_cookie(CSRF_COOKIE, path="/")
    return {"logged_out": True}


@router.get("/repositories")
def repositories(
    db: Session = Depends(get_db),
    user: User = Depends(get_authenticated_user),
):
    successful_run_exists = exists(
        select(1).where(
            AnalysisRun.repository_id == Repository.id,
            AnalysisRun.user_id == user.id,
            AnalysisRun.status == RunStatus.completed,
            AnalysisRun.is_latest_success.is_(True),
        )
    )
    rows = db.scalars(
        select(Repository)
        .where(
            Repository.user_id == user.id,
            successful_run_exists,
        )
        .order_by(Repository.updated_at.desc())
    ).all()
    return [
        {
            "id": str(row.id),
            "provider": row.provider,
            "owner": row.owner,
            "name": row.name,
            "full_name": row.full_name,
            "normalized_url": row.normalized_url,
            "default_branch": row.default_branch,
            "metadata": row.metadata_json,
            "updated_at": row.updated_at.isoformat(),
        }
        for row in rows
    ]


@router.get("/analysis-history")
def analysis_history(
    db: Session = Depends(get_db),
    user: User = Depends(get_authenticated_user),
):
    runs = db.scalars(
        select(AnalysisRun)
        .where(AnalysisRun.user_id == user.id)
        .order_by(AnalysisRun.started_at.desc())
        .limit(100)
    ).all()
    return [
        {
            "id": str(run.id),
            "repository_id": str(run.repository_id),
            "analysis_id": run.analysis_id,
            "commit_sha": run.commit_sha,
            "branch": run.branch,
            "status": run.status.value,
            "is_latest_success": run.is_latest_success,
            "started_at": run.started_at.isoformat(),
            "completed_at": run.completed_at.isoformat() if run.completed_at else None,
        }
        for run in runs
    ]
