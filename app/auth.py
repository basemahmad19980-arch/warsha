# Login with JWT: short access token + refresh token in an HttpOnly cookie.
import uuid
from datetime import UTC, datetime, timedelta
from typing import Annotated

import jwt
from fastapi import APIRouter, Cookie, Depends, HTTPException, Response
from fastapi.security import OAuth2PasswordBearer, OAuth2PasswordRequestForm
from pwdlib import PasswordHash
from sqlalchemy import select

from app.config import settings
from app.db import DB, Cache
from app.limits import rate_limit
from app.models import User
from app.schemas import UserIn, UserOut

router = APIRouter(prefix="/api", tags=["auth"])
hasher = PasswordHash.recommended()  # Argon2
oauth2 = OAuth2PasswordBearer(tokenUrl="/api/auth/login")


def make_token(user_id, kind, lifetime):
    jti = uuid.uuid4().hex
    payload = {"sub": str(user_id), "type": kind, "jti": jti, "exp": datetime.now(UTC) + lifetime}
    return jwt.encode(payload, settings.jwt_secret, "HS256"), jti


def read_token(token, kind):
    try:
        payload = jwt.decode(token, settings.jwt_secret, ["HS256"])
    except jwt.PyJWTError:
        payload = {}
    if payload.get("type") != kind:
        raise HTTPException(401, "Invalid or expired token", headers={"WWW-Authenticate": "Bearer"})
    return payload


async def current_user(db: DB, token: str = Depends(oauth2)):
    user = await db.get(User, int(read_token(token, "access")["sub"]))
    if not user:
        raise HTTPException(401, "User not found")
    return user


async def owner_only(user: User = Depends(current_user)):
    if user.role != "owner":
        raise HTTPException(403, "Only the shop owner can do this")
    return user


CurrentUser = Annotated[User, Depends(current_user)]
Owner = Annotated[User, Depends(owner_only)]


async def give_tokens(user_id, response, cache):
    access, _ = make_token(user_id, "access", timedelta(minutes=settings.access_minutes))
    refresh, jti = make_token(user_id, "refresh", timedelta(days=settings.refresh_days))
    # Remember the refresh token id, so we can revoke it (logout / rotation)
    await cache.set(f"refresh:{jti}", user_id, ex=timedelta(days=settings.refresh_days))
    response.set_cookie("refresh", refresh, httponly=True, samesite="strict",
                        secure=settings.cookie_secure, path="/api/auth",
                        max_age=settings.refresh_days * 86400)
    return {"access_token": access, "token_type": "bearer"}


@router.post("/auth/login", dependencies=[Depends(rate_limit("login", 5, 60))])
async def login(response: Response, db: DB, cache: Cache,
                form: OAuth2PasswordRequestForm = Depends()):
    user = await db.scalar(select(User).where(User.email == form.username.lower()))
    if not user or not hasher.verify(form.password, user.password_hash):
        raise HTTPException(401, "Wrong email or password")
    return await give_tokens(user.id, response, cache)


@router.post("/auth/refresh")
async def refresh(response: Response, cache: Cache, refresh: str | None = Cookie(None)):
    payload = read_token(refresh or "", "refresh")
    # Each refresh token works only once (rotation)
    if not await cache.getdel(f"refresh:{payload['jti']}"):
        raise HTTPException(401, "Refresh token already used or revoked")
    return await give_tokens(payload["sub"], response, cache)


@router.post("/auth/logout", status_code=204)
async def logout(response: Response, cache: Cache, refresh: str | None = Cookie(None)):
    if refresh:
        try:
            await cache.delete(f"refresh:{read_token(refresh, 'refresh')['jti']}")
        except HTTPException:
            pass
    response.delete_cookie("refresh", path="/api/auth")


@router.get("/auth/me", response_model=UserOut)
async def me(user: CurrentUser):
    return user


@router.get("/users", response_model=list[UserOut])
async def list_users(user: CurrentUser, db: DB):
    return (await db.scalars(select(User).order_by(User.id))).all()


@router.post("/users", response_model=UserOut, status_code=201)
async def add_user(data: UserIn, owner: Owner, db: DB):
    if await db.scalar(select(User).where(User.email == data.email.lower())):
        raise HTTPException(409, "Email already registered")
    user = User(name=data.name, email=data.email.lower(), role=data.role,
                password_hash=hasher.hash(data.password))
    db.add(user)
    await db.commit()
    return user
