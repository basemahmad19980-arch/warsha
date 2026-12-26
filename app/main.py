import logging
import time
import uuid
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text

from app import assistant, auth, orders, track
from app.config import settings
from app.db import DB, Cache, SessionLocal, engine, redis
from app.seed import seed

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("warsha")
STATIC = Path(__file__).parent.parent / "static"


@asynccontextmanager
async def lifespan(app):
    # On startup: check Redis and add demo data the first time
    await redis.ping()
    # Several workers start at once: a Redis lock lets only one of them add the demo data
    if settings.seed_demo_data and await redis.set("seed-lock", 1, nx=True, ex=30):
        async with SessionLocal() as db:
            if await seed(db):
                log.info("Demo data added. Login: owner@warsha.demo / warsha-demo")
    yield
    # On shutdown: close connections
    await redis.aclose()
    await engine.dispose()


app = FastAPI(title="Warsha API", version="1.0.0", lifespan=lifespan,
              description="Repair-shop backend: orders, live customer tracking, "
                          "CSV import and an AI assistant with tool calling.")
for module in (auth, orders, track, assistant):
    app.include_router(module.router)
app.mount("/static", StaticFiles(directory=STATIC), name="static")


@app.middleware("http")
async def request_log(request: Request, call_next):
    # Request id + timing + basic security headers on every response
    request_id = request.headers.get("x-request-id") or uuid.uuid4().hex[:12]
    start = time.perf_counter()
    response = await call_next(request)
    ms = (time.perf_counter() - start) * 1000
    response.headers.update({
        "X-Request-ID": request_id, "X-Response-Time": f"{ms:.0f}ms",
        "X-Content-Type-Options": "nosniff", "X-Frame-Options": "SAMEORIGIN",
        "Referrer-Policy": "same-origin",
    })
    if not request.url.path.startswith("/static"):
        log.info("%s %s %s %.0fms id=%s", request.method, request.url.path,
                 response.status_code, ms, request_id)
    return response


@app.exception_handler(Exception)
async def server_error(request: Request, exc: Exception):
    log.exception("Unexpected error")
    return JSONResponse({"detail": "Something went wrong on our side"}, status_code=500)


@app.get("/health", tags=["health"])
async def health():
    return {"status": "ok"}


@app.get("/ready", tags=["health"])
async def ready(db: DB, cache: Cache):
    # Used by Docker / the host to know we can serve traffic
    try:
        await db.execute(text("SELECT 1"))
        await cache.ping()
    except Exception as e:
        return JSONResponse({"status": "not ready", "error": str(e)}, status_code=503)
    return {"status": "ready"}


@app.get("/", include_in_schema=False)
async def dashboard():
    return FileResponse(STATIC / "index.html")


@app.get("/t/{code}", include_in_schema=False)
async def tracking_page(code: str):
    return FileResponse(STATIC / "track.html")
