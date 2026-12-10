"""Defensive security verification tests covering:
1. Authentication, sessions, and cookie flags
2. Authorization, RBAC, IDOR, and solution-leakage prevention
3. CORS origin restrictions
4. SQL injection resilience and input validation
"""

import uuid
from collections.abc import AsyncIterator

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import Settings
from app.core.security import (
    INSTRUCTOR_COOKIE,
    STUDENT_COOKIE,
    create_instructor_token,
    create_student_token,
    hash_password,
)
from app.db.models import (
    Assignment,
    AssignmentProblem,
    Course,
    Instructor,
    RosterEntry,
    Student,
)
from app.db.session import Base, get_db
from app.main import app


@pytest.fixture
async def sec_client() -> AsyncIterator[tuple[AsyncClient, dict[str, uuid.UUID]]]:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)

    async with factory() as session:
        inst_a = Instructor(
            email="inst_a@university.edu",
            name="Instructor A",
            password_hash=hash_password("StrongPassA1!"),
        )
        inst_b = Instructor(
            email="inst_b@university.edu",
            name="Instructor B",
            password_hash=hash_password("StrongPassB1!"),
        )
        session.add_all([inst_a, inst_b])
        await session.flush()

        course_a = Course(
            instructor_id=inst_a.id,
            code="MAE301",
            term="Fall 2026",
            title="Statics A",
        )
        session.add(course_a)
        await session.flush()

        assignment_a = Assignment(
            course_id=course_a.id,
            slug="sec-test-hw1",
            title="Security Test HW1",
            is_published=True,
            is_active=True,
        )
        session.add(assignment_a)
        await session.flush()

        session.add(
            AssignmentProblem(
                assignment_id=assignment_a.id,
                problem_type="truss",
                order_index=0,
                params={"num_nodes": 3, "max_force": 5, "load_count": 2},
            )
        )

        student_a = Student(
            pid="A00000001",
            first_name="Alice",
            last_name="Student",
            password_hash=hash_password("StudentPassA1!"),
        )
        student_b = Student(
            pid="A00000002",
            first_name="Bob",
            last_name="Student",
            password_hash=hash_password("StudentPassB1!"),
        )
        session.add_all([student_a, student_b])
        await session.flush()

        invite_a = RosterEntry(
            course_id=course_a.id,
            student_id=student_a.id,
            pid="A00000001",
            first_name="Alice",
            last_name="Student",
            status="active",
        )
        invite_b = RosterEntry(
            course_id=course_a.id,
            student_id=student_b.id,
            pid="A00000002",
            first_name="Bob",
            last_name="Student",
            status="invited",
        )
        session.add_all([invite_a, invite_b])
        await session.commit()

        ids = {
            "inst_a": inst_a.id,
            "inst_b": inst_b.id,
            "course_a": course_a.id,
            "assignment_a": assignment_a.id,
            "student_a": student_a.id,
            "student_b": student_b.id,
            "invite_a": invite_b.id,
        }

        async def _override() -> AsyncIterator[AsyncSession]:
            yield session

        app.dependency_overrides[get_db] = _override
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            yield client, ids
        app.dependency_overrides.clear()

    await engine.dispose()


# ---------------------------------------------------------------------------
# 1. Sessions & Cookies
# ---------------------------------------------------------------------------


def test_production_settings_enforce_secure_cookies() -> None:
    prod = Settings(environment="production", secret_key="a-real-prod-secret")
    dev = Settings(environment="development")
    assert prod.session_cookie_secure is True
    assert dev.session_cookie_secure is False


@pytest.mark.asyncio
async def test_student_login_cookie_attributes(
    sec_client: tuple[AsyncClient, dict[str, uuid.UUID]],
) -> None:
    client, _ = sec_client
    res = await client.post(
        "/api/v1/auth/student/login",
        json={"pid": "A00000001", "password": "StudentPassA1!"},
    )
    assert res.status_code == 200
    cookie = res.headers.get("set-cookie", "").lower()
    assert f"{STUDENT_COOKIE}=" in cookie
    assert "httponly" in cookie
    assert "samesite=lax" in cookie
    assert "path=/" in cookie


@pytest.mark.asyncio
async def test_tampered_jwt_is_rejected(
    sec_client: tuple[AsyncClient, dict[str, uuid.UUID]],
) -> None:
    client, ids = sec_client
    token = create_student_token(ids["student_a"])
    tampered = token[:-4] + "XXXX"
    client.cookies.set(STUDENT_COOKIE, tampered)
    res = await client.get("/api/v1/student/courses")
    assert res.status_code == 401


# ---------------------------------------------------------------------------
# 2. Authorization, RBAC, IDOR & Solution Leakage
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_unauthenticated_requests_rejected(
    sec_client: tuple[AsyncClient, dict[str, uuid.UUID]],
) -> None:
    client, ids = sec_client
    assert (await client.get("/api/v1/student/courses")).status_code == 401
    assert (await client.get("/api/v1/assignments/sec-test-hw1")).status_code == 401
    assert (await client.get(f"/api/v1/admin/courses/{ids['course_a']}")).status_code == 401
    assert (await client.get("/api/v1/problems/types")).status_code == 401


@pytest.mark.asyncio
async def test_cross_instructor_course_isolation(
    sec_client: tuple[AsyncClient, dict[str, uuid.UUID]],
) -> None:
    client, ids = sec_client
    client.cookies.set(INSTRUCTOR_COOKIE, create_instructor_token(ids["inst_b"]))

    assert (await client.get(f"/api/v1/admin/courses/{ids['course_a']}")).status_code == 404
    assert (await client.get(f"/api/v1/admin/courses/{ids['course_a']}/roster")).status_code == 404
    assert (
        await client.get(f"/api/v1/admin/assignments/{ids['assignment_a']}/grades")
    ).status_code == 404


@pytest.mark.asyncio
async def test_student_cannot_accept_another_students_invitation(
    sec_client: tuple[AsyncClient, dict[str, uuid.UUID]],
) -> None:
    client, ids = sec_client
    client.cookies.set(STUDENT_COOKIE, create_student_token(ids["student_a"]))

    res = await client.post(f"/api/v1/student/invitations/{ids['invite_a']}/accept")
    assert res.status_code == 404


@pytest.mark.asyncio
async def test_unenrolled_student_cannot_access_assignment_by_slug(
    sec_client: tuple[AsyncClient, dict[str, uuid.UUID]],
) -> None:
    client, ids = sec_client
    client.cookies.set(STUDENT_COOKIE, create_student_token(ids["student_b"]))

    res = await client.get("/api/v1/assignments/sec-test-hw1")
    assert res.status_code == 404


def test_production_rejects_default_secret_key() -> None:
    with pytest.raises(ValueError, match="SECRET_KEY"):
        Settings(environment="production", secret_key="dev-secret-change-in-production")


@pytest.mark.asyncio
async def test_instructor_register_requires_invite_code_when_configured(
    sec_client: tuple[AsyncClient, dict[str, uuid.UUID]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.core.config import settings

    client, _ = sec_client
    monkeypatch.setattr(settings, "instructor_invite_code", "faculty-secret-2026")

    bad_res = await client.post(
        "/api/v1/auth/instructor/register",
        json={
            "email": "attacker@example.com",
            "name": "Attacker",
            "password": "StrongPassword1!",
        },
    )
    assert bad_res.status_code == 403

    ok_res = await client.post(
        "/api/v1/auth/instructor/register",
        json={
            "email": "newprof@university.edu",
            "name": "New Prof",
            "password": "StrongPassword1!",
            "inviteCode": "faculty-secret-2026",
        },
    )
    assert ok_res.status_code == 201


@pytest.mark.asyncio
async def test_open_assignment_does_not_leak_solutions(
    sec_client: tuple[AsyncClient, dict[str, uuid.UUID]],
) -> None:
    client, ids = sec_client
    client.cookies.set(STUDENT_COOKIE, create_student_token(ids["student_a"]))

    res = await client.get("/api/v1/assignments/sec-test-hw1/problems/1")
    assert res.status_code == 200
    body = res.json()
    assert body["correctAnswers"] is None
    assert "member_solutions" not in res.text
    assert "signed_force" not in res.text


# ---------------------------------------------------------------------------
# 3. CORS Origin Restrictions
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_cors_allows_trusted_dev_origin_and_rejects_untrusted(
    sec_client: tuple[AsyncClient, dict[str, uuid.UUID]],
) -> None:
    from app.core.config import settings

    assert "http://localhost:5173" in Settings(environment="development").effective_cors_origins
    assert (
        Settings(environment="production", secret_key="a-real-prod-secret").effective_cors_origins
        == []
    )

    client, _ = sec_client

    if "http://localhost:5173" in settings.effective_cors_origins:
        ok_preflight = await client.options(
            "/api/v1/auth/student/login",
            headers={
                "Origin": "http://localhost:5173",
                "Access-Control-Request-Method": "POST",
            },
        )
        assert ok_preflight.headers.get("access-control-allow-origin") == "http://localhost:5173"
        assert ok_preflight.headers.get("access-control-allow-credentials") == "true"

    bad_preflight = await client.options(
        "/api/v1/auth/student/login",
        headers={
            "Origin": "https://evil.example",
            "Access-Control-Request-Method": "POST",
        },
    )
    assert "access-control-allow-origin" not in bad_preflight.headers


# ---------------------------------------------------------------------------
# 4. SQL Injection Resilience & Input Validation
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_sqli_like_inputs_do_not_bypass_auth_or_error(
    sec_client: tuple[AsyncClient, dict[str, uuid.UUID]],
) -> None:
    client, ids = sec_client

    for payload in ("' OR '1'='1", "A00000001' --", "'; DROP TABLE students; --"):
        res = await client.post(
            "/api/v1/auth/student/login",
            json={"pid": payload, "password": "wrong"},
        )
        assert res.status_code == 401

        email_res = await client.post(
            "/api/v1/auth/instructor/login",
            json={"email": f"{payload}@university.edu", "password": "wrong"},
        )
        assert email_res.status_code in (401, 422)

    client.cookies.set(STUDENT_COOKIE, create_student_token(ids["student_a"]))
    slug_res = await client.get("/api/v1/assignments/' OR 1=1 --")
    assert slug_res.status_code == 404

    client.cookies.set(INSTRUCTOR_COOKIE, create_instructor_token(ids["inst_a"]))
    uuid_res = await client.get("/api/v1/admin/courses/not-a-uuid")
    assert uuid_res.status_code == 422


@pytest.mark.asyncio
async def test_reset_student_attempt_requires_ta_and_clears_submissions(
    sec_client: tuple[AsyncClient, dict[str, uuid.UUID]],
) -> None:
    client, ids = sec_client

    # Student opens and submits the assignment first.
    client.cookies.set(STUDENT_COOKIE, create_student_token(ids["student_a"]))
    assert (await client.get("/api/v1/assignments/sec-test-hw1")).status_code == 200
    assert (await client.post("/api/v1/assignments/sec-test-hw1/submit")).status_code == 200

    # Non-member instructor cannot reset it (404).
    client.cookies.set(INSTRUCTOR_COOKIE, create_instructor_token(ids["inst_b"]))
    assert (
        await client.delete(
            f"/api/v1/admin/assignments/{ids['assignment_a']}/students/{ids['student_a']}/attempt"
        )
    ).status_code == 404

    # Course owner can reset it (204), and a second reset returns 404.
    client.cookies.set(INSTRUCTOR_COOKIE, create_instructor_token(ids["inst_a"]))
    res = await client.delete(
        f"/api/v1/admin/assignments/{ids['assignment_a']}/students/{ids['student_a']}/attempt"
    )
    assert res.status_code == 204
    res_again = await client.delete(
        f"/api/v1/admin/assignments/{ids['assignment_a']}/students/{ids['student_a']}/attempt"
    )
    assert res_again.status_code == 404

    # Student can now open and work on the assignment again.
    client.cookies.set(STUDENT_COOKIE, create_student_token(ids["student_a"]))
    reopen = await client.get("/api/v1/assignments/sec-test-hw1")
    assert reopen.status_code == 200
    assert reopen.json()["locked"] is False
