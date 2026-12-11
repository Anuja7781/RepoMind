import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import Base, get_db
from app.models import AuthSession, User
from app.routers.auth import router as auth_router

from app.services.auth import hash_password, validate_password, verify_password


def test_password_hashing_does_not_store_plaintext():
    password = "A-Strong-Password-123"
    password_hash = hash_password(password)

    assert password_hash != password
    assert password not in password_hash
    assert verify_password(password_hash, password)
    assert not verify_password(password_hash, "A-Different-Password-123")


@pytest.mark.parametrize(
    ("password", "expected"),
    [
        ("Short1!", "at least 12"),
        ("alllowercase1!", "uppercase"),
        ("ALLUPPERCASE1!", "lowercase"),
        ("NoNumbersHere!", "number"),
        ("NoSymbol123ABC", "symbol"),
    ],
)
def test_password_strength_validation(password, expected):
    assert expected in validate_password(password)


@pytest.fixture
def auth_client():
    engine = create_engine(
        "sqlite+pysqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    session_local = sessionmaker(bind=engine, expire_on_commit=False)

    application = FastAPI()
    application.include_router(auth_router)

    def override_db():
        with session_local() as session:
            yield session

    application.dependency_overrides[get_db] = override_db
    with TestClient(application) as client:
        yield client


def test_registration_login_session_logout_and_duplicate(auth_client):
    registration = auth_client.post(
        "/auth/register",
        json={
            "full_name": "Ada Lovelace",
            "email": "ADA@example.com",
            "password": "A-Strong-Password-123",
            "confirm_password": "A-Strong-Password-123",
        },
    )
    assert registration.status_code == 200
    assert registration.json()["email"] == "ada@example.com"

    duplicate = auth_client.post(
        "/auth/register",
        json={
            "full_name": "Other User",
            "email": "ada@example.com",
            "password": "A-Strong-Password-123",
            "confirm_password": "A-Strong-Password-123",
        },
    )
    assert duplicate.status_code == 409

    session = auth_client.get("/auth/session")
    assert session.status_code == 200
    assert session.json()["name"] == "Ada Lovelace"

    auth_client.cookies.clear()
    invalid = auth_client.post(
        "/auth/login",
        json={"email": "ada@example.com", "password": "wrong-password"},
    )
    assert invalid.status_code == 401

    valid = auth_client.post(
        "/auth/login",
        json={"email": "ada@example.com", "password": "A-Strong-Password-123"},
    )
    assert valid.status_code == 200

    logout = auth_client.post("/auth/logout")
    assert logout.status_code == 200
    assert auth_client.get("/auth/session").status_code == 401
