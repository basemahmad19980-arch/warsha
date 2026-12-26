# Rate limiting and idempotency keys, both stored in Redis.
import hashlib
import json

from fastapi import HTTPException, Request

from app.db import redis


def rate_limit(name, limit, seconds):
    # Use as: dependencies=[Depends(rate_limit("login", 5, 60))]
    async def check(request: Request):
        ip = request.headers.get("x-forwarded-for", request.client.host).split(",")[0]
        key = f"rate:{name}:{ip}"
        count = await redis.incr(key)
        if count == 1:
            await redis.expire(key, seconds)
        if count > limit:
            wait = max(await redis.ttl(key), 1)
            raise HTTPException(429, f"Too many requests, try again in {wait}s",
                                headers={"Retry-After": str(wait)})
    return check


# Idempotency: a retried POST with the same key returns the first result
# instead of creating a second order.
def fingerprint(body):
    return hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()


async def idem_start(key, body):
    saved = {"state": "busy", "hash": fingerprint(body)}
    if await redis.set(f"idem:{key}", json.dumps(saved), nx=True, ex=60):
        return None  # first time we see this key
    saved = json.loads(await redis.get(f"idem:{key}") or "{}")
    if saved.get("hash") != fingerprint(body):
        raise HTTPException(422, "Idempotency-Key was already used with a different body")
    if saved.get("state") == "busy":
        raise HTTPException(409, "The first request with this key is still running")
    return saved["response"]


async def idem_save(key, body, response):
    saved = {"state": "done", "hash": fingerprint(body), "response": response}
    await redis.set(f"idem:{key}", json.dumps(saved, default=str), ex=24 * 3600)


async def idem_cancel(key):
    await redis.delete(f"idem:{key}")
