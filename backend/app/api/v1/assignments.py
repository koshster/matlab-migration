import random
import uuid
from datetime import UTC, datetime
from typing import Any, cast

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy import select, update
from sqlalchemy.engine import CursorResult
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

import app.problems  # noqa: F401 — triggers registry registration
from app.core.security import get_current_student_id
from app.db.models import (
    Assignment,
    AssignmentProblem,
    CourseEnrollment,
    RosterEntry,
    Student,
    StudentAssignment,
    Submission,
)
from app.db.session import get_db
from app.problems.base import AnswerSubmission
from app.problems.registry import problem_registry
from app.services.access import (
    AccessState,
    assert_writable,
    compute_access,
    isoformat_utc,
    lock_reason_for_problem,
    problem_access,
    problem_status,
)
from app.services.problem_display import (
    build_display_payload,
    build_truss_geometry,
    member_field_key,
)
from app.services.scoring import compute_score, resolve_saved_answers

router = APIRouter(prefix="/assignments", tags=["assignments"])


# ---------------------------------------------------------------------------
# Shared types
# ---------------------------------------------------------------------------


class AnswersRequest(BaseModel):
    answers: dict[str, float | str | None]


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------


def _effective_seed(student_assignment: StudentAssignment, index: int) -> int:
    return student_assignment.seed + index


# Problem types with a real server-side solver. Anything not in this set is
# displayable but explicitly not gradeable.
GRADEABLE_TYPES: frozenset[str] = frozenset({"truss", "rigid_body", "beam"})


def is_gradeable(problem_type: str) -> bool:
    return problem_type in GRADEABLE_TYPES


GRADEABLE_BY_TYPE: dict[str, bool] = {}


def _gradeable_map(assignment: Assignment) -> dict[str, bool]:
    return {ap.problem_type: is_gradeable(ap.problem_type) for ap in assignment.problems}


def _generator_for(ap: AssignmentProblem) -> Any:
    """Look up a problem generator, turning an unknown type into a 404.

    Nothing validates `assignment_problems.problem_type` on the way in, so a
    stale or hand-edited row would otherwise raise KeyError and surface as a
    500 to the student.
    """
    try:
        return problem_registry.get(ap.problem_type)
    except KeyError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Problem type '{ap.problem_type}' is not available",
        ) from exc


def _require_gradeable(ap: AssignmentProblem) -> None:
    """Reject writes to a problem type that has no solver.

    Previously these graded as permanently wrong (no solution to compare
    against), or -- when the geometry produced no fields at all -- as
    vacuously correct. Both are worse than an explicit refusal.
    """
    if not is_gradeable(ap.problem_type):
        raise HTTPException(
            status_code=status.HTTP_501_NOT_IMPLEMENTED,
            detail=f"Grading is not available for problem type '{ap.problem_type}'",
        )


async def _submissions_for_problem(
    db: AsyncSession, sa: StudentAssignment, ap: AssignmentProblem
) -> list[Submission]:
    result = await db.execute(
        select(Submission).where(
            Submission.student_assignment_id == sa.id,
            Submission.assignment_problem_id == ap.id,
        )
    )
    return list(result.scalars().all())


def _solution_answers(
    generator: Any,
    seed: int,
    params: dict[str, Any],
    members: list[dict[str, Any]],
    decimals_by_key: dict[str, int | None] | None = None,
) -> dict[str, float | str]:
    """Reference answers keyed exactly like the student's own fields."""
    truth = generator.solve(seed=seed, params=params)
    keys = _member_key_order(truth["member_solutions"])
    is_zero_force = int(params.get("question_mode", 1)) == 2
    out: dict[str, float | str] = {}
    for i, m in enumerate(members):
        if i >= len(keys):
            continue
        key = member_field_key(m["id"])
        value = float(truth["member_solutions"][keys[i]]["signed_force"])
        if is_zero_force:
            out[key] = "Zero" if abs(value) < 1e-4 else "Non-Zero"
        else:
            places = (decimals_by_key or {}).get(key)
            out[key] = round(value, places if places is not None else 2) + 0.0
    return out


def _generic_solution_answers(
    generator: Any,
    seed: int,
    params: dict[str, Any],
    field_keys: list[str],
    decimals_by_key: dict[str, int | None] | None = None,
) -> dict[str, float | str]:
    """Reveal answers for a non-truss domain, keyed like the student's fields.

    Same second wall as `_solution_answers`: `solve()` returns a whole
    ground-truth blob (rigid_body ships `supports` alongside `reactions`), so
    this projects it down to exactly the field keys the student was shown and
    drops everything else. A solver that starts returning extra internals
    cannot leak them through here.
    """
    truth = generator.solve(seed=seed, params=params)
    reactions = truth.get("reactions") or {}
    out: dict[str, float | str] = {}
    for key in field_keys:
        if key in truth and isinstance(truth[key], str):
            out[key] = truth[key]
            continue
        # Generators accept the bare key as an alias for the prefixed one when
        # grading, so honour the same aliasing when revealing.
        raw = reactions.get(key, reactions.get(key.removeprefix("reaction_")))
        if raw is None:
            continue
        places = (decimals_by_key or {}).get(key)
        out[key] = round(float(raw), places if places is not None else 2) + 0.0
    return out


_SUBSCRIPT_DIGITS = str.maketrans("0123456789", "₀₁₂₃₄₅₆₇₈₉")


def _generator_params(ap: AssignmentProblem, index: int) -> dict[str, Any]:
    """Build the generator params for a problem slot.

    `problem_id` (the 1-based wire index) only seeds the legacy
    `[3,3,4,4,5,5,6,6]` node-count schedule as a fallback. Stored
    `assignment_problems.params` come last so they win — that column is the
    source of truth for problem configuration (ADR 0015), and until now it was
    written by the seed but never read.
    """
    return {"problem_id": index, **(ap.params or {})}


def _resolve_slot(assignment: Assignment, index: int) -> tuple[int, AssignmentProblem]:
    """Map a 1-based wire index to its 0-based slot and problem row.

    The wire is 1-based (contract: `index minimum: 1`); `order_index`, the
    per-problem seed offset, and draft-answer keys all stay 0-based so existing
    student data keeps generating the same problems.
    """
    problems_sorted = sorted(assignment.problems, key=lambda p: p.order_index)
    slot = index - 1
    if slot < 0 or slot >= len(problems_sorted):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Problem index out of range"
        )
    return slot, problems_sorted[slot]


def _member_key_order(member_solutions: dict[str, Any]) -> list[str]:
    """Return member keys in insertion order (matches generator's member ordering)."""
    return list(member_solutions.keys())


def _check_answers(
    submitted: dict[str, float | str | None],
    member_solutions: dict[str, Any],
    members: list[dict[str, Any]],
    tolerance: float,
    zero_force_mode: bool = False,
) -> dict[str, bool]:
    """Map S1/S2/... to member_solutions keys and compare forces or zero-force state."""
    keys = _member_key_order(member_solutions)
    per_field: dict[str, bool] = {}
    for i, m in enumerate(members):
        sid = member_field_key(m["id"])  # "S1", "S2", ...
        if i >= len(keys):
            per_field[sid] = False
            continue
        true_signed = float(member_solutions[keys[i]]["signed_force"])
        submitted_val = submitted.get(sid)
        if zero_force_mode:
            expected_label = "Zero" if abs(true_signed) < 1e-4 else "Non-Zero"
            per_field[sid] = (
                isinstance(submitted_val, str)
                and submitted_val.strip().lower() == expected_label.lower()
            )
        elif not isinstance(submitted_val, (int, float)):
            per_field[sid] = False
        else:
            delta = abs(float(submitted_val) - true_signed)
            per_field[sid] = delta <= tolerance * max(abs(true_signed), 1.0)
    return per_field


def _problem_summary(
    ap: AssignmentProblem,
    submissions: list[Submission],
    state: AccessState,
) -> dict[str, Any]:
    return {
        "index": ap.order_index + 1,
        "problemType": ap.problem_type,
        "status": problem_status(submissions),
        "attemptCount": len(submissions),
        "locked": problem_access(state, submissions) != "editable",
    }


def _assignment_summary(
    assignment: Assignment,
    student_assignment: StudentAssignment,
    subs_by_problem: dict[uuid.UUID, list[Submission]],
    state: AccessState | None = None,
) -> dict[str, Any]:
    if state is None:
        state = compute_access(assignment, student_assignment)

    problems = [
        _problem_summary(ap, subs_by_problem.get(ap.id, []), state)
        for ap in sorted(assignment.problems, key=lambda p: p.order_index)
    ]
    started = any(p["status"] != "no_attempt" for p in problems)

    # `submitted` and `closed` are both final, but they are not the same fact:
    # only one of them means the student actually pressed Submit.
    if state.close_reason == "submitted":
        assign_status = "submitted"
    elif state.closed:
        assign_status = "closed"
    elif started:
        assign_status = "in_progress"
    else:
        assign_status = "not_started"

    score = None
    if state.closed:
        breakdown = compute_score(assignment.problems, subs_by_problem, _gradeable_map(assignment))
        score = {"earned": breakdown.earned, "total": breakdown.total}

    return {
        "slug": assignment.slug,
        "title": assignment.title,
        "problemCount": len(problems),
        "status": assign_status,
        "feedbackMode": assignment.feedback_mode,
        "maxAttempts": assignment.max_attempts,
        "dueAt": isoformat_utc(assignment.due_at),
        "locked": state.closed,
        "lockReason": state.close_reason,
        "closesAt": isoformat_utc(state.closes_at),
        "revealSolutions": state.reveal_solutions,
        "problems": problems,
        "score": score,
    }


async def _finalize_if_closed(
    db: AsyncSession,
    assignment: Assignment,
    sa: StudentAssignment,
    subs_by_problem: dict[uuid.UUID, list[Submission]],
    state: AccessState,
) -> None:
    """Stamp a deadline-closed session with its final score.

    Lazy, on read: there is no scheduler in this stack, and adding one for a
    single row update is not worth a new dependency. Convergence is guaranteed
    because the student summary, the result page and the instructor gradebook
    all call this.

    `submitted_at` is deliberately left alone -- the student never submitted,
    and telling the instructor otherwise would be a lie. `finalized_at` carries
    the deadline instant rather than "now", so two concurrent requests compute
    an identical value and the guarded UPDATE makes the write single-shot.
    """
    if state.close_reason != "past_due" or sa.finalized_at is not None:
        return

    breakdown = compute_score(assignment.problems, subs_by_problem, _gradeable_map(assignment))
    closed_at = state.closes_at

    result = await db.execute(
        update(StudentAssignment)
        .where(
            StudentAssignment.id == sa.id,
            StudentAssignment.finalized_at.is_(None),
            StudentAssignment.submitted_at.is_(None),
        )
        .values(finalized_at=closed_at, final_score=breakdown.earned)
        .execution_options(synchronize_session=False)
    )
    # CursorResult exposes rowcount; the Result base class does not.
    if cast("CursorResult[Any]", result).rowcount:
        sa.finalized_at = closed_at
        sa.final_score = breakdown.earned
    else:
        await db.refresh(sa)


# ---------------------------------------------------------------------------
# Shared dependency
# ---------------------------------------------------------------------------


async def _get_context(
    slug: str,
    student_id: uuid.UUID = Depends(get_current_student_id),
    db: AsyncSession = Depends(get_db),
) -> tuple[Student, StudentAssignment, Assignment]:
    student_row = await db.execute(select(Student).where(Student.id == student_id))
    student = student_row.scalar_one_or_none()
    if not student:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Student not found")

    assignment_row = await db.execute(
        select(Assignment)
        .where(Assignment.slug == slug)
        .options(selectinload(Assignment.problems), selectinload(Assignment.targets))
    )
    assignment = assignment_row.scalar_one_or_none()
    if not assignment or not assignment.is_published:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Assignment not found")

    roster_row = await db.execute(
        select(RosterEntry).where(
            RosterEntry.course_id == assignment.course_id,
            RosterEntry.student_id == student_id,
            RosterEntry.status == "active",
        )
    )
    roster_entry = roster_row.scalar_one_or_none()
    if roster_entry is None:
        enrollment_row = await db.execute(
            select(CourseEnrollment).where(
                CourseEnrollment.course_id == assignment.course_id,
                CourseEnrollment.student_id == student_id,
                CourseEnrollment.status == "active",
            )
        )
        if enrollment_row.scalar_one_or_none() is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="Assignment not found"
            )

    if assignment.audience == "selected":
        target_ids = {t.roster_entry_id for t in assignment.targets}
        if roster_entry is None or roster_entry.id not in target_ids:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="Assignment not found"
            )

    sa_row = await db.execute(
        select(StudentAssignment).where(
            StudentAssignment.student_id == student_id,
            StudentAssignment.assignment_id == assignment.id,
        )
    )
    sa = sa_row.scalar_one_or_none()
    if sa is None:
        sa = StudentAssignment(
            student_id=student_id,
            assignment_id=assignment.id,
            seed=random.randint(1, 10_000_000),
            draft_answers={},
        )
        db.add(sa)
        await db.flush()

    return student, sa, assignment


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------


@router.get("/{slug}")
async def get_assignment(
    ctx: tuple[Student, StudentAssignment, Assignment] = Depends(_get_context),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    _, sa, assignment = ctx
    result = await db.execute(select(Submission).where(Submission.student_assignment_id == sa.id))
    all_subs = list(result.scalars().all())
    subs_by_problem: dict[uuid.UUID, list[Submission]] = {}
    for s in all_subs:
        subs_by_problem.setdefault(s.assignment_problem_id, []).append(s)

    state = compute_access(assignment, sa)
    await _finalize_if_closed(db, assignment, sa, subs_by_problem, state)
    return _assignment_summary(assignment, sa, subs_by_problem, state)


@router.get("/{slug}/problems/{index}")
async def get_problem(
    index: int,
    ctx: tuple[Student, StudentAssignment, Assignment] = Depends(_get_context),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    _, sa, assignment = ctx
    slot, ap = _resolve_slot(assignment, index)

    generator = _generator_for(ap)
    seed = _effective_seed(sa, slot)
    params = _generator_params(ap, index)
    display = generator.generate(seed=seed, params=params)

    result = await db.execute(
        select(Submission).where(
            Submission.student_assignment_id == sa.id,
            Submission.assignment_problem_id == ap.id,
        )
    )
    subs = list(result.scalars().all())

    state = compute_access(assignment, sa)

    if not is_gradeable(ap.problem_type):
        # Displayable but unanswerable. Returning 200 with an empty answer
        # schema keeps one unimplemented slot from breaking the whole review
        # page; the write routes reject it explicitly with a 501.
        return {
            "schemaVersion": 1,
            "index": index,
            "problemType": ap.problem_type,
            "prompt": {"title": display.title, "body": display.instructions, "notes": []},
            "geometry": None,
            "answerSchema": {"groups": []},
            "savedAnswers": {},
            "attemptCount": len(subs),
            "maxAttempts": assignment.max_attempts,
            "locked": True,
            "lockReason": "unavailable",
            "correctAnswers": None,
        }

    geometry, answer_schema = build_display_payload(ap.problem_type, display, params)
    field_keys = [f["key"] for g in answer_schema["groups"] for f in g["fields"]]

    access = problem_access(state, subs)
    saved_answers = resolve_saved_answers(slot, sa.draft_answers, subs, access, field_keys)

    # The single choke point for solution data on a student route. Building it
    # is gated on the assignment being closed AND the instructor opting in;
    # every other path never calls solve() at all.
    correct_answers: dict[str, Any] | None = None
    if state.reveal_solutions:
        decimals_by_key = {
            f["key"]: f.get("decimals") for g in answer_schema["groups"] for f in g["fields"]
        }
        if ap.problem_type == "truss":
            correct_answers = _solution_answers(
                generator, seed, params, geometry["members"], decimals_by_key
            )
        else:
            correct_answers = _generic_solution_answers(
                generator, seed, params, field_keys, decimals_by_key
            )

    return {
        "schemaVersion": 1,
        "index": index,
        "problemType": ap.problem_type,
        "prompt": {
            "title": display.title,
            "body": display.instructions,
            "notes": [],
        },
        "geometry": geometry,
        "answerSchema": answer_schema,
        "savedAnswers": saved_answers,
        "attemptCount": len(subs),
        "maxAttempts": (
            assignment.max_attempts + (sa.extra_attempts or 0)
            if assignment.max_attempts is not None
            else None
        ),
        "locked": access != "editable",
        "lockReason": lock_reason_for_problem(state, access),
        "correctAnswers": correct_answers,
    }


@router.put("/{slug}/problems/{index}/answers")
async def save_answers(
    index: int,
    body: AnswersRequest,
    ctx: tuple[Student, StudentAssignment, Assignment] = Depends(_get_context),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    _, sa, assignment = ctx
    slot, ap = _resolve_slot(assignment, index)
    _require_gradeable(ap)

    subs = await _submissions_for_problem(db, sa, ap)
    assert_writable(problem_access(compute_access(assignment, sa), subs))

    drafts = dict(sa.draft_answers or {})
    drafts[str(slot)] = body.answers
    sa.draft_answers = drafts
    db.add(sa)
    return {"savedAt": datetime.now(UTC).isoformat()}


@router.post("/{slug}/problems/{index}/check")
async def check_answers(
    index: int,
    body: AnswersRequest,
    ctx: tuple[Student, StudentAssignment, Assignment] = Depends(_get_context),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    _, sa, assignment = ctx
    slot, ap = _resolve_slot(assignment, index)
    _require_gradeable(ap)

    existing_subs = await _submissions_for_problem(db, sa, ap)
    assert_writable(problem_access(compute_access(assignment, sa), existing_subs))

    generator = _generator_for(ap)
    seed = _effective_seed(sa, slot)
    params = _generator_params(ap, index)

    display = generator.generate(seed=seed, params=params)

    if ap.problem_type == "truss":
        geometry = build_truss_geometry(display.visual_schema)
        members = geometry["members"]

        # Same seed and same params as generate(), or the student would be graded
        # against a different truss than the one they were shown.
        ground_truth = generator.solve(seed=seed, params=params)
        member_solutions = ground_truth["member_solutions"]

        per_field = _check_answers(
            body.answers,
            member_solutions,
            members,
            assignment.tolerance,
            zero_force_mode=int(params.get("question_mode", 1)) == 2,
        )
        # `len(per_field) > 0` matters: with no fields, all({}) is vacuously True
        # and the problem would grade as fully correct without an answer.
        all_correct = (
            len(per_field) > 0 and all(per_field.values()) and len(per_field) == len(members)
        )
        total_items = len(members)
        item_label = "members"
    else:
        # Same seed and params as generate(), for the same reason as above.
        grading = generator.check(
            seed=seed,
            submission=AnswerSubmission(answers=body.answers),
            tolerance=assignment.tolerance,
            params=params,
        )
        per_field = {k: r.is_correct for k, r in grading.field_results.items()}
        # Guard again rather than trusting `grading.is_passed`: a generator with
        # no expected fields scores 0/0, and not every domain is guaranteed to
        # treat that as a failure.
        all_correct = len(per_field) > 0 and grading.is_passed
        total_items = len(per_field)
        item_label = "fields"

    effective_max_attempts = (
        assignment.max_attempts + (sa.extra_attempts or 0)
        if assignment.max_attempts is not None
        else None
    )
    if effective_max_attempts is not None and len(existing_subs) >= effective_max_attempts:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You have exceeded the maximum number of attempts.",
        )

    attempt_number = len(existing_subs) + 1

    submission = Submission(
        student_assignment_id=sa.id,
        assignment_problem_id=ap.id,
        attempt_number=attempt_number,
        answers=dict(body.answers),
        raw_score=1.0 if all_correct else 0.0,
        net_score=1.0 if all_correct else 0.0,
        is_passed=all_correct,
        field_verdicts=dict(per_field),
    )
    db.add(submission)

    # Checking is also saving. Without this a student who checks but never
    # presses "Save Progress" loses the answer on reload, because savedAnswers
    # reads the draft blob and check only ever wrote the submission row.
    # Copy-then-reassign: draft_answers is a plain JSON column, so in-place
    # mutation is not tracked and would silently not persist.
    drafts = dict(sa.draft_answers or {})
    drafts[str(slot)] = dict(body.answers)
    sa.draft_answers = drafts
    db.add(sa)

    if all_correct:
        prob_status = "correct"
        message = f"All {item_label} correct. Great work!"
    elif attempt_number > 1:
        wrong = sum(1 for v in per_field.values() if not v)
        message = (
            f"{wrong} of {total_items} {item_label} incorrect. "
            "Check your signs and equilibrium equations."
        )
        prob_status = "incorrect"
    else:
        wrong = sum(1 for v in per_field.values() if not v)
        message = f"{wrong} of {total_items} {item_label} incorrect."
        prob_status = "incorrect"

    return {
        "correct": all_correct,
        "perField": per_field,
        "message": message,
        "attemptCount": attempt_number,
        "problemStatus": prob_status,
    }


@router.post("/{slug}/submit")
async def submit_assignment(
    ctx: tuple[Student, StudentAssignment, Assignment] = Depends(_get_context),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    _, sa, assignment = ctx

    result = await db.execute(select(Submission).where(Submission.student_assignment_id == sa.id))
    all_subs = list(result.scalars().all())

    if sa.submitted_at:
        return _build_submission_result(sa, assignment, all_subs)

    subs_by_problem: dict[uuid.UUID, list[Submission]] = {}
    for s in all_subs:
        subs_by_problem.setdefault(s.assignment_problem_id, []).append(s)

    now = datetime.now(UTC)
    breakdown = compute_score(assignment.problems, subs_by_problem, _gradeable_map(assignment))
    sa.submitted_at = now
    sa.finalized_at = now
    sa.final_score = breakdown.earned
    db.add(sa)

    return _build_submission_result(sa, assignment, all_subs)


@router.get("/{slug}/result")
async def get_result(
    ctx: tuple[Student, StudentAssignment, Assignment] = Depends(_get_context),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    _, sa, assignment = ctx

    result = await db.execute(select(Submission).where(Submission.student_assignment_id == sa.id))
    all_subs = list(result.scalars().all())
    subs_by_problem: dict[uuid.UUID, list[Submission]] = {}
    for s in all_subs:
        subs_by_problem.setdefault(s.assignment_problem_id, []).append(s)

    state = compute_access(assignment, sa)
    if not state.closed:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not submitted yet")

    # A deadline-closed assignment has a result even though nobody submitted.
    await _finalize_if_closed(db, assignment, sa, subs_by_problem, state)
    return _build_submission_result(sa, assignment, all_subs)


def _build_submission_result(
    sa: StudentAssignment,
    assignment: Assignment,
    all_subs: list[Submission],
) -> dict[str, Any]:
    subs_by_problem: dict[uuid.UUID, list[Submission]] = {}
    for s in all_subs:
        subs_by_problem.setdefault(s.assignment_problem_id, []).append(s)

    breakdown = compute_score(assignment.problems, subs_by_problem, _gradeable_map(assignment))

    return {
        # Falls back to finalized_at so a deadline-closed assignment reports
        # when it closed rather than a bare null.
        "submittedAt": isoformat_utc(sa.submitted_at or sa.finalized_at),
        "score": {"earned": breakdown.earned, "total": breakdown.total},
        "problems": [
            {"index": p.index, "status": p.status, "points": p.earned} for p in breakdown.problems
        ],
    }
