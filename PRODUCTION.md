# Production Guide & Course Operations

A plain-English checklist for keeping the **Statics Platform** safe, backed up, and running smoothly once deployed (see [DEPLOY.md](DEPLOY.md) for initial server setup).

---

## 1. Before Students Log In (5-Minute Check)

- [ ] **HTTPS works:** Opening `https://statics.yourdomain.com` shows a padlock in the browser address bar (never `http://`).
- [ ] **Google Sign-In works:** Opening `https://statics.yourdomain.com/student/login` shows the **Sign in with Google (`@ucsd.edu`)** button and **no** password form (`ENABLE_STUDENT_PASSWORD_AUTH=false` in `.env.prod`).
- [ ] **Instructor account created:** You registered your account at `https://statics.yourdomain.com/admin/login` using `INSTRUCTOR_INVITE_CODE`.
- [ ] **No demo data in production:** Do **not** run `seed.py` or `seed_demo.py` on the live server (they create test accounts with public dev passwords).
- [ ] **Automated Backups enabled:** In DigitalOcean, confirm Droplet **Backups** are turned ON.

---

## 2. Daily Database Backups (Protect Student Grades)

DigitalOcean backs up the whole server weekly, **but you should also save a daily copy of the grades database**. Run these commands once as `deploy` on your server:

```bash
cat <<'EOF' > /home/deploy/backup_db.sh
#!/usr/bin/env bash
set -euo pipefail

BACKUP_DIR="/home/deploy/backups"
mkdir -p "$BACKUP_DIR"
STAMP=$(date +%Y-%m-%d_%H%M)

cd /home/deploy/statics-platform
docker compose -f compose.prod.yml --env-file .env.prod exec -T postgres \
  pg_dump -U statics -d statics --format=custom \
  > "${BACKUP_DIR}/statics_${STAMP}.dump"

# Keep the last 14 days of backups
find "$BACKUP_DIR" -name "statics_*.dump" -mtime +14 -delete
EOF

chmod +x /home/deploy/backup_db.sh
```

Test that it works right now:

```bash
/home/deploy/backup_db.sh
ls -lh /home/deploy/backups
```

Schedule it to run automatically every night at 3:15 AM UTC:

```bash
(crontab -l 2>/dev/null; echo "15 3 * * * /home/deploy/backup_db.sh >> /home/deploy/backups/backup.log 2>&1") | crontab -
```

*(Tip: Every few weeks, download a copy to your own encrypted laptop with `scp deploy@203.0.113.10:~/backups/statics_*.dump .` so a server failure can never lose grades.)*

---

## 3. Free Uptime Alerts (Know Immediately If the Site Goes Down)

1. Sign up for a free account at [UptimeRobot](https://uptimerobot.com/) or [BetterStack](https://betterstack.com/).
2. Create an **HTTP(S)** monitor for:
   `https://statics.yourdomain.com/api/v1/health`
3. Set it to check every **5 minutes** and email you if it stops responding.

---

## 4. Running Your Course Each Quarter

1. **Create the course & add TAs/Graders:**
   - Log in at `/admin/login`, create your course (e.g. `MAE 008`, `Fall 2026`).
   - Open **Staff** to invite TAs (`ta` role) and graders (`reader` role) after they register.
   - *Permissions:* **Reader** can view grades and inspect student solutions; **TA** can also grant deadline extensions, extra attempts, score overrides, and reassign attempts; **Instructor / Owner** can edit/publish/delete assignments.
2. **Import your Canvas roster:**
   - Export your roster/gradebook CSV from Canvas.
   - Go to **Roster -> Add students**, click **Upload CSV file** (or paste), and import. Both 9-digit **TSNs** and legacy **PIDs** (`A...`) work automatically.
   - Students who sign in with their `@ucsd.edu` Google account are matched by email and enrolled automatically.
3. **Create & preview assignments:**
   - Build assignments in the **Assignments** tab, click **Save**, and click **Preview** on a few seeds before clicking **Publish**.
4. **Help students & sync grades back to Canvas:**
   - In **Grades**, click any student's name to view their exact generated diagrams, answers, and attempt history, or to grant a deadline extension, extra attempts, whole-assignment score override, or per-question score override.
   - Click **Canvas CSV Sync**, upload your latest Canvas gradebook CSV, check the assignments you want to fill in, and download the updated CSV to upload straight into Canvas (**Grades -> Actions -> Import**).

---

## 5. Student Privacy (FERPA)

Student IDs (TSN/PID), names, emails, and grades are FERPA-protected educational records:
- Never share `.env.prod` or database backup files (`~/backups/*.dump`).
- Never paste real student names, IDs, or emails into public issue trackers or external AI chats.
- At the end of the quarter (once final grades are posted in Canvas), download a final CSV/backup for your records and archive or wipe the Droplet if no longer needed.

---

## 6. Quick Fixes ("What Do I Do If...")

| Situation | What to do |
| :--- | :--- |
| **A student needs an extension or extra attempts** | Open **Grades**, click the student's name, set **Due date extension** or **Extra attempts**, and click **Save overrides**. |
| **A student wants to redo an assignment with fresh numbers** | Open **Grades** and click **Reassign** on that student's row. |
| **You need to give partial credit on one question** | Open **Grades**, click the student's name, enter the score under **Question score override**, and click **Apply**. |
| **The website shows an error or won't load** | SSH in as `deploy` (`ssh deploy@203.0.113.10`), `cd ~/statics-platform`, and run `docker compose -f compose.prod.yml logs --tail=100 backend caddy` to see the error. |
| **You suspect a password or `SECRET_KEY` was leaked** | Generate a new `SECRET_KEY` in `.env.prod` (`openssl rand -hex 32`) and restart the backend (`docker compose -f compose.prod.yml --env-file .env.prod up -d backend`) to log everyone out immediately. |
