# Deploying to a DigitalOcean Droplet

This guide walks through deploying the **Statics Platform** (`postgres`, `backend`, `frontend`, and `caddy` for automatic HTTPS) on a single DigitalOcean Droplet using Docker Compose.

Putting `frontend` and `/api/*` behind **Caddy on the same domain** ensures automatic Let's Encrypt TLS and avoids third-party cookie issues with `httpOnly`, `SameSite=Lax` session cookies.

---

## 1. Create the DigitalOcean Droplet

1. Log in to DigitalOcean and click **Create -> Droplets**.
2. **Region:** Choose **San Francisco (`sfo3`)** (lowest latency to UCSD).
3. **Image:** **Ubuntu 24.04 (LTS) x64**.
4. **Size:** Basic -> Regular -> **$18/mo (2 vCPU / 2 GB RAM / 60 GB SSD)** (or **$12/mo** 1 vCPU / 2 GB RAM).
5. **Backups:** Enable **Automated Backups** (~$3.60/mo).
6. **Authentication:** Add your **SSH public key** (disable password SSH login).
7. Note your Droplet's public IPv4 address (e.g. `203.0.113.10`).

---

## 2. Configure DNS

In your domain registrar (Cloudflare, Namecheap, Porkbun, etc.):
- Add an **`A` record** for your subdomain (e.g. `statics` -> `203.0.113.10`) so `statics.yourdomain.com` resolves to the Droplet IP.
- Wait 1–5 minutes and verify with `nslookup statics.yourdomain.com`.

---

## 3. Initial Server Setup & Hardening

SSH into your Droplet:

```bash
ssh root@203.0.113.10
```

Create a non-root deploy user (`deploy`) with sudo & SSH access:

```bash
adduser --disabled-password --gecos "" deploy
usermod -aG sudo deploy
rsync --archive --chown=deploy:deploy ~/.ssh /home/deploy
```

Configure the firewall (`ufw`) and automatic security updates:

```bash
ufw allow OpenSSH
ufw allow 80/tcp
ufw allow 443/tcp
ufw enable
ufw status

apt-get update && apt-get install -y unattended-upgrades git
dpkg-reconfigure -plow unattended-upgrades
```

Install Docker Engine and Docker Compose plugin:

```bash
curl -fsSL https://get.docker.com | sh
usermod -aG docker deploy
```

Reconnect as `deploy`:

```bash
exit
ssh deploy@203.0.113.10
```

---

## 4. Clone the Repository & Configure Environment

```bash
git clone <your-repo-url> ~/statics-platform
cd ~/statics-platform
```

Generate strong secrets locally on the server:

```bash
openssl rand -hex 32   # use for SECRET_KEY
openssl rand -hex 16   # use for POSTGRES_PASSWORD
openssl rand -hex 12   # use for INSTRUCTOR_INVITE_CODE
```

Create `.env.prod` (never commit this file):

```dotenv
ENVIRONMENT=production
LOG_LEVEL=INFO

POSTGRES_DB=statics
POSTGRES_USER=statics
POSTGRES_PASSWORD=<generated-postgres-password>

SECRET_KEY=<generated-64-char-secret-key>
INSTRUCTOR_INVITE_CODE=<generated-invite-code>

CORS_ORIGINS=["https://statics.yourdomain.com"]
COOKIE_SECURE=true

# Student Google Auth (@ucsd.edu)
GOOGLE_CLIENT_ID=<your-google-oauth-client-id>.apps.googleusercontent.com
GOOGLE_ALLOWED_DOMAIN=ucsd.edu
ENABLE_STUDENT_PASSWORD_AUTH=false
```

Lock down permissions on `.env.prod`:

```bash
chmod 600 .env.prod
```

---

## 5. Production Compose & Reverse Proxy (`Caddyfile`)

Create `Caddyfile` in `~/statics-platform/Caddyfile`:

```caddyfile
statics.yourdomain.com {
    encode gzip

    handle /api/* {
        reverse_proxy backend:8000
    }

    handle {
        reverse_proxy frontend:80
    }
}
```

Create `compose.prod.yml` in `~/statics-platform/compose.prod.yml`:

```yaml
services:
  postgres:
    image: postgres:16
    restart: unless-stopped
    env_file: .env.prod
    volumes:
      - postgres_prod_data:/var/lib/postgresql/data
    healthcheck:
      test: ["CMD-SHELL", "pg_isready -U ${POSTGRES_USER:-statics} -d ${POSTGRES_DB:-statics}"]
      interval: 5s
      timeout: 5s
      retries: 5

  backend:
    build:
      context: ./backend
      target: prod
    restart: unless-stopped
    depends_on:
      postgres:
        condition: service_healthy
    env_file: .env.prod
    environment:
      DATABASE_URL: postgresql+asyncpg://${POSTGRES_USER:-statics}:${POSTGRES_PASSWORD}@postgres/${POSTGRES_DB:-statics}
    volumes:
      - ./packages:/packages:ro

  frontend:
    build:
      context: .
      dockerfile: ./frontend/Dockerfile
      target: prod
    restart: unless-stopped

  caddy:
    image: caddy:2-alpine
    restart: unless-stopped
    depends_on:
      - backend
      - frontend
    ports:
      - "80:80"
      - "443:443"
    volumes:
      - ./Caddyfile:/etc/caddy/Caddyfile:ro
      - caddy_data:/data
      - caddy_config:/config

volumes:
  postgres_prod_data:
  caddy_data:
  caddy_config:
```

> Notice that `postgres` and `backend` do **not** publish ports to the host—only `caddy` listens on `80` and `443`.

---

## 6. First Boot & Database Migration

Build and start all containers:

```bash
docker compose -f compose.prod.yml --env-file .env.prod up -d --build
```

Run Alembic migrations:

```bash
docker compose -f compose.prod.yml --env-file .env.prod exec backend .venv/bin/alembic upgrade head
```

Verify the API and HTTPS certificate:

```bash
curl -fsS https://statics.yourdomain.com/api/v1/health
# Expected: {"status":"ok"}
```

Visit `https://statics.yourdomain.com/admin/login` and register Prof. Marko's instructor account using `INSTRUCTOR_INVITE_CODE`.

---

## 7. Deploying Updates Later

Whenever you merge new changes to `main`:

```bash
cd ~/statics-platform
git pull origin main
docker compose -f compose.prod.yml --env-file .env.prod up -d --build
docker compose -f compose.prod.yml --env-file .env.prod exec backend .venv/bin/alembic upgrade head
```

Check logs if anything looks off:

```bash
docker compose -f compose.prod.yml logs -f --tail=100 backend caddy
```
