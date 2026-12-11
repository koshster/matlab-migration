"""Tests for student submission replay, per-student accommodations, and score overrides."""

import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.security import get_current_instructor_id, get_current_student_id
from app.db.models import (
    Assignment,
    AssignmentProblem,
    Course,
    CourseInstructor,
    Instructor,
    RosterEntry,
    Student,
    StudentAssignment,
    Submission,
)
from app.db.session import Base, get_db
from app.main import app


class AccomCtx:
    """Test fixture handles."""

    def __init__(self) -> None:
        self.owner_id = uuid.uuid4()
        self.ta_id = uuid.uuid4()
        self.reader_id = uuid.uuid4()
        self.outsider_id = uuid.uuid4()
        self.course_id: uuid.UUID
        self.assignment_id: uuid.UUID
        self.assignment_slug = "accom-hw"
        self.student_id = uuid.uuid4()
        self.unstarted_student_id = uuid.uuid4()
        self.problem_id: uuid.UUID
        self.current_instructor_id = self.owner_id


@pytest.fixture
async def accom_ctx() -> AsyncIterator[tuple[AsyncClient, AccomCtx, AsyncSession]]:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    holder = AccomCtx()

    async with factory() as session:
        owner = Instructor(
            id=holder.owner_id, email="owner@ucsd.edu", password_hash="h", name="Owner"
        )
        ta = Instructor(id=holder.ta_id, email="ta@ucsd.edu", password_hash="h", name="TA")
        reader = Instructor(
            id=holder.reader_id, email="reader@ucsd.edu", password_hash="h", name="Reader"
        )
        outsider = Instructor(
            id=holder.outsider_id, email="outsider@ucsd.edu", password_hash="h", name="Outsider"
        )
        session.add_all([owner, ta, reader, outsider])
        await session.flush()

        course = Course(instructor_id=holder.owner_id, code="MAE-130", term="Fall 2026")
        session.add(course)
        await session.flush()
        holder.course_id = course.id

        session.add_all(
            [
                CourseInstructor(course_id=course.id, instructor_id=holder.owner_id, role="owner"),
                CourseInstructor(course_id=course.id, instructor_id=holder.ta_id, role="ta"),
                CourseInstructor(
                    course_id=course.id, instructor_id=holder.reader_id, role="reader"
                ),
            ]
        )

        past_due = datetime.now(UTC) - timedelta(hours=2)
        assignment = Assignment(
            course_id=course.id,
            slug=holder.assignment_slug,
            title="Accommodations HW",
            tolerance=0.01,
            max_attempts=1,
            due_at=past_due,
            is_published=True,
        )
        session.add(assignment)
        await session.flush()
        holder.assignment_id = assignment.id

        ap = AssignmentProblem(
            assignment_id=assignment.id,
            problem_type="rigid_body",
            order_index=0,
            points=10.0,
            params={},
        )
        session.add(ap)
        await session.flush()
        holder.problem_id = ap.id

        s1 = Student(
            id=holder.student_id,
            pid="A11111111",
            first_name="Alice",
            last_name="Accom",
            password_hash="h",
        )
        s2 = Student(
            id=holder.unstarted_student_id,
            pid="A22222222",
            first_name="Bob",
            last_name="Unstarted",
            password_hash="h",
        )
        session.add_all([s1, s2])
        await session.flush()

        session.add_all(
            [
                RosterEntry(
                    course_id=course.id,
                    student_id=s1.id,
                    pid=s1.pid,
                    email="alice@ucsd.edu",
                    first_name="Alice",
                    last_name="Accom",
                    status="active",
                ),
                RosterEntry(
                    course_id=course.id,
                    student_id=s2.id,
                    pid=s2.pid,
                    email="bob@ucsd.edu",
                    first_name="Bob",
                    last_name="Unstarted",
                    status="active",
                ),
            ]
        )

        sa = StudentAssignment(
            student_id=s1.id,
            assignment_id=assignment.id,
            seed=42,
            finalized_at=past_due,
            final_score=0.0,
        )
        session.add(sa)
        await session.flush()

        sub = Submission(
            student_assignment_id=sa.id,
            assignment_problem_id=ap.id,
            attempt_number=1,
            answers={"reaction_Ay": 0.0},
            raw_score=0.0,
            net_score=0.0,
            is_passed=False,
            field_verdicts={"reaction_Ay": False},
        )
        session.add(sub)
        await session.commit()

        async def _override_db() -> AsyncIterator[AsyncSession]:
            yield session

        async def _override_instructor() -> uuid.UUID:
            return holder.current_instructor_id

        async def _override_student() -> uuid.UUID:
            return holder.student_id

        app.dependency_overrides[get_db] = _override_db
        app.dependency_overrides[get_current_instructor_id] = _override_instructor
        app.dependency_overrides[get_current_student_id] = _override_student
        try:
            async with AsyncClient(
                transport=ASGITransport(app=app), base_url="http://testserver"
            ) as client:
                yield client, holder, session
        finally:
            app.dependency_overrides.clear()
    await engine.dispose()


@pytest.mark.asyncio
async def test_replay_returns_problem_solution_and_attempts_for_reader(
    accom_ctx: tuple[AsyncClient, AccomCtx, AsyncSession],
) -> None:
    client, ctx, _ = accom_ctx
    ctx.current_instructor_id = ctx.reader_id

    resp = await client.get(
        f"/api/v1/admin/assignments/{ctx.assignment_id}/students/{ctx.student_id}"
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["started"] is True
    assert data["seed"] == 42
    assert data["student"]["pid"] == "A11111111"
    assert len(data["problems"]) == 1
    prob = data["problems"][0]
    assert prob["geometry"] is not None
    assert prob["correctAnswers"] is not None
    assert prob["attemptCount"] == 1
    assert prob["attempts"][0]["attemptNumber"] == 1
    assert prob["attempts"][0]["isPassed"] is False


@pytest.mark.asyncio
async def test_replay_unstarted_student_and_outsider_404(
    accom_ctx: tuple[AsyncClient, AccomCtx, AsyncSession],
) -> None:
    client, ctx, _ = accom_ctx
    ctx.current_instructor_id = ctx.owner_id
    resp = await client.get(
        f"/api/v1/admin/assignments/{ctx.assignment_id}/students/{ctx.unstarted_student_id}"
    )
    assert resp.status_code == 200
    assert resp.json()["started"] is False
    assert resp.json()["problems"] == []

    ctx.current_instructor_id = ctx.outsider_id
    denied = await client.get(
        f"/api/v1/admin/assignments/{ctx.assignment_id}/students/{ctx.student_id}"
    )
    assert denied.status_code == 404


@pytest.mark.asyncio
async def test_ta_can_grant_accommodations_and_score_override_while_reader_forbidden(
    accom_ctx: tuple[AsyncClient, AccomCtx, AsyncSession],
) -> None:
    client, ctx, _ = accom_ctx

    # Reader cannot edit accommodations or overrides.
    ctx.current_instructor_id = ctx.reader_id
    forbidden = await client.patch(
        f"/api/v1/admin/assignments/{ctx.assignment_id}/students/{ctx.student_id}",
        json={"extraAttempts": 2},
    )
    assert forbidden.status_code == 403

    # TA can grant deadline extension, extra attempts, and score override.
    ctx.current_instructor_id = ctx.ta_id
    future_due = (datetime.now(UTC) + timedelta(days=3)).isoformat()
    ok = await client.patch(
        f"/api/v1/admin/assignments/{ctx.assignment_id}/students/{ctx.student_id}",
        json={
            "dueAtOverride": future_due,
            "extraAttempts": 2,
            "scoreOverride": 8.5,
            "overrideReason": "OSD accommodation + partial credit",
        },
    )
    assert ok.status_code == 200
    payload = ok.json()
    assert payload["extraAttempts"] == 2
    assert payload["effectiveMaxAttempts"] == 3
    assert payload["scoreOverride"] == 8.5
    assert payload["overrideReason"] == "OSD accommodation + partial credit"

    # Gradebook reflects scoreOverride and accommodation fields.
    gb = await client.get(f"/api/v1/admin/assignments/{ctx.assignment_id}/gradebook")
    assert gb.status_code == 200
    alice_row = next(r for r in gb.json()["rows"] if r["studentId"] == str(ctx.student_id))
    assert alice_row["earned"] == 8.5
    assert alice_row["extraAttempts"] == 2
    assert alice_row["scoreOverride"] == 8.5
    assert alice_row["dueAtOverride"] is not None

    # Student route now sees extended deadline (unlocked) and maxAttempts=3.
    prob = await client.get(f"/api/v1/assignments/{ctx.assignment_slug}/problems/1")
    assert prob.status_code == 200
    prob_data = prob.json()
    assert prob_data["maxAttempts"] == 3
    assert prob_data["locked"] is False

    # Clearing scoreOverride reverts gradebook back to computed score.
    cleared = await client.patch(
        f"/api/v1/admin/assignments/{ctx.assignment_id}/students/{ctx.student_id}",
        json={"scoreOverride": None},
    )
    assert cleared.status_code == 200
    assert cleared.json()["scoreOverride"] is None


@pytest.mark.asyncio
async def test_non_finite_or_out_of_range_score_override_rejected(
    accom_ctx: tuple[AsyncClient, AccomCtx, AsyncSession],
) -> None:
    client, ctx, _ = accom_ctx
    ctx.current_instructor_id = ctx.ta_id

    for bad_value in ("Infinity", "NaN", -1.0, 10001.0):
        resp = await client.patch(
            f"/api/v1/admin/assignments/{ctx.assignment_id}/students/{ctx.student_id}",
            json={"scoreOverride": bad_value},
        )
        assert resp.status_code == 422

    # Gradebook remains serializable after rejected requests.
    gb = await client.get(f"/api/v1/admin/assignments/{ctx.assignment_id}/gradebook")
    assert gb.status_code == 200


@pytest.mark.asyncio
async def test_per_problem_score_override_updates_gradebook_and_analytics(
    accom_ctx: tuple[AsyncClient, AccomCtx, AsyncSession],
) -> None:
    client, ctx, _ = accom_ctx
    ctx.current_instructor_id = ctx.ta_id
    pid_str = str(ctx.problem_id)

    # Unknown problemId or out-of-range score fails with 422.
    bad_pid = await client.patch(
        f"/api/v1/admin/assignments/{ctx.assignment_id}/students/{ctx.student_id}",
        json={"problemOverrides": {str(uuid.uuid4()): 5.0}},
    )
    assert bad_pid.status_code == 422

    bad_score = await client.patch(
        f"/api/v1/admin/assignments/{ctx.assignment_id}/students/{ctx.student_id}",
        json={"problemOverrides": {pid_str: -2.0}},
    )
    assert bad_score.status_code == 422

    # Grant 6.5 pts on Problem 1.
    ok = await client.patch(
        f"/api/v1/admin/assignments/{ctx.assignment_id}/students/{ctx.student_id}",
        json={"problemOverrides": {pid_str: 6.5}},
    )
    assert ok.status_code == 200
    assert ok.json()["problemOverrides"] == {pid_str: 6.5}

    gb = await client.get(f"/api/v1/admin/assignments/{ctx.assignment_id}/gradebook")
    assert gb.status_code == 200
    alice = next(r for r in gb.json()["rows"] if r["studentId"] == str(ctx.student_id))
    assert alice["earned"] == 6.5
    assert alice["problemOverrides"] == {pid_str: 6.5}

    analytics = await client.get(f"/api/v1/admin/assignments/{ctx.assignment_id}/analytics")
    assert analytics.status_code == 200
    assert analytics.json()["meanScore"] == 6.5

    # Clear the per-problem override.
    cleared = await client.patch(
        f"/api/v1/admin/assignments/{ctx.assignment_id}/students/{ctx.student_id}",
        json={"problemOverrides": {pid_str: None}},
    )
    assert cleared.status_code == 200
    assert cleared.json()["problemOverrides"] == {}
