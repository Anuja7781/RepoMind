import os
from collections.abc import Iterator
from pathlib import Path
from urllib.parse import quote_plus

from dotenv import load_dotenv
from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker
from fastapi import HTTPException


load_dotenv(Path(__file__).resolve().parents[1] / ".env")


class Base(DeclarativeBase):
    pass


def database_url() -> str | None:
    password = os.getenv("REPOMIND_DB_PASSWORD")
    if not password:
        return None
    return (
        f"postgresql+psycopg://repomind_app:{quote_plus(password)}"
        "@localhost:5432/repomind_db"
    )


_engine = create_engine(database_url(), pool_pre_ping=True) if database_url() else None
SessionLocal = sessionmaker(bind=_engine, expire_on_commit=False, class_=Session) if _engine else None


def get_db() -> Iterator[Session]:
    if SessionLocal is None:
        raise HTTPException(
            status_code=503,
            detail="PostgreSQL is not configured. Set REPOMIND_DB_PASSWORD in backend/.env.",
        )
    with SessionLocal() as session:
        yield session
