# Deploying Warsha

You need three things running:
- the API (this Docker image);
- PostgreSQL;
- Redis.

Pick one option.

## Option A: free, no credit card (best for a portfolio link)

| Part | Service | Free plan |
|---|---|---|
| API | Render, web service from the Dockerfile | Sleeps after about 15 minutes idle. The first visit after that takes about 1 minute. |
| PostgreSQL | Neon | Free database that does not expire |
| Redis | Upstash | Free Redis, works with pub/sub |

Sign up to all three with your GitHub account.

1. **Push the code to GitHub.** `.env` is in `.gitignore`, so your keys stay out of the repository.
2. **Set up Neon:**
   - Create a project, then copy the connection string.
   - Change the start to `postgresql+asyncpg://`.
   - Replace `?sslmode=require` with `?ssl=require` (asyncpg uses `ssl`).

   It should end up like this:
   `postgresql+asyncpg://USER:PASSWORD@ep-xxxx.eu-central-1.aws.neon.tech/neondb?ssl=require`
3. **Set up Upstash:**
   - Create a Redis database.
   - Copy the `rediss://default:PASSWORD@HOST:6379` URL. It must start with `rediss`, with two s's, for TLS.
4. **Set up Render:**
   - Go to New → Blueprint and choose your repository. Render reads `render.yaml`.
   - Paste `DATABASE_URL`, `REDIS_URL` and `DEEPSEEK_API_KEY` when asked.
5. **Wait for the first deploy.** It runs `alembic upgrade head` and adds the demo data. Then open:
   - `https://warsha-xxxx.onrender.com` for the dashboard;
   - `https://warsha-xxxx.onrender.com/docs` for the API docs.
6. **Check it works:**
   ```bash
   uv run python scripts/smoke_test.py https://warsha-xxxx.onrender.com
   ```

## Option B: a small VPS (about $4–6 per month, always on, more professional)

Any Ubuntu server with 1 GB of RAM is enough.

```bash
# on the server
curl -fsSL https://get.docker.com | sh
git clone https://github.com/YOU/warsha.git && cd warsha
cp .env.example .env && nano .env      # set JWT_SECRET, DEEPSEEK_API_KEY, COOKIE_SECURE=true
docker compose up -d --build
```

For HTTPS, add Caddy in front:
1. Point a domain (or a free subdomain, e.g. from DuckDNS) at the server.
2. Run:
   ```bash
   docker run -d --name caddy --network host -v caddy:/data caddy:2 \
     caddy reverse-proxy --from warsha.example.com --to localhost:8000
   ```

Caddy gets and renews the certificate by itself.

## From Syria

- Render, Neon, Upstash and GitHub all have free plans that don't need a credit card. Check before you start that signup works from your location.
- For a VPS, the hard part is usually the payment method, not the server. Choose a provider you can actually pay.
- DeepSeek works from Syria. Keep the key only in environment variables, never in the code.

## Before you share the link

- Use a new `JWT_SECRET`. Render's `generateValue` creates one for you.
- Rotate your DeepSeek key if it was ever pasted somewhere public, and set a low spending limit on it.
- Keep `SEED_DEMO_DATA=true` for a public demo, so visitors can sign in with the demo account. For a real shop, set it to `false` and create the owner account yourself.
