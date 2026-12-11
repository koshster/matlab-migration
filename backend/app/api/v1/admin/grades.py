"""Instructor gradebook and assignment analytics.

Deliberately not gated on the assignment being closed: staff need to watch a
class work through an assignment, not just read the post-mortem. Reader is
enough -- TAs and graders need visibility without edit rights.

The roster, not the set of students who happened to open the assignment, is the
denominator. A student who never started still appears as `not_started`, which
is exactly the signal an instructor is looking for.
"""

import math
import secrets
import statistics
import uuid
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import and_, case, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.api.v1.assignments import (
    _effective_seed,
    _generator_for,
    _generator_params,
    _generic_solution_answers,
    _solution_answers,
    is_gradeable,
)
from app.db.models import (
    Assignment,
    AssignmentProblem,
    Course,
    Instructor,
    RosterEntry,
    Student,
    StudentAssignment,
    Submission,
)
from app.db.session import get_db
from app.services.access import (
    as_utc,
    compute_access,
    effective_close_at,
    isoformat_utc,
    problem_access,
)
from app.services.authz import assert_course_role, require_instructor
from app.services.problem_display import build_display_payload
from app.services.scoring import resolve_saved_answers

router = APIRouter(tags=["admin-grades"])


async def _load_assignment(db: AsyncSession, assignment_id: uuid.UUID) -> Assignment:
    row = await db.execute(
        select(Assignment)
        .where(Assignment.id == assignment_id)
        .options(selectinload(Assignment.problems), selectinload(Assignment.targets))
    )
    assignment = row.scalar_one_or_none()
    if assignment is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Assignment not found")
    return assignment


async def _gather(
    db: AsyncSession, assignment: Assignment
) -> tuple[list[tuple[RosterEntry, Student | None, StudentAssignment | None]], dict[Any, Any]]:
    """Three queries total, independent of class size.

    The per-problem aggregate is grouped in SQL rather than eager-loading every
    Submission row: a 40-student, 8-problem, 3-attempt assignment would
    otherwise materialize ~960 ORM objects to produce 320 integers.
    """
    targeted_entry_ids: set[uuid.UUID] | None = None
    if assignment.audience == "selected":
        targeted_entry_ids = {t.roster_entry_id for t in assignment.targets}

    roster_rows = (
        await db.execute(
            select(RosterEntry, Student, StudentAssignment)
            .outerjoin(Student, Student.id == RosterEntry.student_id)
            .outerjoin(
                StudentAssignment,
                and_(
                    StudentAssignment.student_id == RosterEntry.student_id,
                    StudentAssignment.assignment_id == assignment.id,
                ),
            )
            .where(
                RosterEntry.course_id == assignment.course_id,
                RosterEntry.status != "dropped",
            )
            .order_by(RosterEntry.last_name, RosterEntry.first_name)
        )
    ).all()

    rows: list[tuple[RosterEntry, Student | None, StudentAssignment | None]] = [
        (entry, student, sa)
        for entry, student, sa in roster_rows
        if targeted_entry_ids is None or entry.id in targeted_entry_ids
    ]

    # func.max(case(...)) rather than bool_or: bool_or is Postgres-only and the
    # test suite runs on SQLite.
    agg_rows = (
        await db.execute(
            select(
                Submission.student_assignment_id,
                Submission.assignment_problem_id,
                func.count(Submission.id).label("attempts"),
                func.max(case((Submission.is_passed, 1), else_=0)).label("passed"),
                func.max(Submission.submitted_at).label("last_at"),
            )
            .join(StudentAssignment, StudentAssignment.id == Submission.student_assignment_id)
            .where(StudentAssignment.assignment_id == assignment.id)
            .group_by(Submission.student_assignment_id, Submission.assignment_problem_id)
        )
    ).all()

    agg = {(r.student_assignment_id, r.assignment_problem_id): r for r in agg_rows}
    return rows, agg


def _student_status(
    assignment: Assignment, sa: StudentAssignment | None, attempted: bool
) -> tuple[str, Any]:
    if sa is None:
        return "not_started", None
    state = compute_access(assignment, sa)
    if state.close_reason == "submitted":
        return "submitted", state
    if state.closed:
        return "closed", state
    return ("in_progress" if attempted else "not_started"), state


def _display_name(entry: RosterEntry, student: Student | None) -> str:
    if student is not None:
        return f"{student.first_name} {student.last_name}".strip()
    parts = [p for p in (entry.first_name, entry.last_name) if p]
    return " ".join(parts) if parts else (entry.email or "Unknown")


def _compute_sa_earned(
    problems: list[AssignmentProblem],
    gradeable: dict[uuid.UUID, bool],
    sa: StudentAssignment | None,
    agg: dict[tuple[uuid.UUID, uuid.UUID], Any],
) -> float:
    """Compute earned points for one StudentAssignment, honoring per-problem and total overrides."""
    if sa is not None and sa.score_override is not None:
        return float(sa.score_override)
    prob_overrides = (sa.problem_overrides or {}) if sa is not None else {}
    earned = 0.0
    for ap in problems:
        override_pts = prob_overrides.get(str(ap.id))
        if override_pts is not None:
            earned += float(override_pts)
            continue
        if sa is None or not gradeable[ap.id]:
            continue
        record = agg.get((sa.id, ap.id))
        if record is not None and bool(record.passed):
            earned += float(ap.points)
    return earned


@router.get(
    "/courses/{course_id}/gradebook",
    summary="Multi-assignment gradebook summary for Canvas CSV merge/export",
)
async def get_course_gradebook(
    course_id: uuid.UUID,
    instructor: Instructor = Depends(require_instructor),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Return all assignments and per-student final/overridden scores for one course."""
    course_row = await db.execute(select(Course).where(Course.id == course_id))
    if course_row.scalar_one_or_none() is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Course not found")
    await assert_course_role(db, course_id, instructor, minimum="reader")

    assignments = list(
        (
            await db.execute(
                select(Assignment)
                .where(Assignment.course_id == course_id)
                .options(selectinload(Assignment.problems), selectinload(Assignment.targets))
                .order_by(Assignment.created_at.asc())
            )
        )
        .scalars()
        .all()
    )

    roster_rows = (
        await db.execute(
            select(RosterEntry, Student)
            .outerjoin(Student, Student.id == RosterEntry.student_id)
            .where(
                RosterEntry.course_id == course_id,
                RosterEntry.status != "dropped",
            )
            .order_by(RosterEntry.last_name, RosterEntry.first_name)
        )
    ).all()

    assignment_ids = [a.id for a in assignments]
    sa_by_key: dict[tuple[uuid.UUID, uuid.UUID], StudentAssignment] = {}
    agg: dict[tuple[uuid.UUID, uuid.UUID], Any] = {}

    if assignment_ids:
        sa_rows = (
            (
                await db.execute(
                    select(StudentAssignment).where(
                        StudentAssignment.assignment_id.in_(assignment_ids)
                    )
                )
            )
            .scalars()
            .all()
        )
        sa_by_key = {(sa.assignment_id, sa.student_id): sa for sa in sa_rows}
        sa_ids = [sa.id for sa in sa_rows]
        if sa_ids:
            agg_rows = (
                await db.execute(
                    select(
                        Submission.student_assignment_id,
                        Submission.assignment_problem_id,
                        func.max(case((Submission.is_passed, 1), else_=0)).label("passed"),
                    )
                    .where(Submission.student_assignment_id.in_(sa_ids))
                    .group_by(Submission.student_assignment_id, Submission.assignment_problem_id)
                )
            ).all()
            agg = {(r.student_assignment_id, r.assignment_problem_id): r for r in agg_rows}

    assignments_meta: list[dict[str, Any]] = []
    assignment_calc: list[
        tuple[Assignment, list[AssignmentProblem], dict[uuid.UUID, bool], set[uuid.UUID] | None]
    ] = []
    for a in assignments:
        probs = sorted(a.problems, key=lambda p: p.order_index)
        gradeable = {ap.id: is_gradeable(ap.problem_type) for ap in probs}
        total_pts = sum(float(ap.points) for ap in probs if gradeable[ap.id])
        targets = {t.roster_entry_id for t in a.targets} if a.audience == "selected" else None
        assignments_meta.append(
            {
                "id": str(a.id),
                "slug": a.slug,
                "title": a.title,
                "totalPoints": total_pts,
                "isPublished": a.is_published,
                "dueAt": isoformat_utc(a.due_at),
            }
        )
        assignment_calc.append((a, probs, gradeable, targets))

    out_rows: list[dict[str, Any]] = []
    for entry, student in roster_rows:
        scores: dict[str, float | None] = {}
        for a, probs, gradeable, targets in assignment_calc:
            if targets is not None and entry.id not in targets:
                scores[str(a.id)] = None
                continue
            sa = sa_by_key.get((a.id, student.id)) if student is not None else None
            if sa is None:
                scores[str(a.id)] = None
                continue
            state = compute_access(a, sa)
            if state.closed or sa.score_override is not None:
                scores[str(a.id)] = round(_compute_sa_earned(probs, gradeable, sa, agg), 4)
            else:
                scores[str(a.id)] = None

        out_rows.append(
            {
                "studentId": str(student.id) if student else None,
                "displayName": _display_name(entry, student),
                "externalId": entry.pid or "",
                "email": entry.email,
                "scores": scores,
            }
        )

    return {
        "courseId": str(course_id),
        "assignments": assignments_meta,
        "rows": out_rows,
    }


@router.get(
    "/assignments/{assignment_id}/gradebook",
    summary="Per-student scores and problem status for an assignment",
)
async def get_gradebook(
    assignment_id: uuid.UUID,
    instructor: Instructor = Depends(require_instructor),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    assignment = await _load_assignment(db, assignment_id)
    await assert_course_role(db, assignment.course_id, instructor, minimum="reader")

    problems = sorted(assignment.problems, key=lambda p: p.order_index)
    gradeable = {ap.id: is_gradeable(ap.problem_type) for ap in problems}
    total_points = sum(float(ap.points) for ap in problems if gradeable[ap.id])

    rows, agg = await _gather(db, assignment)

    out_rows: list[dict[str, Any]] = []
    for entry, student, sa in rows:
        cells: list[dict[str, Any]] = []
        earned = 0.0
        attempted = False
        last_activity: datetime | None = None
        prob_overrides = (sa.problem_overrides or {}) if sa is not None else {}

        for offset, ap in enumerate(problems):
            record = agg.get((sa.id, ap.id)) if sa is not None else None
            attempts = int(record.attempts) if record else 0
            passed = bool(record.passed) if record else False
            if attempts:
                attempted = True
                if record is not None and record.last_at is not None:
                    candidate = record.last_at
                    if last_activity is None or candidate > last_activity:
                        last_activity = candidate
            override_pts = prob_overrides.get(str(ap.id))
            if override_pts is not None:
                earned += float(override_pts)
            elif passed and gradeable[ap.id]:
                earned += float(ap.points)
            cells.append(
                {
                    "index": offset + 1,
                    "status": "correct" if passed else "incorrect" if attempts else "no_attempt",
                    "attemptCount": attempts,
                }
            )

        row_status, state = _student_status(assignment, sa, attempted)
        is_final = state is not None and state.closed
        has_total_override = sa is not None and sa.score_override is not None
        effective_earned = (
            float(sa.score_override)
            if (sa is not None and sa.score_override is not None)
            else earned
        )
        out_rows.append(
            {
                "studentId": str(student.id) if student else None,
                "displayName": _display_name(entry, student),
                "externalId": entry.pid or "",
                "status": row_status,
                # Withheld until the work is final: a partial score shown as a
                # grade would misrepresent a student mid-assignment.
                "earned": effective_earned if (is_final or has_total_override) else None,
                "total": total_points,
                "submittedAt": isoformat_utc(sa.submitted_at) if sa else None,
                "lastActivityAt": isoformat_utc(last_activity),
                "dueAtOverride": isoformat_utc(sa.due_at_override) if sa else None,
                "extraAttempts": sa.extra_attempts if sa else 0,
                "scoreOverride": sa.score_override if sa else None,
                "problemOverrides": dict(prob_overrides),
                "overrideReason": sa.override_reason if sa else None,
                "problems": cells,
            }
        )

    return {
        "assignmentId": str(assignment.id),
        "slug": assignment.slug,
        "title": assignment.title,
        "totalPoints": total_points,
        "closesAt": isoformat_utc(effective_close_at(assignment)),
        "problems": [
            {
                "index": offset + 1,
                "problemType": ap.problem_type,
                "points": float(ap.points),
                "gradeable": gradeable[ap.id],
            }
            for offset, ap in enumerate(problems)
        ],
        "rows": out_rows,
    }


@router.get(
    "/assignments/{assignment_id}/analytics",
    summary="Score distribution and per-problem success rates",
)
async def get_analytics(
    assignment_id: uuid.UUID,
    instructor: Instructor = Depends(require_instructor),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    assignment = await _load_assignment(db, assignment_id)
    await assert_course_role(db, assignment.course_id, instructor, minimum="reader")

    problems = sorted(assignment.problems, key=lambda p: p.order_index)
    gradeable = {ap.id: is_gradeable(ap.problem_type) for ap in problems}
    total_points = sum(float(ap.points) for ap in problems if gradeable[ap.id])

    rows, agg = await _gather(db, assignment)

    scores: list[float] = []
    started = submitted = closed = 0
    per_problem: dict[uuid.UUID, dict[str, float]] = {
        ap.id: {"attempted": 0.0, "correct": 0.0, "attempts": 0.0} for ap in problems
    }

    for _entry, _student, sa in rows:
        attempted_any = False
        earned = 0.0
        prob_overrides = (sa.problem_overrides or {}) if sa is not None else {}
        for ap in problems:
            record = agg.get((sa.id, ap.id)) if sa is not None else None
            override_pts = prob_overrides.get(str(ap.id))
            if not record:
                if override_pts is not None:
                    earned += float(override_pts)
                continue
            attempted_any = True
            bucket = per_problem[ap.id]
            bucket["attempted"] += 1
            bucket["attempts"] += int(record.attempts)
            if record.passed:
                bucket["correct"] += 1
            if override_pts is not None:
                earned += float(override_pts)
            elif record.passed and gradeable[ap.id]:
                earned += float(ap.points)

        if attempted_any:
            started += 1
        if sa is None:
            continue
        state = compute_access(assignment, sa)
        if state.close_reason == "submitted":
            submitted += 1
        if state.closed or sa.score_override is not None:
            closed += 1
            # Only final work enters the distribution; mixing in half-finished
            # sessions would drag every average toward zero.
            scores.append(float(sa.score_override) if sa.score_override is not None else earned)

    return {
        "assignmentId": str(assignment.id),
        "slug": assignment.slug,
        "title": assignment.title,
        "totalPoints": total_points,
        "closesAt": isoformat_utc(effective_close_at(assignment)),
        "studentCount": len(rows),
        "startedCount": started,
        "submittedCount": submitted,
        "closedCount": closed,
        "gradedCount": len(scores),
        "meanScore": round(statistics.fmean(scores), 4) if scores else None,
        "medianScore": round(statistics.median(scores), 4) if scores else None,
        "minScore": min(scores) if scores else None,
        "maxScore": max(scores) if scores else None,
        "problems": [
            {
                "index": offset + 1,
                "problemType": ap.problem_type,
                "gradeable": gradeable[ap.id],
                "attemptedCount": int(per_problem[ap.id]["attempted"]),
                "correctCount": int(per_problem[ap.id]["correct"]),
                "successRate": (
                    round(per_problem[ap.id]["correct"] / per_problem[ap.id]["attempted"], 4)
                    if per_problem[ap.id]["attempted"]
                    else None
                ),
                "meanAttempts": (
                    round(per_problem[ap.id]["attempts"] / per_problem[ap.id]["attempted"], 4)
                    if per_problem[ap.id]["attempted"]
                    else None
                ),
            }
            for offset, ap in enumerate(problems)
        ],
    }


@router.delete(
    "/assignments/{assignment_id}/students/{student_id}/attempt",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Reset a student's attempt so they get a fresh problem seed",
)
async def reset_student_attempt(
    assignment_id: uuid.UUID,
    student_id: uuid.UUID,
    instructor: Instructor = Depends(require_instructor),
    db: AsyncSession = Depends(get_db),
) -> None:
    """Delete a student's StudentAssignment (and its Submissions) so they can redo."""
    assignment = await _load_assignment(db, assignment_id)
    await assert_course_role(db, assignment.course_id, instructor, minimum="ta")

    sa_row = await db.execute(
        select(StudentAssignment).where(
            StudentAssignment.assignment_id == assignment_id,
            StudentAssignment.student_id == student_id,
        )
    )
    sa = sa_row.scalar_one_or_none()
    if sa is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Student attempt not found"
        )

    await db.delete(sa)
    await db.commit()


class StudentAccommodationUpdate(BaseModel):
    """Per-student accommodations and manual score override."""

    dueAtOverride: datetime | None = None
    extraAttempts: int | None = Field(default=None, ge=0, le=100)
    scoreOverride: float | None = Field(default=None, ge=0.0, le=10000.0, allow_inf_nan=False)
    problemOverrides: dict[str, float | None] | None = None
    overrideReason: str | None = Field(default=None, max_length=512)


async def _load_student_on_roster(
    db: AsyncSession, course_id: uuid.UUID, student_id: uuid.UUID
) -> tuple[RosterEntry, Student]:
    """Return (RosterEntry, Student) if enrolled on the course roster, or raise 404."""
    row = await db.execute(
        select(RosterEntry, Student)
        .join(RosterEntry, RosterEntry.student_id == Student.id)
        .where(
            RosterEntry.course_id == course_id,
            Student.id == student_id,
        )
        .limit(1)
    )
    pair = row.one_or_none()
    if pair is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Student is not enrolled in this course",
        )
    return pair[0], pair[1]


def _replay_problem(
    ap: AssignmentProblem,
    index: int,
    sa: StudentAssignment,
    subs: list[Submission],
    assignment: Assignment,
    now: datetime,
) -> dict[str, Any]:
    """Reconstruct a student's generated problem, reference solution, and attempt history."""
    slot = index - 1
    attempts = [
        {
            "id": str(s.id),
            "attemptNumber": s.attempt_number,
            "answers": s.answers,
            "rawScore": round(s.raw_score, 4),
            "netScore": round(s.net_score, 4),
            "isPassed": s.is_passed,
            "fieldVerdicts": s.field_verdicts,
            "submittedAt": isoformat_utc(s.submitted_at),
        }
        for s in subs
    ]
    prob_overrides = sa.problem_overrides or {}
    raw_override = prob_overrides.get(str(ap.id))
    base: dict[str, Any] = {
        "problemId": str(ap.id),
        "index": index,
        "problemType": ap.problem_type,
        "points": float(ap.points),
        "isPassed": any(s.is_passed for s in subs),
        "bestNetScore": round(max((s.net_score for s in subs), default=0.0), 4),
        "scoreOverride": round(float(raw_override), 4) if raw_override is not None else None,
        "attemptCount": len(subs),
        "attempts": attempts,
    }
    if not is_gradeable(ap.problem_type):
        return {
            **base,
            "prompt": {"title": f"Problem {index}", "body": "", "notes": []},
            "geometry": None,
            "answerSchema": {"groups": []},
            "correctAnswers": None,
            "latestAnswers": {},
            "latestVerdicts": {},
        }

    generator = _generator_for(ap)
    seed = _effective_seed(sa, slot)
    params = _generator_params(ap, index)
    display = generator.generate(seed=seed, params=params)
    geometry, answer_schema = build_display_payload(ap.problem_type, display, params)
    field_keys = [f["key"] for g in answer_schema["groups"] for f in g["fields"]]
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

    state = compute_access(assignment, sa, now=now)
    access = problem_access(state, subs)
    latest_answers = resolve_saved_answers(slot, sa.draft_answers, subs, access, field_keys)
    latest_verdicts = subs[-1].field_verdicts if subs else {}

    return {
        **base,
        "prompt": {
            "title": display.title,
            "body": display.instructions,
            "notes": [],
        },
        "geometry": geometry,
        "answerSchema": answer_schema,
        "correctAnswers": correct_answers,
        "latestAnswers": latest_answers,
        "latestVerdicts": latest_verdicts,
    }


@router.get(
    "/assignments/{assignment_id}/students/{student_id}",
    summary="Inspect a student's generated problems, attempts, and accommodations",
)
async def get_student_submission_detail(
    assignment_id: uuid.UUID,
    student_id: uuid.UUID,
    instructor: Instructor = Depends(require_instructor),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Return full problem replay, attempt history, and override metadata for one student."""
    assignment = await _load_assignment(db, assignment_id)
    await assert_course_role(db, assignment.course_id, instructor, minimum="reader")
    entry, student = await _load_student_on_roster(db, assignment.course_id, student_id)

    sa_row = await db.execute(
        select(StudentAssignment).where(
            StudentAssignment.assignment_id == assignment_id,
            StudentAssignment.student_id == student_id,
        )
    )
    sa = sa_row.scalar_one_or_none()
    if sa is None:
        return {
            "assignmentId": str(assignment.id),
            "student": {
                "id": str(student.id),
                "name": _display_name(entry, student),
                "email": entry.email,
                "pid": student.pid,
            },
            "started": False,
            "seed": None,
            "startedAt": None,
            "submittedAt": None,
            "finalizedAt": None,
            "finalScore": None,
            "dueAtOverride": None,
            "extraAttempts": 0,
            "scoreOverride": None,
            "problemOverrides": {},
            "overrideReason": None,
            "assignmentMaxAttempts": assignment.max_attempts,
            "effectiveMaxAttempts": assignment.max_attempts,
            "effectiveDueAt": isoformat_utc(effective_close_at(assignment)),
            "problems": [],
        }

    sub_rows = await db.execute(
        select(Submission)
        .where(Submission.student_assignment_id == sa.id)
        .order_by(Submission.attempt_number.asc(), Submission.submitted_at.asc())
    )
    subs_by_problem: dict[uuid.UUID, list[Submission]] = {}
    for sub in sub_rows.scalars().all():
        subs_by_problem.setdefault(sub.assignment_problem_id, []).append(sub)

    now = datetime.now(UTC)
    problems_sorted = sorted(assignment.problems, key=lambda p: p.order_index)
    problems_out = [
        _replay_problem(ap, idx, sa, subs_by_problem.get(ap.id, []), assignment, now)
        for idx, ap in enumerate(problems_sorted, start=1)
    ]

    return {
        "assignmentId": str(assignment.id),
        "student": {
            "id": str(student.id),
            "name": _display_name(entry, student),
            "email": entry.email,
            "pid": student.pid,
        },
        "started": True,
        "seed": sa.seed,
        "startedAt": isoformat_utc(sa.started_at),
        "submittedAt": isoformat_utc(sa.submitted_at),
        "finalizedAt": isoformat_utc(sa.finalized_at),
        "finalScore": round(sa.final_score, 4) if sa.final_score is not None else None,
        "dueAtOverride": isoformat_utc(sa.due_at_override),
        "extraAttempts": sa.extra_attempts,
        "scoreOverride": round(sa.score_override, 4) if sa.score_override is not None else None,
        "problemOverrides": dict(sa.problem_overrides or {}),
        "overrideReason": sa.override_reason,
        "assignmentMaxAttempts": assignment.max_attempts,
        "effectiveMaxAttempts": (
            assignment.max_attempts + (sa.extra_attempts or 0)
            if assignment.max_attempts is not None
            else None
        ),
        "effectiveDueAt": isoformat_utc(effective_close_at(assignment, sa)),
        "problems": problems_out,
    }


@router.patch(
    "/assignments/{assignment_id}/students/{student_id}",
    summary="Update a student's deadline extension, extra attempts, or score override",
)
async def update_student_accommodations(
    assignment_id: uuid.UUID,
    student_id: uuid.UUID,
    body: StudentAccommodationUpdate,
    instructor: Instructor = Depends(require_instructor),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Grant per-student accommodations or override final score (TA+ role)."""
    assignment = await _load_assignment(db, assignment_id)
    await assert_course_role(db, assignment.course_id, instructor, minimum="ta")
    await _load_student_on_roster(db, assignment.course_id, student_id)

    sa_row = await db.execute(
        select(StudentAssignment).where(
            StudentAssignment.assignment_id == assignment_id,
            StudentAssignment.student_id == student_id,
        )
    )
    sa = sa_row.scalar_one_or_none()
    if sa is None:
        sa = StudentAssignment(
            student_id=student_id,
            assignment_id=assignment.id,
            seed=secrets.randbelow(100_000) + 1,
        )
        db.add(sa)

    fields = body.model_fields_set
    if "dueAtOverride" in fields:
        sa.due_at_override = as_utc(body.dueAtOverride) if body.dueAtOverride is not None else None
        if (
            sa.due_at_override is not None
            and sa.due_at_override > datetime.now(UTC)
            and sa.submitted_at is None
        ):
            sa.finalized_at = None

    if "extraAttempts" in fields and body.extraAttempts is not None:
        sa.extra_attempts = body.extraAttempts

    if "scoreOverride" in fields:
        sa.score_override = body.scoreOverride

    if "problemOverrides" in fields and body.problemOverrides is not None:
        valid_ids = {str(ap.id) for ap in assignment.problems}
        updated_overrides = dict(sa.problem_overrides or {})
        for pid_str, val in body.problemOverrides.items():
            if pid_str not in valid_ids:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail=f"Unknown problemId '{pid_str}' for this assignment",
                )
            if val is None:
                updated_overrides.pop(pid_str, None)
            else:
                if not math.isfinite(val) or val < 0.0 or val > 10000.0:
                    raise HTTPException(
                        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                        detail="Problem score override must be between 0 and 10000",
                    )
                updated_overrides[pid_str] = float(val)
        sa.problem_overrides = updated_overrides

    if "overrideReason" in fields:
        reason = body.overrideReason.strip() if body.overrideReason is not None else None
        sa.override_reason = reason or None

    await db.commit()
    await db.refresh(sa)

    return {
        "assignmentId": str(assignment.id),
        "studentId": str(student_id),
        "dueAtOverride": isoformat_utc(sa.due_at_override),
        "extraAttempts": sa.extra_attempts,
        "scoreOverride": round(sa.score_override, 4) if sa.score_override is not None else None,
        "problemOverrides": dict(sa.problem_overrides or {}),
        "overrideReason": sa.override_reason,
        "effectiveMaxAttempts": (
            assignment.max_attempts + (sa.extra_attempts or 0)
            if assignment.max_attempts is not None
            else None
        ),
        "effectiveDueAt": isoformat_utc(effective_close_at(assignment, sa)),
    }
