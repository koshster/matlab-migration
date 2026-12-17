# Local Development Guide

How to run and test the **Statics Platform** on your own computer.

---

## 1. Quick Start with Docker (Easiest)

Make sure [Docker Desktop](https://www.docker.com/products/docker-desktop/) is installed and running, then open a terminal in the project folder (`matlab-migration/`):

```bash
# 1. Start Postgres, backend, and frontend (rebuilds if needed)
docker compose up -d --build

# 2. Set up the database tables
docker compose exec backend .venv/bin/alembic upgrade head

# 3. Load sample course, assignment, and login accounts
docker compose exec backend .venv/bin/python -m app.scripts.seed
```

*(Want a richer demo dataset with multiple courses and sample submissions? Run `python -m app.scripts.seed_demo` instead of `seed`.)*

Open in your browser:
- **Student Portal:** `http://localhost:5173/student/login` (`demo001` / `demo1234`)
- **Instructor Portal:** `http://localhost:5173/admin/login` (`marko@university.edu` / `statics2026`)
- **Backend API Docs:** `http://localhost:8000/docs`

### Stopping or Resetting Docker

```bash
# Stop containers (keeps your local database data)
docker compose down

# Stop containers AND wipe the local database for a fresh start
docker compose down -v
```

> **Tip:** If Python packages in `backend/pyproject.toml` changed (for example after pulling updates), refresh the container's Python environment with:
> `docker compose up -d --build --renew-anon-volumes backend`

---

## 2. Testing Student Google Sign-In Locally (Optional)

1. In [Google Cloud Console](https://console.cloud.google.com/), create an **OAuth 2.0 Client ID (Web application)** and add `http://localhost:5173` under **Authorized JavaScript origins**.
2. Add your Client ID to the root `.env` file:
   ```dotenv
   GOOGLE_CLIENT_ID=your-client-id.apps.googleusercontent.com
   GOOGLE_ALLOWED_DOMAIN=ucsd.edu
   ENABLE_STUDENT_PASSWORD_AUTH=true
   ```
3. Recreate the backend container so it reads `.env`:
   ```bash
   docker compose up -d --force-recreate backend
   ```

---

## 3. For Developers: Running Without Docker

### Backend (from `backend/`)
```powershell
cd backend
uv sync --all-extras
.\.venv\Scripts\uvicorn.exe app.main:app --host 0.0.0.0 --port 8000 --reload
```

### Frontend (from repo root)
```powershell
npm --prefix frontend install
npm --prefix frontend run dev
```
*(To run the frontend standalone with mock API data and no backend, set `VITE_MSW=true` in `frontend/.env.local`.)*

---

## 4. Tests, Linters & Type Checking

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
