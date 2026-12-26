# Warsha · ورشة

The back office for a phone and laptop repair shop. Staff register devices and move them through the repair. The customer follows the repair live on their phone with a short code. An AI assistant (DeepSeek with tool calling) can search, create and update orders in Arabic or English.

Demo video: `demo/warsha_demo_1080p.mp4` (90 seconds).
Demo login: `owner@warsha.demo` / `warsha-demo`. All data is fictional.

## What it does

| Feature | How it works |
|---|---|
| Staff login | OAuth2 password flow. JWT access token (15 min). Refresh token in an HttpOnly cookie, rotated on every use and revocable through Redis. Passwords hashed with Argon2. |
| Roles | `owner` can delete orders, import CSV and add staff. `technician` can create and update orders. |
| Repair orders | Full CRUD. `PATCH` changes only the fields you send. Status rules: `received → diagnosing → (waiting_parts) → repairing → ready → delivered`. Anything else returns `409`. |
| Live customer tracking | Public page `/t/{code}`: masked phone, no prices. Status changes are pushed instantly with Server-Sent Events over Redis pub/sub. |
| SMS to customers | Queued in the database and "sent" in a `BackgroundTask` after the response. A real shop would plug an SMS or WhatsApp gateway in `orders.send_sms`. |
| CSV import | Good rows are saved. Bad rows come back with their line number and the reason, using the same Pydantic validation as the API. |
| AI assistant | DeepSeek calls tools (`search_orders`, `get_order`, `create_order`, `change_status`, `shop_stats`). The tools use the same functions as the API, so the AI cannot break the rules. |
| Rate limiting | Redis counters. Login: 5 per minute. Tracking: 30 per minute. AI: 20 per minute. Over the limit returns `429` with `Retry-After`. |
| Idempotency keys | Send `Idempotency-Key` on `POST /api/orders`. A retried request returns the first result instead of creating a duplicate order. |
| Caching | Dashboard numbers use cache-aside in Redis (60 s), deleted on every change. |
| Safe concurrent updates | `SELECT … FOR UPDATE` on status changes. A Redis lock makes sure only one worker adds the demo data. |
| Production details | Async SQLAlchemy 2.0, Alembic migrations, `pydantic-settings`, request id and timing middleware, security headers, `/health` and `/ready`, multi-stage Docker image running as a non-root user, GitHub Actions CI. |

## Run it

Docker is the easiest way, because it starts the API, PostgreSQL and Redis together:

```bash
cp .env.example .env          # then put your DEEPSEEK_API_KEY in .env
docker compose up -d --build
```

Then open:
- http://localhost:8000 for the dashboard;
- http://localhost:8000/docs for the API docs.

Without Docker (uses SQLite; you still need a Redis):

```bash
uv sync
docker run -d -p 6379:6379 redis:7-alpine
uv run alembic upgrade head
uv run fastapi dev app/main.py
```

## Tests

```bash
uv run pytest -q     # 18 tests, in-memory Redis, fake DeepSeek: no internet needed
uv run ruff check .
uv run python scripts/smoke_test.py http://localhost:8000   # end-to-end against a running server
```

## Project layout

```
app/
  main.py       app, lifespan (startup/shutdown), middleware, health checks
  config.py     settings from environment variables
  db.py         database engine + session, Redis client
  models.py     tables: users, customers, orders, events, sms
  schemas.py    Pydantic models for requests and responses
  auth.py       login, JWT, refresh rotation, roles, users
  orders.py     orders logic + routes, CSV import, stats cache
  track.py      public tracking + live updates (SSE)
  assistant.py  DeepSeek assistant with tool calling
  limits.py     rate limiting and idempotency keys
  seed.py       fictional demo data
static/         dashboard and tracking page (plain HTML/CSS/JS)
migrations/     Alembic
tests/          pytest
```

## Deploy

See [DEPLOY.md](DEPLOY.md).
