"""Authentication route controller for student and instructor portals.

Handles password hashing, session cookie issuance, student-to-roster
auto-linking, and session validation.
"""

from hmac import compare_digest
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.google_auth import (
    GoogleIdentity,
    create_google_pending_token,
    decode_google_pending_token,
    verify_google_id_token,
)
from app.core.identity import normalize_pid
from app.core.security import (
    clear_instructor_cookie,
    clear_student_cookie,
    hash_password,
    set_instructor_cookie,
    set_student_cookie,
    verify_password,
)
from app.db.models import Instructor, RosterEntry, Student
from app.db.session import get_db
from app.schemas.auth import (
    GoogleAuthRequest,
    GoogleCompleteRequest,
    InstructorLoginRequest,
    InstructorRegisterRequest,
    StudentLoginRequest,
    StudentRegisterRequest,
)
from app.services.authz import require_instructor

router = APIRouter(prefix="/auth", tags=["auth"])


def _student_out(student: Student) -> dict[str, Any]:
    """Format student response dictionary."""
    return {
        "id": str(student.id),
        "firstName": student.first_name,
        "lastName": student.last_name,
    }


def _instructor_out(instructor: Instructor) -> dict[str, Any]:
    """Format instructor response dictionary."""
    return {
        "id": str(instructor.id),
        "name": instructor.name,
        "email": instructor.email,
    }


async def _link_roster_entries(
    db: AsyncSession, student: Student, email: str | None = None
) -> None:
    """Auto-link unlinked roster entries matching the student's PID or email."""
    norm_pid = normalize_pid(student.pid)
    match_clause: Any = func.upper(RosterEntry.pid) == norm_pid
    if email:
        match_clause = or_(match_clause, func.lower(RosterEntry.email) == email.lower())

    unlinked_rows = (
        (
            await db.execute(
                select(RosterEntry).where(
                    match_clause,
                    RosterEntry.student_id.is_(None),
                )
            )
        )
        .scalars()
        .all()
    )
    for entry in unlinked_rows:
        entry.student_id = student.id
        db.add(entry)


@router.get("/config", summary="Public authentication configuration")
async def get_auth_config() -> dict[str, Any]:
    """Return non-secret auth capabilities for the login UI."""
    return {
        "googleClientId": settings.google_client_id,
        "studentPasswordAuthEnabled": settings.student_password_auth_enabled,
    }


def _bind_google_identity(student: Student, identity: GoogleIdentity) -> None:
    """Attach a verified Google account to a Student, rejecting account hijacking."""
    if student.google_sub is not None and student.google_sub != identity.sub:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This PID is already linked to a different Google account",
        )
    student.google_sub = identity.sub
    student.email = identity.email


# ---------------------------------------------------------------------------
# Student Authentication Routes
# ---------------------------------------------------------------------------


@router.post(
    "/student/register",
    status_code=status.HTTP_201_CREATED,
    summary="Register new student account",
)
async def register_student(
    body: StudentRegisterRequest,
    response: Response,
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Register a new student, automatically linking matching roster entries."""
    if not settings.student_password_auth_enabled:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Password registration is disabled; sign in with Google.",
        )
    norm_pid = normalize_pid(body.pid)
    existing_row = await db.execute(select(Student).where(func.upper(Student.pid) == norm_pid))
    if existing_row.scalar_one_or_none() is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="PID already registered")

    student = Student(
        pid=body.pid,
        first_name=body.firstName,
        last_name=body.lastName,
        password_hash=hash_password(body.password),
    )
    db.add(student)
    await db.flush()

    await _link_roster_entries(db, student)
    await db.commit()
    await db.refresh(student)

    set_student_cookie(response, student.id)
    return {"student": _student_out(student)}


@router.post("/student/login", summary="Student login")
async def login_student(
    body: StudentLoginRequest,
    response: Response,
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Authenticate student via PID and password, auto-linking any new course roster entries."""
    if not settings.student_password_auth_enabled:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Password login is disabled; sign in with Google.",
        )
    norm_pid = normalize_pid(body.pid)
    student_row = await db.execute(select(Student).where(func.upper(Student.pid) == norm_pid))
    student = student_row.scalar_one_or_none()

    if (
        student is None
        or student.password_hash is None
        or not verify_password(body.password, student.password_hash)
    ):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid credentials")

    await _link_roster_entries(db, student)
    await db.commit()

    set_student_cookie(response, student.id)
    return {"student": _student_out(student)}


@router.post("/student/google", summary="Student login via Google OAuth ID token")
async def google_login_student(
    body: GoogleAuthRequest,
    response: Response,
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Verify @ucsd.edu Google ID token, link roster, or request one-time PID completion."""
    identity = await verify_google_id_token(body.credential)

    # 1. Returning Google user.
    student_row = await db.execute(select(Student).where(Student.google_sub == identity.sub))
    student = student_row.scalar_one_or_none()
    if student is not None:
        student.email = identity.email
        await _link_roster_entries(db, student, email=identity.email)
        await db.commit()
        set_student_cookie(response, student.id)
        return {"status": "ok", "student": _student_out(student)}

    # 2. Match against pre-imported course roster entries by email.
    roster_rows = (
        (
            await db.execute(
                select(RosterEntry).where(
                    func.lower(RosterEntry.email) == identity.email.lower(),
                )
            )
        )
        .scalars()
        .all()
    )
    linked_entry = next((r for r in roster_rows if r.student_id is not None), None)
    if linked_entry is not None and linked_entry.student_id is not None:
        existing_row = await db.execute(
            select(Student).where(Student.id == linked_entry.student_id)
        )
        student = existing_row.scalar_one_or_none()
        if student is not None:
            _bind_google_identity(student, identity)
            await _link_roster_entries(db, student, email=identity.email)
            await db.commit()
            set_student_cookie(response, student.id)
            return {"status": "ok", "student": _student_out(student)}

    unlinked_entry = next((r for r in roster_rows if r.pid), None)
    if unlinked_entry is not None and unlinked_entry.pid is not None:
        norm_pid = normalize_pid(unlinked_entry.pid)
        existing_by_pid = (
            await db.execute(select(Student).where(func.upper(Student.pid) == norm_pid))
        ).scalar_one_or_none()
        if existing_by_pid is not None:
            student = existing_by_pid
            _bind_google_identity(student, identity)
        else:
            student = Student(
                pid=norm_pid,
                email=identity.email,
                google_sub=identity.sub,
                first_name=identity.first_name or unlinked_entry.first_name or "Student",
                last_name=identity.last_name or unlinked_entry.last_name or "",
                password_hash=None,
            )
            db.add(student)
            await db.flush()
        await _link_roster_entries(db, student, email=identity.email)
        await db.commit()
        await db.refresh(student)
        set_student_cookie(response, student.id)
        return {"status": "ok", "student": _student_out(student)}

    # 3. Not yet on any roster: ask the student once for their PID.
    pending_token = create_google_pending_token(identity)
    return {
        "status": "needs_pid",
        "pendingToken": pending_token,
        "email": identity.email,
    }


@router.post("/student/google/complete", summary="Complete Google sign-in with UCSD PID")
async def google_complete_student(
    body: GoogleCompleteRequest,
    response: Response,
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Attach PID for a verified Google user not yet on a roster, then issue session cookie."""
    identity = decode_google_pending_token(body.pendingToken)
    norm_pid = normalize_pid(body.pid)

    existing_by_pid = (
        await db.execute(select(Student).where(func.upper(Student.pid) == norm_pid))
    ).scalar_one_or_none()

    if existing_by_pid is not None:
        student = existing_by_pid
        _bind_google_identity(student, identity)
    else:
        student = Student(
            pid=norm_pid,
            email=identity.email,
            google_sub=identity.sub,
            first_name=identity.first_name or "Student",
            last_name=identity.last_name or "",
            password_hash=None,
        )
        db.add(student)
        await db.flush()

    await _link_roster_entries(db, student, email=identity.email)
    await db.commit()
    await db.refresh(student)

    set_student_cookie(response, student.id)
    return {"status": "ok", "student": _student_out(student)}


@router.post("/student/logout", summary="Student logout")
async def logout_student(response: Response) -> dict[str, bool]:
    """Clear student session cookie server-side."""
    clear_student_cookie(response)
    return {"ok": True}


# ---------------------------------------------------------------------------
# Instructor Authentication Routes
# ---------------------------------------------------------------------------


@router.post(
    "/instructor/register",
    status_code=status.HTTP_201_CREATED,
    summary="Register instructor account",
)
async def register_instructor(
    body: InstructorRegisterRequest,
    response: Response,
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Register a new instructor or TA account."""
    if not settings.is_development or settings.instructor_invite_code is not None:
        expected = settings.instructor_invite_code
        provided = body.inviteCode or ""
        if not expected or not compare_digest(provided, expected):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Instructor registration requires a valid invite code",
            )

    email = body.email
    existing_row = await db.execute(select(Instructor).where(func.lower(Instructor.email) == email))
    if existing_row.scalar_one_or_none() is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Email already registered")

    instructor = Instructor(
        email=email,
        name=body.name,
        password_hash=hash_password(body.password),
    )
    db.add(instructor)
    await db.commit()
    await db.refresh(instructor)

    set_instructor_cookie(response, instructor.id)
    return {"instructor": _instructor_out(instructor)}


@router.post("/instructor/login", summary="Instructor login")
async def login_instructor(
    body: InstructorLoginRequest,
    response: Response,
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Authenticate instructor or TA via email and password."""
    email = body.email
    row = await db.execute(select(Instructor).where(func.lower(Instructor.email) == email))
    instructor = row.scalar_one_or_none()

    if instructor is None or not verify_password(body.password, instructor.password_hash):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid credentials")

    set_instructor_cookie(response, instructor.id)
    return {"instructor": _instructor_out(instructor)}


@router.post("/instructor/logout", summary="Instructor logout")
async def logout_instructor(response: Response) -> dict[str, bool]:
    """Clear instructor session cookie server-side."""
    clear_instructor_cookie(response)
    return {"ok": True}


@router.get("/instructor/me", summary="Read current instructor profile")
async def read_instructor_me(
    instructor: Instructor = Depends(require_instructor),
) -> dict[str, Any]:
    """Rehydrate active instructor session from httpOnly cookie."""
    return {"instructor": _instructor_out(instructor)}
