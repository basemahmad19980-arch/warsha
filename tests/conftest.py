import asyncio
import os

os.environ.update(DATABASE_URL="sqlite+aiosqlite:///./test.db", SEED_DEMO_DATA="true",
                  DEEPSEEK_API_KEY="test-key", JWT_SECRET="test-secret-that-is-long-enough-for-hs256")

import fakeredis
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import create_async_engine

import app.db

app.db.redis = fakeredis.FakeAsyncRedis(decode_responses=True)  # Redis in memory for tests

from app.db import Base
from app.main import app as fastapi_app


async def fresh_tables():
    engine = create_async_engine(os.environ["DATABASE_URL"])
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)
    await engine.dispose()


@pytest.fixture(scope="session")
def client():
    asyncio.run(fresh_tables())
    with TestClient(fastapi_app) as c:  # runs the lifespan, which adds the demo data
        yield c
    os.remove("test.db")


@pytest.fixture(autouse=True)
def reset_rate_limits(client):
    client.portal.call(app.db.redis.flushdb)


def login(client, email="owner@warsha.demo", password="warsha-demo"):
    r = client.post("/api/auth/login", data={"username": email, "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


@pytest.fixture
def owner(client):
    return login(client)


@pytest.fixture
def tech(client):
    return login(client, "rami@warsha.demo")


NEW_ORDER = {"customer_name": "Test Person", "phone": "0999111222", "device": "Nokia 3310",
             "issue": "Will not turn on", "price": 50000}
