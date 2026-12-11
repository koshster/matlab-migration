# Production Operations & Readiness Checklist

Everything you should verify and maintain while running the **Statics Platform** in production (separate from initial server setup in [DEPLOY.md](DEPLOY.md)).

---

## 1. Pre-Launch Security Checklist

- [ ] **`ENVIRONMENT=production`** is set (triggers strict startup checks).
- [ ] **`SECRET_KEY`** is a unique 32+ byte random string (`openssl rand -hex 32`); never use the dev default.
- [ ] **`COOKIE_SECURE=true`** and the site is served exclusively over HTTPS.
- [ ] **`INSTRUCTOR_INVITE_CODE`** is set to a strong secret and shared only with Prof. Marko / authorized TAs; rotate it after initial staff registration if you want to close self-registration.
- [ ] **`CORS_ORIGINS`** lists only your exact production origin(s), e.g. `["https://statics.yourdomain.com"]`.
- [ ] **Google Cloud Console:**
  - `GOOGLE_CLIENT_ID` is set in `.env.prod`.
  - Authorized JavaScript origins in Google Cloud Console include `https://statics.yourdomain.com` (and **not** `http://` production URLs).
  - `GOOGLE_ALLOWED_DOMAIN=ucsd.edu` is enforced on the backend.
  - `ENABLE_STUDENT_PASSWORD_AUTH=false` (once Google Auth is live).
- [ ] **Do not run `seed.py` or `seed_demo.py` in production** (demo accounts have well-known dev credentials).
- [ ] **Firewall:** Only ports `22` (SSH, key-only), `80`, and `443` are open; Postgres (`5432`) is never exposed publicly.

---

## 2. Database Backups & Restore Verification

Droplet snapshots protect the whole VM, **but you should also run daily logical Postgres dumps** so you can restore cleanly without rolling back the whole server.

### Automated Daily `pg_dump` Script

Create `/home/deploy/backup_db.sh`:

```bash
#!/usr/bin/env bash
set -euo pipefail

BACKUP_DIR="/home/deploy/backups"
mkdir -p "$BACKUP_DIR"
STAMP=$(date +%Y-%m-%d_%H%M)

cd /home/deploy/statics-platform
docker compose -f compose.prod.yml --env-file .env.prod exec -T postgres \
  pg_dump -U statics -d statics --format=custom \
  > "${BACKUP_DIR}/statics_${STAMP}.dump"

# Keep the last 14 days locally
find "$BACKUP_DIR" -name "statics_*.dump" -mtime +14 -delete
```

```bash
chmod +x /home/deploy/backup_db.sh
```

Add to crontab (`crontab -e`) to run daily at 03:15 UTC:

```cron
15 3 * * * /home/deploy/backup_db.sh >> /home/deploy/backups/backup.log 2>&1
```

- **Off-server copy:** Periodically `scp` backups to a secure encrypted drive / UCSD storage so a single Droplet failure cannot lose grade data.
- **Test a restore before the quarter starts** (or into a temporary database) to confirm dumps are non-empty and restorable:

```bash
docker compose -f compose.prod.yml exec -T postgres \
  pg_restore -U statics -d statics --clean --if-exists < /home/deploy/backups/statics_YYYY-MM-DD_HHMM.dump
```

---

## 3. Monitoring & Maintenance

- **External Uptime Check:** Set up a free monitor (e.g. UptimeRobot or BetterStack) hitting `https://statics.yourdomain.com/api/v1/health` every 5 minutes, alerting your email on downtime.
- **Disk Usage:** Check monthly that Docker build cache and logs aren't filling the disk:
  ```bash
  df -h
  docker image prune -f
  ```
- **OS & Container Updates:** Apply Ubuntu security updates (`unattended-upgrades` handles most; reboot if `/var/run/reboot-required` exists during low-traffic hours, e.g., mid-afternoon after a deadline, never 10 minutes before an assignment is due).

---

## 4. Quarter Rollout & Course Operations

1. **Course & Staff Setup:**
   - Prof. Marko creates the course (e.g. `MAE-008`, `Fall 2026`).
   - Add TAs (`ta` role) and graders (`reader` role) in **Course Settings -> Staff**.
   - Reminder: `ta`+ can grant deadline extensions, extra attempts, score overrides, and reset/reassign attempts; `reader` can view grades and problem replay without editing.
2. **Roster Import:**
   - Export the Canvas roster CSV and import PIDs, names, and `@ucsd.edu` emails before Week 1.
   - Students who join via `@ucsd.edu` Google login match `RosterEntry.email` automatically.
3. **Assignment Verification Before Publishing:**
   - Use **Save changes** then **Preview** on at least 2–3 seeds for every problem slot before clicking **Publish**.
   - Confirm `dueAt`, `hardDeadlineAt` (if `allowLate` is on), `maxAttempts`, and `revealSolutionsAfterClose`.
4. **Canvas Grade Sync:**
   - Use **Grades -> Canvas CSV Sync** (uploading your current Canvas gradebook export to fill in selected assignments, or exporting a standalone multi-assignment CSV) after deadlines pass or overrides are applied, and spot-check 2–3 rows in Canvas before posting.

---

## 5. FERPA & Student Data Hygiene

- Student PIDs, names, emails, and submission histories are **FERPA-protected educational records**:
  - Keep `.env.prod` and `~/backups/*.dump` readable only by `deploy` (`chmod 600` / `chmod 700`).
  - Never paste real student PIDs/emails into public issue trackers, screenshots, or third-party AI tools.
  - Never send student data over unencrypted HTTP.
  - At the end of the quarter (once grades are finalized in Canvas and retention window ends), archive an encrypted copy of the final Canvas CSV + DB dump per department policy and tear down or wipe the Droplet if no longer in use.

---

## 6. Incident Response Quick Reference

| Situation | Action |
| --------- | ------ |
| **Suspected `SECRET_KEY` leak** | Generate a new `SECRET_KEY` in `.env.prod` and restart `backend` (invalidates all active student & staff cookies immediately). |
| **Student locked out / wrong attempt** | Open the student in **Grades -> Student Submission Modal** to grant `extraAttempts` / `dueAtOverride`, or use **Reassign** to issue a fresh seed. |
| **Container won't start after deploy** | Check `docker compose -f compose.prod.yml logs --tail=100 backend`, verify `.env.prod`, and roll back with `git checkout <prev-sha> && docker compose ... up -d --build`. |
| **Accidental data deletion** | Stop writes (`docker compose stop backend`), restore the latest `pg_dump` from `/home/deploy/backups/`, then start `backend`. |
