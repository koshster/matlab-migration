# Backend Engineering Guidelines for AI Agents & Developers

## 1. Core Architecture & SOLID Principles

The backend is built with FastAPI, SQLAlchemy 2.0 (Async), and NumPy/SciPy under a pluggable Model-View-Controller (MVC) architecture.

### SOLID Implementation Rules
* **Single Responsibility Principle (SRP)**:
  * Route controllers (`app/api/v1/`) only handle HTTP request routing, input validation, status codes, and DTO serialization.
  * Mechanics domain logic (`app/problems/`) contains zero database or HTTP code.
  * Persistence logic (`app/db/`, `app/services/`) handles database queries, transactions, and role enforcement only.
* **Open-Closed Principle (OCP)**:
  * Adding a new problem type (e.g. Truss, Beam, Rigid Body, Frame) requires creating a single domain class implementing `ProblemGeneratorProtocol` and registering it in `app/problems/__init__.py`.
  * Shared controllers, database schemas, and grading pipelines must NEVER be modified when adding new problem types.
* **Liskov Substitution Principle (LSP)**:
  * All problem generators must satisfy `ProblemGeneratorProtocol` (`problem_type`, `display_name`, `params_schema`, `generate`, `solve`, `check`).
* **Interface Segregation Principle (ISP)**:
  * Separate contracts for display schema (`ProblemDisplayData`), solver execution (`solve`), and answer grading (`check`).
* **Dependency Inversion Principle (DIP)**:
  * Route handlers and grading services depend strictly on abstract protocols (`ProblemGeneratorProtocol`, `AsyncSession`), never on concrete problem classes or database engines.

---

## 2. Command Execution & Interaction Policy

* **DO NOT run shell commands or test scripts automatically.**
* The user executes all terminal commands (e.g. `docker compose`, `pytest`, `git`, `alembic`).
* The assistant must stop, output the exact command for the user, and allow the user to execute it.
* **NO EMOJIS** in code, comments, commit messages, or responses unless explicitly requested by the user.

---

## 3. Code & Documentation Quality Standards

* **Python Standard**: Python 3.12+ syntax with strict type annotations.
* **Type Safety**: All backend code must pass `mypy --strict app tests`. No untyped `Any`, no `type: ignore` without explicit justification.
* **File Headers**: Every Python file must begin with a clear module docstring describing its role, inputs, and architectural boundaries.
* **Function Docstrings**: Every public function and class method must include docstrings specifying arguments, return types, and exceptions raised.
* **Inline Comments**: Provide clear inline comments explaining non-obvious mathematical steps (e.g. Delaunay edge deduplication, determinant checks, matrix equilibrium assembly, angle thresholds, cross-product signs).
* **Documentation Maintenance**: After any architectural change, table modification, or endpoint addition, update `README.md`, `AGENTS.md`, and walkthrough artifacts immediately.

---

## 4. Security, Authorization & Domain Invariants

* **Session Token Separation & Production Guards**:
  * Instructor session JWTs (signed via `PyJWT`) contain `typ: "instructor"`, stored in `instructor_session` cookie.
  * Student session JWTs contain `typ: "student"`, stored in `student_session` cookie.
  * Tokens minted for students cannot access admin routes; student tokens in instructor cookies return `401 Unauthorized`.
  * `Settings` rejects the default dev `SECRET_KEY` outside `development`/`test` (use 32+ bytes for HS256).
  * `POST /api/v1/auth/instructor/register` requires `INSTRUCTOR_INVITE_CODE` outside `development`/`test` (or whenever configured).
  * `CORS_ORIGINS` configures allowed frontend origins outside `development`.
* **Course-Scoped Access Control**:
  * Role hierarchy: `owner` > `instructor` > `ta` > `reader`.
  * All admin course and assignment endpoints check membership via `assert_course_role`.
  * Unauthorized instructors receive `404 Not Found` (rather than 403) to prevent course ID enumeration.
  * Staff (`reader`+) can inspect a student's seeded problem replay, reference answers, and attempt history via `GET /api/v1/admin/assignments/{assignment_id}/students/{student_id}` and export course-wide gradebooks via `GET /api/v1/admin/courses/{course_id}/gradebook`.
  * Staff (`ta`+) can grant deadline extensions (`dueAtOverride`), extra attempts (`extraAttempts`), whole-assignment score overrides (`scoreOverride`, validated with `allow_inf_nan=False` and `0 <= score <= 10000`), and per-question score overrides (`problemOverrides`) via `PATCH /api/v1/admin/assignments/{assignment_id}/students/{student_id}`, reset/reassign a student's attempt via `DELETE /api/v1/admin/assignments/{assignment_id}/students/{student_id}/attempt`, and instructors+ can delete assignments via `DELETE /api/v1/admin/assignments/{assignment_id}`.
* **Student Assignment Visibility & Access**:
  * Student dashboard listings (`GET /api/v1/student/assignments`) and direct assignment routes (`/api/v1/assignments/{slug}/...`) require `is_published=True`, active `RosterEntry`/`CourseEnrollment`, and `AssignmentTarget` membership when `audience == "selected"`.
* **Roster Pre-Account Linking & Student Google Auth**:
  * Instructors can upload CSV rosters with PIDs and emails before students create accounts.
  * Students sign in with `@ucsd.edu` Google Sign-In (`POST /api/v1/auth/student/google`, verified via `app/core/google_auth.py` enforcing `email_verified=True` and `hd == "ucsd.edu"`), matching `RosterEntry.email` or prompting once for PID (`POST /api/v1/auth/student/google/complete`). Password login/registration is gated by `student_password_auth_enabled` (enabled in dev/test, disabled in production).
  * When a student registers with a PID, `register_student` normalizes the PID and automatically links any pre-existing unlinked `RosterEntry` records to the new student account (`student_id = student.id`).
* **Zero Solution Leakage**:
  * `ProblemDisplayData` emitted to clients or preview endpoints must never contain reaction forces, member solutions, correct V/M choice IDs, or intermediate solver matrices.
  * `GRADEABLE_TYPES` (`{"truss", "rigid_body", "beam"}`) gates which problem types accept `/answers` and `/check` writes; `correctAnswers` is populated on student routes only when the assignment is closed for that student (accounting for any `due_at_override`) and `reveal_solutions_after_close` is enabled.
* **Seed Reproducibility**:
  * All random generation must use an explicit `numpy.random.Generator` initialized via `numpy.random.default_rng(seed)`. Global RNG states (e.g. `random.seed()`) must not be used in domain generators.
* **Physical Determinacy & Equilibrium Invariants**:
  * **Planar Trusses**: Enforce simple truss determinacy $m = 2n - 3$ (where $m$ is member count and $n$ is joint count) with minimum angle thresholds ($\ge 30^\circ$), outward-oriented pin and roller supports, and `question_mode` (`1`: Member Forces, `2`: Zero-Force Members).
  * **2D Rigid Bodies**: Enforce global 2D static equilibrium $\sum F_x = 0, \sum F_y = 0, \sum M_O = 0$ with non-singular support configurations:
    * *Case 1 (3 Rollers)*: Non-parallel, non-collinear reaction lines of action.
    * *Case 2 (Pin + Roller)*: Non-singular moment arm ($\Delta x \ne 0$ for vertical rollers, $\Delta y \ne 0$ for horizontal rollers).
    * *Case 3 (Fixed Wall)*: Cantilever boundary placed on terminal degree-1 dead-end nodes with reactions $A_x, A_y, M_A$.
  * **2D Beams**: Enforce static equilibrium for Fixed Wall ($A_x, A_y, M_A$) and Pin + Roller ($A_x, A_y, B_y$) beams under concentrated forces, couples, and rectangular/triangular distributed loads, with `question_mode` (`1`: Reactions only, `2`: V & M Diagram MC, `3`: Two-Part).
* **Privacy**:
  * Student PIDs and emails must never appear in public log streams, URL paths, or unhandled exception messages.

---

## 5. Directory Structure Reference

```
backend/
├── alembic/                          # Database migrations
│   ├── versions/                     # Migration version scripts
│   └── env.py                        # Alembic async migration environment
├── app/
│   ├── api/v1/                       # Route controllers
│   │   ├── admin/                    # Courses, roster, assignments, preview, gradebook, reset
│   │   ├── assignments.py            # Student assignment access, draft saving, grading, submit
│   │   ├── auth.py                   # Student/Instructor registration, login, auto-linking
│   │   ├── health.py                 # System health probe
│   │   ├── problems.py               # Problem type introspection/generation endpoints
│   │   ├── router.py                 # Central v1 API router
│   │   └── student.py                # Student invitations, enrolled courses, dashboard assignments
│   ├── core/                         # Core infrastructure
│   │   ├── config.py                 # Pydantic BaseSettings & production security validators
│   │   ├── google_auth.py            # Google OIDC ID token verification & pending tokens
│   │   ├── identity.py               # PID & email validation and normalization
│   │   └── security.py               # Argon2 hashing, PyJWT tokens, session cookies, auth guards
│   ├── db/                           # Persistence layer
│   │   ├── models/                   # SQLAlchemy 2.0 ORM models
│   │   └── session.py                # Async database engine & session dependency
│   ├── services/                     # Shared domain & authorization services
│   │   ├── access.py                 # Deadline/lock/reveal access state computation
│   │   ├── authz.py                  # Course-scoped role hierarchy guards
│   │   ├── problem_display.py        # Wire geometry & answerSchema builders (numeric + enum)
│   │   └── scoring.py                # Points-weighted scoring & draft/submission recovery
│   ├── problems/                     # Mechanics domain engines
│   │   ├── base.py                   # ProblemGeneratorProtocol & DTO schemas
│   │   ├── registry.py               # ProblemRegistry singleton
│   │   ├── beam/                     # 2D Beam generator, supports, loads, solver & V/M diagrams
│   │   ├── rigid_body/               # 2D Rigid Body generator, geometry, supports, loads, solver
│   │   └── truss/                    # 2D Truss generator, geometry, supports, loads, solver
│   └── scripts/                      # Management scripts
│       └── seed.py                   # Database seeder (instructor, courses, roster, demo student)
├── tests/                            # Automated test suite (345 unit & integration tests)
│   ├── test_accommodations_and_replay.py # Replay, accommodations, score overrides & RBAC tests
│   ├── test_beam.py                  # Unit & API tests for 2D beam modes & V/M diagrams
│   ├── test_google_auth.py           # Student @ucsd.edu Google Sign-In & roster-linking tests
│   ├── test_truss_zero_force.py      # Truss outward pin rotation & zero-force mode tests
│   ├── test_security_audit.py        # Auth, RBAC, CORS, SQLi, & attempt-reset security tests
│   └── ...                           # Additional unit, contract, gradebook, and portal tests
├── Dockerfile                        # Container build configuration
└── pyproject.toml                    # Dependencies, pytest, ruff, and mypy configuration
```

---

## 6. Development & Verification Workflow

1. **Database Migrations**:
   ```bash
   docker compose run --rm backend alembic upgrade head
   ```
2. **Database Seeding**:
   ```bash
   docker compose run --rm backend python -m app.scripts.seed
   ```
3. **Running the Test Suite**:
   ```bash
   pytest
   ```
4. **Code Quality & Type Checking**:
   ```bash
   ruff check app tests
   mypy --strict app tests
   ```
