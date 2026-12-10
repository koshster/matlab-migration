"""Tests for truss pin outward rotation and Zero-Force Members mode."""

import uuid
from collections.abc import AsyncIterator

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.security import get_current_student_id
from app.db.models import (
    Assignment,
    AssignmentProblem,
    Course,
    Instructor,
    RosterEntry,
    Student,
    StudentAssignment,
)
from app.db.session import Base, get_db
from app.main import app
from app.problems.truss.generator import TrussGenerator


def test_truss_pin_has_outward_rotation() -> None:
    gen = TrussGenerator()
    for seed in range(1, 10):
        display = gen.generate(seed=seed, params={"num_nodes": 4})
        pins = [el for el in display.visual_schema if el.element_type == "pin"]
        assert len(pins) == 1
        assert "rotation" in pins[0].properties
        assert pins[0].properties["rotation"] in (0, 90, 180, 270)


@pytest.mark.asyncio
async def test_truss_zero_force_mode_end_to_end() -> None:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)

    student_id = uuid.uuid4()
    slug = "truss-zf-e2e"

    async with factory() as session:
        inst = Instructor(email="zf@ucsd.edu", password_hash="h", name="Prof ZF")
        session.add(inst)
        await session.flush()

        course = Course(instructor_id=inst.id, code="MAE-008", term="Fall 2026")
        session.add(course)
        await session.flush()

        assignment = Assignment(
            course_id=course.id,
            slug=slug,
            title="Zero-Force Truss HW",
            tolerance=0.01,
            is_published=True,
            reveal_solutions_after_close=True,
        )
        session.add(assignment)
        await session.flush()

        session.add(
            AssignmentProblem(
                assignment_id=assignment.id,
                problem_type="truss",
                order_index=0,
                params={"num_nodes": 4, "question_mode": 2, "load_count": 1},
            )
        )
        session.add(Student(id=student_id, pid="A44445555", first_name="Zero", last_name="Force"))
        session.add(
            RosterEntry(
                course_id=course.id,
                student_id=student_id,
                pid="A44445555",
                first_name="Zero",
                last_name="Force",
                status="active",
            )
        )
        await session.commit()

        async def _db() -> AsyncIterator[AsyncSession]:
            yield session

        app.dependency_overrides[get_db] = _db
        app.dependency_overrides[get_current_student_id] = lambda: student_id
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            res = await client.get(f"/api/v1/assignments/{slug}/problems/1")
            assert res.status_code == 200
            prob = res.json()
            fields = prob["answerSchema"]["groups"][0]["fields"]
            assert len(fields) == 5  # 2*4 - 3 = 5 members
            assert all(f["type"] == "enum" for f in fields)
            assert all(f["options"] == ["Zero", "Non-Zero"] for f in fields)

            sa_row = await session.execute(
                select(StudentAssignment).where(StudentAssignment.student_id == student_id)
            )
            sa = sa_row.scalar_one()
            gen = TrussGenerator()
            truth = gen.solve(
                seed=sa.seed,
                params={"num_nodes": 4, "question_mode": 2, "load_count": 1, "problem_id": 1},
            )
            msols = truth["member_solutions"]
            answers: dict[str, str] = {}
            for i, key in enumerate(msols.keys(), start=1):
                val = float(msols[key]["signed_force"])
                answers[f"S{i}"] = "Zero" if abs(val) < 1e-4 else "Non-Zero"

            chk = await client.post(
                f"/api/v1/assignments/{slug}/problems/1/check",
                json={"answers": answers},
            )
            assert chk.status_code == 200
            assert chk.json()["correct"] is True

            await client.post(f"/api/v1/assignments/{slug}/submit")
            rev = await client.get(f"/api/v1/assignments/{slug}/problems/1")
            assert rev.status_code == 200
            assert rev.json()["correctAnswers"] == answers
        app.dependency_overrides.clear()

    await engine.dispose()
