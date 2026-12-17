# Deployment Guide (DigitalOcean Droplet)

This guide is written so anyone—even with little server experience—can deploy the **Statics Platform** from scratch onto a DigitalOcean server (~$18–$22/month) with automatic HTTPS and `@ucsd.edu` Google Sign-In.

---

## Who Should Own vs. Run the Deployment?

For a university course, the cleanest setup is to split **ownership/billing** from **technical maintenance**:

| Task | Recommended Owner | Why |
| :--- | :--- | :--- |
| **DigitalOcean account & credit card** | **Professor** | Billing and student data stay under the professor's/department's account. |
| **Domain name** (e.g. `ucsdstatics.com`) | **Professor** | Institutional continuity after TAs/developers graduate. |
| **Google Cloud Project** (for `@ucsd.edu` login) | **Professor** (or shared with Developer) | Keeps OAuth ownership under UCSD/faculty control. |
| **Server setup & code updates** | **Developer / TA** (via DigitalOcean Team invite) | In DigitalOcean, go to **Settings -> Team -> Invite** to add the developer so they can deploy updates without sharing passwords or billing. |

If the professor is doing the entire deployment themselves, follow Steps 1–8 below in order.

---

## Cost Estimate (2-Month Quarter)

- **Domain name:** ~$10–$15/year (one-time per year)
- **DigitalOcean Droplet (2 vCPU / 2 GB RAM):** $18/month
- **DigitalOcean Automated Backups:** ~$3.60/month
- **HTTPS Certificate (Let's Encrypt via Caddy):** $0 (automatic)
- **Google OAuth (`@ucsd.edu` sign-in):** $0
- **Total for 2 months:** **~$55** (including the domain)

---

## Step 1: Get a Domain Name

You need a real domain name (for example `ucsdstatics.com` or a subdomain like `statics.yourlab.org`) so students get a secure `https://` URL and `@ucsd.edu` Google Sign-In works.

1. Buy a domain from a registrar such as **Cloudflare Registrar**, **Porkbun**, or **Namecheap** (~$10–$15/year).
2. Keep the browser tab open—you will add one DNS record in **Step 3** once you have your server's IP address.

---

## Step 2: Create a Google OAuth Client ID (for `@ucsd.edu` Student Login)

Students sign in with their `@ucsd.edu` Google accounts (instructors and TAs use email + password).

1. Go to [Google Cloud Console](https://console.cloud.google.com/) and sign in (ideally with your `@ucsd.edu` Google account).
2. Click **Select a project -> New Project**, name it `statics-platform`, and click **Create**.
3. In the left menu, go to **APIs & Services -> OAuth consent screen** (or **Google Auth Platform -> Overview -> Get started**):
   - **App name:** `Statics Platform`
   - **User support email / Developer contact:** your `@ucsd.edu` email.
   - **Audience / User Type:**
     - Choose **Internal** if you are using a UCSD Google Workspace account and want Google to restrict login to `@ucsd.edu` on Google's side too.
     - Choose **External** if **Internal** is disabled on your account (our backend still strictly enforces `@ucsd.edu` on every login). If External is in *Testing* mode, click **Publish App** (basic `email`/`profile` scopes do not require Google review).
4. Go to **Clients** (or **Credentials -> Create Credentials -> OAuth client ID**):
   - **Application type:** `Web application`
   - **Name:** `Statics Platform Prod`
   - **Authorized JavaScript origins:** Click **Add URI** and enter your future domain with `https://` (no trailing slash), e.g.:
     `https://statics.yourdomain.com`
   - **Authorized redirect URIs:** Leave **empty**.
5. Click **Create** and copy the **Client ID** (it ends in `.apps.googleusercontent.com`). Save it in a notepad for Step 5. *(You do not need the Client Secret.)*

---

## Step 3: Create the DigitalOcean Server (Droplet) & Point DNS

1. Sign up / log in at [DigitalOcean](https://www.digitalocean.com/).
2. Click **Create -> Droplets**:
   - **Choose Region:** **San Francisco (`sfo3`)** (closest to UCSD).
   - **Choose an image:** **Ubuntu -> 24.04 (LTS) x64**.
   - **Choose Size:** **Basic -> Regular (Disk type: SSD) -> $18/mo (2 GB / 2 CPUs / 60 GB SSD)**.
   - **Backups:** Check **Enable Automated Backups** (~$3.60/mo).
   - **Authentication Method:**
     - *If your developer is helping:* the developer generates an SSH key on their own computer (`ssh-keygen -t ed25519`) and sends you **only their public key** (`~/.ssh/id_ed25519.pub`, never the private key) to paste into DigitalOcean's **Add SSH Key** box—or if you invited them to your DigitalOcean Team, they can add it in their own DigitalOcean profile.
     - *If you are doing it alone on Mac/Windows:* open Terminal/PowerShell on your computer, run `ssh-keygen -t ed25519` (press Enter through all prompts), then run `cat ~/.ssh/id_ed25519.pub` and paste that single line into DigitalOcean's **Add SSH Key** box.
3. Click **Create Droplet** and wait ~60 seconds. Copy the **IPv4 address** (e.g. `203.0.113.10`).
4. **Point your domain to the Droplet:**
   - Go back to your domain registrar's **DNS** settings.
   - Add an **`A` record**:
     - **Type:** `A`
     - **Name / Host:** `statics` (if using `statics.yourdomain.com`) or `@` (if using the root domain `yourdomain.com`)
     - **IPv4 / Value:** `203.0.113.10` (your Droplet's IP)
     - **TTL:** Auto / 300 seconds
   - Save. DNS usually updates within 2–5 minutes.

---

## Step 4: Connect to the Server & Install Docker

Open Terminal (Mac) or PowerShell (Windows) on your computer and connect as `root`:

```bash
ssh root@203.0.113.10
```
*(If asked `Are you sure you want to continue connecting?`, type `yes` and press Enter. Alternatively, in DigitalOcean click your Droplet -> **Access -> Launch Droplet Console** to open a terminal right in your browser.)*

Run the commands below **one block at a time**:

### 4a. Create a non-root `deploy` user
```bash
adduser --disabled-password --gecos "" deploy
usermod -aG sudo deploy
rsync --archive --chown=deploy:deploy ~/.ssh /home/deploy
```

### 4b. Turn on the firewall & automatic security updates
Only allow SSH (`22`), HTTP (`80`), and HTTPS (`443`). Postgres (`5432`) stays private.
```bash
ufw allow OpenSSH
ufw allow 80/tcp
ufw allow 443/tcp
ufw --force enable
ufw status

apt-get update && apt-get install -y unattended-upgrades git
dpkg-reconfigure -plow unattended-upgrades
```
*(If a purple screen pops up asking to enable automatic updates, press `Enter` on `<Yes>`.)*

### 4c. Install Docker
```bash
curl -fsSL https://get.docker.com | sh
usermod -aG docker deploy
```

### 4d. Switch to the `deploy` user
```bash
exit
ssh deploy@203.0.113.10
```
*(From now on, always connect as `deploy@203.0.113.10`, not `root`.)*

---

## Step 5: Download the Private Repo & Create `.env.prod`

Because the GitHub repository is **private**, create a **read-only Deploy Key** on the server so it can `git clone` and `git pull` without storing your personal GitHub password:

```bash
ssh-keygen -t ed25519 -f ~/.ssh/github_deploy -N ""
cat <<'EOF' >> ~/.ssh/config
Host github.com
    IdentityFile ~/.ssh/github_deploy
    IdentitiesOnly yes
EOF
chmod 600 ~/.ssh/config
cat ~/.ssh/github_deploy.pub
```

1. Copy the single line printed by `cat ~/.ssh/github_deploy.pub`.
2. On GitHub, open the repo -> **Settings -> Deploy keys -> Add deploy key**.
3. Give it a title (e.g. `DigitalOcean Prod`), paste the key, leave **Allow write access unchecked**, and click **Add key**.

Now clone the repository onto the server:

```bash
git clone git@github.com:koshster/matlab-migration.git ~/statics-platform
cd ~/statics-platform
```

Generate three random passwords/secrets (copy each line of output into a temporary note):

```bash
openssl rand -hex 32   # 1) SECRET_KEY
openssl rand -hex 16   # 2) POSTGRES_PASSWORD
openssl rand -hex 12   # 3) INSTRUCTOR_INVITE_CODE (save this to register prof/TA accounts)
```

Open a new `.env.prod` file in the `nano` text editor:

```bash
nano .env.prod
```

Paste the following, **replacing every placeholder** (`statics.yourdomain.com` in `CORS_ORIGINS`, your Google Client ID from Step 2, and the 3 secrets you just generated):

```dotenv
ENVIRONMENT=production
LOG_LEVEL=INFO

POSTGRES_DB=statics
POSTGRES_USER=statics
POSTGRES_PASSWORD=<paste-secret-2-here>

SECRET_KEY=<paste-secret-1-here>
INSTRUCTOR_INVITE_CODE=<paste-secret-3-here>

CORS_ORIGINS=["https://statics.yourdomain.com"]
COOKIE_SECURE=true

# Student Google Auth (@ucsd.edu)
GOOGLE_CLIENT_ID=<paste-your-client-id>.apps.googleusercontent.com
GOOGLE_ALLOWED_DOMAIN=ucsd.edu
ENABLE_STUDENT_PASSWORD_AUTH=false
```

Save and exit `nano`: press **`Ctrl + O`**, press **`Enter`**, then press **`Ctrl + X`**.

Restrict file permissions so only `deploy` can read `.env.prod`:

```bash
chmod 600 .env.prod
```

---

## Step 6: Create the Production Config Files

Copy-paste each of the three blocks below into your terminal (replace `statics.yourdomain.com` in `Caddyfile` and `compose.prod.yml` with your actual domain).

### 6a. `Caddyfile` (handles HTTPS automatically)
```bash
cat <<'EOF' > ~/statics-platform/Caddyfile
statics.yourdomain.com {
    encode gzip

    handle /api/* {
        reverse_proxy backend:8000
    }

    handle {
        reverse_proxy frontend:80
    }
}
EOF
```

### 6b. `nginx.prod.conf` (ensures page refreshes on `/student/login` or `/admin/login` work)
```bash
cat <<'EOF' > ~/statics-platform/nginx.prod.conf
server {
    listen 80;
    root /usr/share/nginx/html;
    index index.html;

    location / {
        try_files $uri $uri/ /index.html;
    }
}
EOF
```

### 6c. `compose.prod.yml`
```bash
cat <<'EOF' > ~/statics-platform/compose.prod.yml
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
      args:
        VITE_API_BASE_URL: https://statics.yourdomain.com
    restart: unless-stopped
    volumes:
      - ./nginx.prod.conf:/etc/nginx/conf.d/default.conf:ro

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
EOF
```

---

## Step 7: Start the App, Initialize the Database & Register

Build and launch all four containers (takes ~2–4 minutes the first time):

```bash
cd ~/statics-platform
docker compose -f compose.prod.yml --env-file .env.prod up -d --build
```

Create the database tables (Alembic migrations):

```bash
docker compose -f compose.prod.yml --env-file .env.prod exec backend .venv/bin/alembic upgrade head
```

Verify the server and HTTPS certificate are live:

```bash
curl -fsS https://statics.yourdomain.com/api/v1/health
# Expected output: {"status":"ok"}
```

Now open your web browser:
1. Go to `https://statics.yourdomain.com/admin/login` -> click **Register** -> create your instructor account using the `INSTRUCTOR_INVITE_CODE` you generated in Step 5.
2. Go to `https://statics.yourdomain.com/student/login` -> verify the **Sign in with Google (`@ucsd.edu`)** button appears and works with your `@ucsd.edu` account.
3. Follow **[PRODUCTION.md](PRODUCTION.md)** to set up daily automated database backups and uptime monitoring before students log in.

---

## Step 8: Deploying Future Updates & Troubleshooting

### Updating to a new version of the code
```bash
cd ~/statics-platform
git pull origin main
docker compose -f compose.prod.yml --env-file .env.prod up -d --build
docker compose -f compose.prod.yml --env-file .env.prod exec backend .venv/bin/alembic upgrade head
```

### Common Troubleshooting
- **Site doesn't load over `https://` yet:** Check that your DNS `A` record points to the Droplet IP (`nslookup statics.yourdomain.com`), then check Caddy logs:
  ```bash
  docker compose -f compose.prod.yml logs --tail=50 caddy
  ```
- **Google Sign-In button doesn't show or gives `origin_mismatch`:** Verify `GOOGLE_CLIENT_ID` in `.env.prod` and ensure `https://statics.yourdomain.com` (exact `https://`, no trailing `/`) is listed under **Authorized JavaScript origins** in Google Cloud Console.
- **API errors / 502 Bad Gateway:** Check backend logs:
  ```bash
  docker compose -f compose.prod.yml logs --tail=100 backend
  ```
