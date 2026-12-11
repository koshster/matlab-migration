# Local Development Guide

How to run, seed, test, and lint the **Statics Platform** locally.

---

## Option A: Docker Compose (Recommended Full Stack)

Starts **PostgreSQL 16**, **FastAPI** (`http://localhost:8000`), and **Vite** (`http://localhost:5173`) with hot-reload:

```bash
# 1. Start containers (add --renew-anon-volumes backend if Python dependencies in pyproject.toml changed)
docker compose up -d --build --renew-anon-volumes backend
docker compose up -d --build

# 2. Apply database migrations
docker compose exec backend .venv/bin/alembic upgrade head

# 3. Seed demo data (choose one)
docker compose exec backend .venv/bin/python -m app.scripts.seed
# OR richer multi-course/submission demo dataset:
docker compose exec backend .venv/bin/python -m app.scripts.seed_demo
```

Stop containers (preserving database volume):

```bash
docker compose down
```

Wipe containers **and** database volume for a clean slate:

```bash
docker compose down -v
```

---

## Option B: Running Locally Without Docker (Fast Iteration)

If you want to run tests/linters or the backend directly on your host:

### Backend (from `backend/`)

```powershell
cd backend
uv sync --all-extras
.\.venv\Scripts\uvicorn.exe app.main:app --host 0.0.0.0 --port 8000 --reload
```

*(Requires a running Postgres instance or `DATABASE_URL` in `.env`.)*

### Frontend (from repo root)

```powershell
npm --prefix frontend install
npm --prefix frontend run dev
```

Frontend runs at `http://localhost:5173`. To run the frontend completely standalone with MSW mock API responses (no backend required), set `VITE_MSW=true` in `frontend/.env.local`.

---

## Default Seed Credentials

Created by `app.scripts.seed`:

- **Instructor Portal:** `http://localhost:5173/admin/login`
  - Email: `marko@university.edu`
  - Password: `statics2026`
- **Student Portal (dev password login):** `http://localhost:5173/student/login`
  - PID: `demo001`
  - Password: `demo1234`

---

## Testing Student Google Auth Locally

1. In Google Cloud Console, create an **OAuth 2.0 Client ID (Web application)** and add `http://localhost:5173` under **Authorized JavaScript origins**.
2. Set `GOOGLE_CLIENT_ID=<your-client-id>.apps.googleusercontent.com` in `.env` (and pass it to `backend` in `docker-compose.yml` or your local shell).
3. Keep `ENABLE_STUDENT_PASSWORD_AUTH=true` in `.env` if you also want the PID + password fallback during local testing.

---

## Tests, Linters & Type Checking

### Backend (from `backend/`)

```powershell
.\.venv\Scripts\ruff.exe check app/ tests/
.\.venv\Scripts\ruff.exe format --check app/ tests/
.\.venv\Scripts\mypy.exe --strict app/
.\.venv\Scripts\pytest.exe tests -q
```

### Frontend (from repo root)

```powershell
npm --prefix frontend run typecheck
npm --prefix frontend run lint
npm --prefix frontend run test:run
npm --prefix frontend run build
```

### Regenerating OpenAPI TypeScript Types

After editing `packages/contract/openapi.yaml`:

```powershell
npx --yes openapi-typescript packages/contract/openapi.yaml -o packages/contract/src/index.ts
```
