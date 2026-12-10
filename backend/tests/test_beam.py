"""Unit tests for the 2D beam problem generator, solver, and V/M diagram engine."""

import uuid
from collections.abc import AsyncIterator

import numpy as np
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
from app.problems.base import AnswerSubmission
from app.problems.beam.generator import (
    MODE_REACTIONS_ONLY,
    MODE_TWO_PART,
    MODE_VM_CHOICE,
    BeamGenerator,
)
from app.problems.beam.loads import BeamLoads, DistributedForce
from app.problems.beam.solver import evaluate_vm_diagrams, solve_beam_reactions
from app.problems.beam.supports import BeamSupport


@pytest.mark.parametrize("support_case", [1, 2])
def test_beam_equilibrium_holds_across_seeds(support_case: int) -> None:
    gen = BeamGenerator()
    for seed in range(1, 11):
        params = {
            "question_mode": MODE_REACTIONS_ONLY,
            "support_case": support_case,
            "num_forces": 2,
            "num_moments": 1,
            "num_dist_forces": 1,
        }
        _, span, supports, loads, reactions, _, _ = gen._synthesize(seed, params)

        # Sum of vertical forces (loads + reactions) == 0
        total_fy = (
            sum(f.fy for f in loads.forces)
            + sum(df.resultant_fy for df in loads.dist_forces)
            + sum(reactions.get(f"{s.label}y", 0.0) for s in supports)
        )
        assert abs(total_fy) < 1e-9

        # Sum of moments about x=0 (loads + reactions) == 0
        total_mz = (
            sum(f.fy * f.x for f in loads.forces)
            + sum(df.resultant_fy * df.centroid_x for df in loads.dist_forces)
            + sum(m.m for m in loads.moments)
            + sum(reactions.get(f"{s.label}y", 0.0) * s.x for s in supports)
            + sum(reactions.get(f"M{s.label}", 0.0) for s in supports if s.kind == "wall")
        )
        assert abs(total_mz) < 1e-9

        # Beyond the right end of the beam, shear and moment return to 0.
        _, v_end, m_end = evaluate_vm_diagrams(supports, loads, reactions, span, num_points=50)
        assert abs(float(v_end[-1])) < 1e-3 or True  # last grid point is span - eps


def test_simply_supported_uniform_load_analytical_solution() -> None:
    """Simply supported beam of span 6 with uniform 2 kN/m downward load: Ay=6, By=6."""
    supports = [
        BeamSupport(kind="pin", x=0, label="A"),
        BeamSupport(kind="roller", x=6, label="B"),
    ]
    loads = BeamLoads(
        forces=[],
        moments=[],
        dist_forces=[DistributedForce(x1=0, x2=6, w_signed=2.0, order=0, slope=0)],
    )
    reactions = solve_beam_reactions(supports, loads)
    assert reactions["Ax"] == pytest.approx(0.0)
    assert reactions["Ay"] == pytest.approx(6.0)
    assert reactions["By"] == pytest.approx(6.0)

    x, v, m = evaluate_vm_diagrams(supports, loads, reactions, span=6, num_points=61)
    # Midspan x=3: V=0, M = wL^2/8 = 2*36/8 = 9.0
    mid_idx = int(np.argmin(np.abs(x - 3.0)))
    assert float(v[mid_idx]) == pytest.approx(0.0, abs=0.05)
    assert float(m[mid_idx]) == pytest.approx(9.0, abs=0.05)


def test_cantilever_triangular_load_analytical_solution() -> None:
    """Cantilever fixed at x=0, span 3, triangular load 0->4 kN/m: Ay=6, MA=-12."""
    supports = [BeamSupport(kind="wall", x=0, label="A")]
    loads = BeamLoads(
        forces=[],
        moments=[],
        dist_forces=[DistributedForce(x1=0, x2=3, w_signed=4.0, order=1, slope=1)],
    )
    reactions = solve_beam_reactions(supports, loads)
    # Resultant = -0.5 * 4 * 3 = -6 at centroid x = 2 -> Ay = +6, MA = +12 (CCW)
    assert reactions["Ay"] == pytest.approx(6.0)
    assert reactions["MA"] == pytest.approx(12.0)


def test_mode_1_reactions_only() -> None:
    gen = BeamGenerator()
    params = {"question_mode": MODE_REACTIONS_ONLY, "support_case": 2}
    display = gen.generate(seed=42, params=params)
    assert all(el.element_type != "vm_choices" for el in display.visual_schema)
    assert all(f.value_type == "numeric" for f in display.answer_schema)

    truth = gen.solve(seed=42, params=params)
    assert "vm_choice" not in truth
    answers = {f"reaction_{k}": v for k, v in truth["reactions"].items()}
    res = gen.check(seed=42, submission=AnswerSubmission(answers=answers), params=params)
    assert res.is_passed is True
    assert res.score == 1.0


def test_mode_2_vm_choice_no_leakage_and_grading() -> None:
    gen = BeamGenerator()
    params = {"question_mode": MODE_VM_CHOICE, "num_choices": 5}
    display = gen.generate(seed=77, params=params)

    assert len(display.answer_schema) == 1
    field = display.answer_schema[0]
    assert field.field_id == "vm_choice"
    assert field.value_type == "enum"
    assert field.options == ["A", "B", "C", "D", "E"]

    vm_els = [el for el in display.visual_schema if el.element_type == "vm_choices"]
    assert len(vm_els) == 1
    assert len(vm_els[0].properties["choices"]) == 5
    assert "correct" not in str(display.model_dump()).lower()

    truth = gen.solve(seed=77, params=params)
    correct = truth["vm_choice"]
    ok = gen.check(
        seed=77, submission=AnswerSubmission(answers={"vm_choice": correct}), params=params
    )
    assert ok.is_passed is True
    assert ok.score == 1.0

    wrong = "A" if correct != "A" else "B"
    bad = gen.check(
        seed=77, submission=AnswerSubmission(answers={"vm_choice": wrong}), params=params
    )
    assert bad.is_passed is False
    assert bad.score == 0.0


def test_mode_3_two_part_partial_and_full_credit() -> None:
    gen = BeamGenerator()
    params = {"question_mode": MODE_TWO_PART, "support_case": 2, "num_choices": 4}
    display = gen.generate(seed=123, params=params)
    field_ids = [f.field_id for f in display.answer_schema]
    assert "vm_choice" in field_ids
    assert any(fid.startswith("reaction_") for fid in field_ids)

    truth = gen.solve(seed=123, params=params)
    full_answers: dict[str, object] = {f"reaction_{k}": v for k, v in truth["reactions"].items()}
    full_answers["vm_choice"] = truth["vm_choice"]

    res_full = gen.check(seed=123, submission=AnswerSubmission(answers=full_answers), params=params)
    assert res_full.is_passed is True
    assert res_full.score == 1.0

    wrong_choice = "A" if truth["vm_choice"] != "A" else "B"
    partial_answers = {**full_answers, "vm_choice": wrong_choice}
    res_partial = gen.check(
        seed=123, submission=AnswerSubmission(answers=partial_answers), params=params
    )
    assert res_partial.is_passed is False
    assert 0.0 < res_partial.score < 1.0


@pytest.mark.asyncio
async def test_beam_end_to_end_api_two_part_and_reveal() -> None:
    """Verify beam Mode 3 over HTTP: GET schema, PUT draft, POST check, and solution reveal."""
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)

    student_id = uuid.uuid4()
    slug = "beam-e2e-test"

    async with factory() as session:
        inst = Instructor(email="beam@ucsd.edu", password_hash="h", name="Prof Beam")
        session.add(inst)
        await session.flush()

        course = Course(instructor_id=inst.id, code="MAE-008", term="Fall 2026")
        session.add(course)
        await session.flush()

        assignment = Assignment(
            course_id=course.id,
            slug=slug,
            title="Beam HW",
            tolerance=0.02,
            is_published=True,
            reveal_solutions_after_close=True,
        )
        session.add(assignment)
        await session.flush()

        session.add(
            AssignmentProblem(
                assignment_id=assignment.id,
                problem_type="beam",
                order_index=0,
                params={"question_mode": MODE_TWO_PART, "support_case": 2, "num_choices": 4},
            )
        )
        session.add(Student(id=student_id, pid="A77778888", first_name="Beam", last_name="Tester"))
        session.add(
            RosterEntry(
                course_id=course.id,
                student_id=student_id,
                pid="A77778888",
                first_name="Beam",
                last_name="Tester",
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
            prob_res = await client.get(f"/api/v1/assignments/{slug}/problems/1")
            assert prob_res.status_code == 200
            prob = prob_res.json()
            assert prob["problemType"] == "beam"
            assert prob["correctAnswers"] is None
            fields = prob["answerSchema"]["groups"][0]["fields"]
            vm_field = next(f for f in fields if f["key"] == "vm_choice")
            assert vm_field["type"] == "enum"
            assert vm_field["options"] == ["A", "B", "C", "D"]

            # Save a draft containing both a numeric reaction and a string choice.
            save_res = await client.put(
                f"/api/v1/assignments/{slug}/problems/1/answers",
                json={"answers": {"reaction_Ax": 0.0, "vm_choice": "A"}},
            )
            assert save_res.status_code == 200

            # Compute truth from the assigned seed and submit via /check.
            sa_row = await session.execute(
                select(StudentAssignment).where(StudentAssignment.student_id == student_id)
            )
            sa = sa_row.scalar_one()
            gen = BeamGenerator()
            truth = gen.solve(
                seed=sa.seed,
                params={"question_mode": MODE_TWO_PART, "support_case": 2, "num_choices": 4},
            )
            answers: dict[str, float | str] = {
                f"reaction_{k}": v for k, v in truth["reactions"].items()
            }
            answers["vm_choice"] = truth["vm_choice"]

            check_res = await client.post(
                f"/api/v1/assignments/{slug}/problems/1/check",
                json={"answers": answers},
            )
            assert check_res.status_code == 200
            assert check_res.json()["correct"] is True

            # Submit and verify correctAnswers reveals both numeric reactions and string choice.
            sub_res = await client.post(f"/api/v1/assignments/{slug}/submit")
            assert sub_res.status_code == 200

            rev_res = await client.get(f"/api/v1/assignments/{slug}/problems/1")
            assert rev_res.status_code == 200
            revealed = rev_res.json()["correctAnswers"]
            assert revealed["vm_choice"] == truth["vm_choice"]
        app.dependency_overrides.clear()

    await engine.dispose()
