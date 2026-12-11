# Statics Platform

A web replacement for MATLAB statics homework apps. Students solve randomly-generated statics problems (planar trusses, 2D rigid bodies, and beams) in the browser; the backend grades submissions server-side. An instructor dashboard lets Prof. Marko and course staff build assignments, inspect student submissions, grant deadline/attempt accommodations, override scores, reassign attempts, and export grades.

## Documentation

- **[LOCAL.md](LOCAL.md)** — Local development setup (Docker & bare-metal venv/npm), seeding, tests, and linters
- **[DEPLOY.md](DEPLOY.md)** — Step-by-step DigitalOcean Droplet deployment with Docker Compose & Caddy HTTPS
- **[PRODUCTION.md](PRODUCTION.md)** — Production security checklist, backups, monitoring, FERPA hygiene, and operations
- **[AGENTS.md](AGENTS.md)** — Engineering guidelines, architecture rules, and security invariants

---

## What's Included

- **Student flow** — `@ucsd.edu` Google Sign-In (plus dev-only TSN/PID + password fallback), course invitations, problem workspace with interactive SVG diagrams (truss, rigid body, and beam + V/M diagrams), answer panel with autosave, instant feedback, and a custom submit confirmation modal warning on unattempted/incomplete problems
- **Instructor dashboard** — Course & staff roles (`owner`, `instructor`, `ta`, `reader`), CSV paste/file roster import & sorting, assignment builder with per-type presets, gradebook & analytics (with status/override filters & sorting), student submission replay modal, per-student deadline/attempt accommodations, whole-assignment & per-question score overrides, attempt reset/reassign, and Canvas CSV export / gradebook merge sync
- **Problem engine** — Python ports of the MATLAB generators using NumPy/SciPy:
  - **Planar Trusses:** simple truss determinacy ($m = 2n - 3$), $\ge 30^\circ$ angle thresholds, outward pin/roller supports, `question_mode` `1` (Member Forces) and `2` (Zero-Force Members)
  - **2D Rigid Bodies:** continuous L/T/multi-segment bodies, 3 Rollers / Pin + Roller / Fixed Wall supports, global static equilibrium solver
  - **2D Beams:** Fixed Wall and Pin + Roller beams under point loads, couples, and rectangular/triangular distributed loads, `question_mode` `1` (Reactions), `2` (V/M Diagram MC), and `3` (Two-Part)
- **Backend** — FastAPI + SQLAlchemy 2.0 (Async) + PostgreSQL 16 + Alembic; follows SOLID architecture where `app/problems/` is decoupled from HTTP/DB and solutions are never sent to student routes
- **Frontend** — React 18 + TypeScript + Tailwind + TanStack Query; MSW mocks let the frontend run without the backend during development

---

## Prerequisites

- [Docker Desktop](https://www.docker.com/products/docker-desktop/)
- [Node.js / npm](https://nodejs.org/) (for local frontend commands, e.g. `npm --prefix frontend run test:run`) or [pnpm](https://pnpm.io/installation) (used by `Makefile` and Docker builds)

---

## Quick Start

See **[LOCAL.md](LOCAL.md)** for full local dev instructions, seed credentials, and testing commands.

```bash
# 1. Start Postgres, backend, and frontend
docker compose up -d --build

# 2. Apply Alembic migrations and seed demo data
docker compose exec backend .venv/bin/alembic upgrade head
docker compose exec backend .venv/bin/python -m app.scripts.seed
```

| Service  | URL                        |
| -------- | -------------------------- |
| Frontend | http://localhost:5173       |
| Backend  | http://localhost:8000       |
| API docs | http://localhost:8000/docs  |

Health check: `curl localhost:8000/api/v1/health` returns `{"status":"ok"}`.

---

## Frontend Architecture

Built with React 18, TypeScript, Vite, Tailwind CSS, React Router, and TanStack Query, typed against the shared OpenAPI contract (`packages/contract/src/index.ts`):

- `frontend/src/api/` — `apiFetch` client (`credentials: 'include'`) and TanStack Query hooks (`hooks.ts`)
- `frontend/src/context/` — Student (`SessionContext`) and staff (`InstructorContext`) session providers
- `frontend/src/student/` — Student `@ucsd.edu` Google Sign-In + dev fallback (`AuthPage.tsx`), dashboard, and course invitations
- `frontend/src/admin/` — Course management, CSV roster import & sorting, `AssignmentBuilder`, `GradesTab`, `StudentSubmissionModal`, `CanvasSyncModal` (`canvasMerge.ts`), and Canvas CSV export (`gradebookExport.ts`)
- `frontend/src/problems/` — Lazy-loaded SVG diagram renderers (`registry.ts` -> `truss/`, `rigid_body/`, `beam/`, `shared/`)
- `frontend/src/components/` & `routes/` — Shared problem workspace (`WorkspaceLayout.tsx`), status badges, and route guards
- `frontend/src/mocks/` — MSW mock handlers for standalone frontend dev (`VITE_MSW=true`) and Vitest

---

## Database Schema Overview

```mermaid
erDiagram
    INSTRUCTOR ||--o{ COURSE : owns
    INSTRUCTOR ||--o{ COURSE_INSTRUCTOR : joins
    COURSE ||--o{ COURSE_INSTRUCTOR : employs
    COURSE ||--o{ ROSTER_ENTRY : rosters
    COURSE ||--o{ ASSIGNMENT : contains
    STUDENT ||--o{ ROSTER_ENTRY : links
    STUDENT ||--o{ STUDENT_ASSIGNMENT : undertakes
    ASSIGNMENT ||--o{ ASSIGNMENT_PROBLEM : contains
    ASSIGNMENT ||--o{ ASSIGNMENT_TARGET : targets
    ROSTER_ENTRY ||--o{ ASSIGNMENT_TARGET : targeted_by
    ASSIGNMENT ||--o{ STUDENT_ASSIGNMENT : tracks
    STUDENT_ASSIGNMENT ||--o{ SUBMISSION : logs

    STUDENT {
        uuid id PK
        string pid UK "Student PID"
        string email UK "Verified @ucsd.edu email (nullable)"
        string google_sub UK "Google OIDC subject (nullable)"
        string first_name
        string last_name
        string password_hash "Argon2id hash (nullable for Google Auth)"
    }

    STUDENT_ASSIGNMENT {
        uuid id PK
        uuid student_id FK
        uuid assignment_id FK
        int seed
        jsonb draft_answers
        datetime started_at
        datetime submitted_at
        datetime finalized_at
        float final_score
        datetime due_at_override
        int extra_attempts
        float score_override
        jsonb problem_overrides
        string override_reason
    }
```

---

## Environment Variables

Docker Compose supplies sane defaults for local development — no `.env` file is required. For production, see [DEPLOY.md](DEPLOY.md) and [PRODUCTION.md](PRODUCTION.md):

| Variable                       | Default                                      | Notes                                                                    |
| ------------------------------ | -------------------------------------------- | ------------------------------------------------------------------------ |
| `POSTGRES_DB`                  | `statics`                                    |                                                                          |
| `POSTGRES_USER`                | `statics`                                    |                                                                          |
| `POSTGRES_PASSWORD`            | `secret`                                     | Change in production                                                     |
| `SECRET_KEY`                   | `dev-secret-change-in-production`            | **Required in production** (32+ bytes; app refuses default outside dev)  |
| `INSTRUCTOR_INVITE_CODE`       | `None`                                       | Required for instructor registration outside dev (or whenever set)       |
| `CORS_ORIGINS`                 | `None`                                       | JSON list of allowed frontend origins in production                      |
| `ENVIRONMENT`                  | `development`                                |                                                                          |
| `COOKIE_SECURE`                | `None` (`false` in dev, `true` in prod)      | Controls `Secure` flag on session cookies                                |
| `GOOGLE_CLIENT_ID`             | `None`                                       | Google OAuth 2.0 Web Client ID for `@ucsd.edu` student sign-in           |
| `GOOGLE_ALLOWED_DOMAIN`        | `ucsd.edu`                                   | Required `hd` / email domain for student Google sign-in                  |
| `ENABLE_STUDENT_PASSWORD_AUTH` | `None` (`true` in dev/test, `false` in prod) | Enables/disables student PID + password login/registration               |
