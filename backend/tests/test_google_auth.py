"""Tests for @ucsd.edu student Google OAuth login, domain enforcement, and roster linking."""

from collections.abc import AsyncIterator
from typing import Any
from unittest.mock import patch

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import settings
from app.db.models import Course, Instructor, RosterEntry, Student
from app.db.session import Base, get_db
from app.main import app


@pytest.fixture
async def gauth_client() -> AsyncIterator[tuple[AsyncClient, AsyncSession, Course]]:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)

    orig_client_id = settings.google_client_id
    orig_pw_enabled = settings.enable_student_password_auth
    settings.google_client_id = "test-client-id.apps.googleusercontent.com"

    try:
        async with factory() as session:
            inst = Instructor(email="prof@ucsd.edu", password_hash="h", name="Prof. Marko")
            session.add(inst)
            await session.flush()

            course = Course(instructor_id=inst.id, code="MAE-008", term="Fall 2026")
            session.add(course)
            await session.commit()

            async def _override_db() -> AsyncIterator[AsyncSession]:
                yield session

            app.dependency_overrides[get_db] = _override_db
            try:
                async with AsyncClient(
                    transport=ASGITransport(app=app), base_url="http://testserver"
                ) as client:
                    yield client, session, course
            finally:
                app.dependency_overrides.clear()
    finally:
        settings.google_client_id = orig_client_id
        settings.enable_student_password_auth = orig_pw_enabled
        await engine.dispose()


@pytest.mark.asyncio
async def test_auth_config_returns_non_secret_settings(
    gauth_client: tuple[AsyncClient, AsyncSession, Course],
) -> None:
    client, _, _ = gauth_client
    resp = await client.get("/api/v1/auth/config")
    assert resp.status_code == 200
    assert resp.json() == {
        "googleClientId": "test-client-id.apps.googleusercontent.com",
        "studentPasswordAuthEnabled": True,
    }


@pytest.mark.asyncio
async def test_google_login_auto_creates_and_links_rostered_student(
    gauth_client: tuple[AsyncClient, AsyncSession, Course],
) -> None:
    client, session, course = gauth_client
    entry = RosterEntry(
        course_id=course.id,
        pid="A12345678",
        email="alice@ucsd.edu",
        first_name="Alice",
        last_name="Triton",
    )
    session.add(entry)
    await session.commit()

    claims: dict[str, Any] = {
        "iss": "https://accounts.google.com",
        "sub": "google-sub-alice",
        "email": "alice@ucsd.edu",
        "email_verified": True,
        "hd": "ucsd.edu",
        "given_name": "Alice",
        "family_name": "Triton",
    }

    with patch("app.core.google_auth.id_token.verify_oauth2_token", return_value=claims):
        resp = await client.post("/api/v1/auth/student/google", json={"credential": "x" * 20})

    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body["student"]["firstName"] == "Alice"
    assert "student_session" in resp.cookies

    await session.refresh(entry)
    assert entry.student_id is not None

    # Returning login matches by google_sub directly.
    with patch("app.core.google_auth.id_token.verify_oauth2_token", return_value=claims):
        again = await client.post("/api/v1/auth/student/google", json={"credential": "x" * 20})
    assert again.status_code == 200
    assert again.json()["student"]["id"] == body["student"]["id"]


@pytest.mark.asyncio
async def test_google_login_rejects_non_ucsd_and_unverified_and_invalid_tokens(
    gauth_client: tuple[AsyncClient, AsyncSession, Course],
) -> None:
    client, _, _ = gauth_client

    non_ucsd: dict[str, Any] = {
        "iss": "accounts.google.com",
        "sub": "sub-gmail",
        "email": "student@gmail.com",
        "email_verified": True,
    }
    with patch("app.core.google_auth.id_token.verify_oauth2_token", return_value=non_ucsd):
        r1 = await client.post("/api/v1/auth/student/google", json={"credential": "x" * 20})
    assert r1.status_code == 403

    unverified: dict[str, Any] = {
        "iss": "accounts.google.com",
        "sub": "sub-unverified",
        "email": "bob@ucsd.edu",
        "email_verified": False,
        "hd": "ucsd.edu",
    }
    with patch("app.core.google_auth.id_token.verify_oauth2_token", return_value=unverified):
        r2 = await client.post("/api/v1/auth/student/google", json={"credential": "x" * 20})
    assert r2.status_code == 403

    with patch(
        "app.core.google_auth.id_token.verify_oauth2_token",
        side_effect=ValueError("bad sig"),
    ):
        r3 = await client.post("/api/v1/auth/student/google", json={"credential": "x" * 20})
    assert r3.status_code == 401


@pytest.mark.asyncio
async def test_unrostered_google_user_needs_pid_and_prevents_hijack(
    gauth_client: tuple[AsyncClient, AsyncSession, Course],
) -> None:
    client, session, course = gauth_client
    existing = Student(
        pid="A99999999",
        email="taken@ucsd.edu",
        google_sub="sub-owner",
        first_name="Taken",
        last_name="Student",
        password_hash=None,
    )
    session.add(existing)
    late_entry = RosterEntry(
        course_id=course.id,
        pid="A55555555",
        email="different-alias@ucsd.edu",
        first_name="Carol",
        last_name="Late",
    )
    session.add(late_entry)
    await session.commit()

    claims: dict[str, Any] = {
        "iss": "https://accounts.google.com",
        "sub": "sub-carol",
        "email": "carol@ucsd.edu",
        "email_verified": True,
        "hd": "ucsd.edu",
        "given_name": "Carol",
        "family_name": "Late",
    }
    with patch("app.core.google_auth.id_token.verify_oauth2_token", return_value=claims):
        step1 = await client.post("/api/v1/auth/student/google", json={"credential": "x" * 20})

    assert step1.status_code == 200
    assert step1.json()["status"] == "needs_pid"
    pending_token = step1.json()["pendingToken"]

    # Trying to claim a PID already bound to another google_sub fails with 409.
    hijack = await client.post(
        "/api/v1/auth/student/google/complete",
        json={"pendingToken": pending_token, "pid": "A99999999"},
    )
    assert hijack.status_code == 409

    # Supplying her own PID succeeds, creates account, and links her roster entry.
    complete = await client.post(
        "/api/v1/auth/student/google/complete",
        json={"pendingToken": pending_token, "pid": "A55555555"},
    )
    assert complete.status_code == 200
    assert complete.json()["status"] == "ok"
    assert "student_session" in complete.cookies

    student_row = (
        await session.execute(select(Student).where(Student.pid == "A55555555"))
    ).scalar_one()
    assert student_row.google_sub == "sub-carol"


@pytest.mark.asyncio
async def test_password_auth_disabled_returns_403(
    gauth_client: tuple[AsyncClient, AsyncSession, Course],
) -> None:
    client, _, _ = gauth_client
    settings.enable_student_password_auth = False

    reg = await client.post(
        "/api/v1/auth/student/register",
        json={
            "pid": "A10101010",
            "firstName": "Test",
            "lastName": "User",
            "password": "password123",
        },
    )
    assert reg.status_code == 403

    login = await client.post(
        "/api/v1/auth/student/login",
        json={"pid": "A10101010", "password": "password123"},
    )
    assert login.status_code == 403
