# Repair orders: the main part of the API.
# The plain functions at the top are also used by the AI assistant (assistant.py),
# so the rules live in one place.
import csv
import io
import json
import logging
import secrets
from datetime import UTC, datetime

from fastapi import APIRouter, BackgroundTasks, Header, HTTPException, Query, UploadFile
from fastapi.encoders import jsonable_encoder
from pydantic import ValidationError
from sqlalchemy import func, or_, select
from sqlalchemy.orm import selectinload

from app import limits
from app.auth import CurrentUser, Owner
from app.db import DB, Cache, SessionLocal
from app.models import NEXT_STATUS, Customer, Event, Order, Sms, Status, User
from app.schemas import OrderIn, OrderList, OrderOut, OrderPatch, StatusIn

router = APIRouter(prefix="/api", tags=["orders"])
log = logging.getLogger("warsha")

LOAD_ALL = [selectinload(Order.customer), selectinload(Order.technician), selectinload(Order.events)]
SMS_TEXT = {
    "received": "Hello {name}, we received your {device}. Track it with code {code}",
    "waiting_parts": "Hi {name}, we are waiting for a part for your {device} ({code})",
    "ready": "Good news {name}! Your {device} is ready for pickup ({code})",
}


def new_code():
    # No 0/O/1/I so it is easy to read over the phone
    return "WR-" + "".join(secrets.choice("ABCDEFGHJKLMNPQRSTUVWXYZ23456789") for _ in range(5))


async def find_order(db, code, lock=False):
    query = select(Order).where(Order.code == code.upper()).options(*LOAD_ALL)
    if lock:
        query = query.with_for_update()  # two people can't change the same order at once
    order = await db.scalar(query)
    if not order:
        raise HTTPException(404, f"Order {code} not found")
    return order


async def check_technician(db, technician_id):
    if technician_id and not await db.get(User, technician_id):
        raise HTTPException(422, f"Technician {technician_id} does not exist")


def add_sms(db, order, customer):
    if order.status in SMS_TEXT:
        text = SMS_TEXT[order.status].format(name=customer.name.split()[0], device=order.device,
                                             code=order.code)
        db.add(Sms(order=order, phone=customer.phone, text=text))


async def create_order(db, cache, data: OrderIn):
    await check_technician(db, data.technician_id)
    customer = await db.scalar(select(Customer).where(Customer.phone == data.phone))
    if not customer:
        customer = Customer(name=data.customer_name, phone=data.phone)
    order = Order(code=new_code(), customer=customer, device=data.device, issue=data.issue,
                  price=data.price, technician_id=data.technician_id, status="received")
    order.events.append(Event(status="received", note="Device received at the shop"))
    db.add(order)
    add_sms(db, order, customer)
    await db.commit()
    await cache.delete("stats")
    return await find_order(db, order.code)


async def change_status(db, cache, code, status, note=""):
    order = await find_order(db, code, lock=True)
    if status not in NEXT_STATUS[order.status]:
        allowed = ", ".join(NEXT_STATUS[order.status]) or "nothing, the order is closed"
        raise HTTPException(409, f"Can't move {order.code} from {order.status} to {status}. "
                                 f"Next allowed: {allowed}")
    order.status = status
    order.events.append(Event(status=status, note=note))
    add_sms(db, order, order.customer)
    await db.commit()
    await cache.delete("stats")
    # Every open tracking page of this order gets the update instantly (see track.py)
    await cache.publish(f"order:{order.code}", json.dumps({"status": status, "note": note}))
    return await find_order(db, code)


async def search_orders(db, status=None, q=None, technician_id=None, limit=20, cursor=None):
    query = (select(Order).join(Order.customer).options(*LOAD_ALL)
             .order_by(Order.id.desc()).limit(limit + 1))
    if status:
        query = query.where(Order.status == status)
    if technician_id:
        query = query.where(Order.technician_id == technician_id)
    if q:
        like = f"%{q.strip()}%"
        query = query.where(or_(Order.code.ilike(like), Order.device.ilike(like),
                                Customer.name.ilike(like), Customer.phone.ilike(like)))
    if cursor:
        query = query.where(Order.id < cursor)  # cursor pagination: continue after the last id
    orders = (await db.scalars(query)).all()
    next_cursor = orders[limit - 1].id if len(orders) > limit else None
    return orders[:limit], next_cursor


async def shop_stats(db, cache):
    # Cache-aside: answer from Redis if we can, otherwise compute and keep it for 60 s
    if cached := await cache.get("stats"):
        return json.loads(cached)
    counts = dict((await db.execute(select(Order.status, func.count()).group_by(Order.status))).all())
    by_status = {s.value: counts.get(s.value, 0) for s in Status}
    today = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    delivered = select(Event.order_id).where(Event.status == "delivered")
    stats = {
        "open_orders": sum(by_status.values()) - by_status["delivered"] - by_status["cancelled"],
        "ready_for_pickup": by_status["ready"],
        "delivered_today": await db.scalar(
            select(func.count()).select_from(delivered.where(Event.created_at >= today).subquery())),
        "revenue_this_month": await db.scalar(
            select(func.coalesce(func.sum(Order.price), 0))
            .where(Order.id.in_(delivered.where(Event.created_at >= today.replace(day=1))))),
        "by_status": by_status,
    }
    await cache.set("stats", json.dumps(stats), ex=60)
    return stats


async def send_sms(code):
    # Runs after the response is sent (BackgroundTasks).
    # A real shop would call an SMS / WhatsApp gateway here.
    async with SessionLocal() as db:
        sms = await db.scalar(select(Sms).join(Order).where(Order.code == code)
                              .order_by(Sms.id.desc()).limit(1))
        if sms:
            log.info("SMS to %s: %s", sms.phone, sms.text)


# ---------------- routes ----------------

@router.get("/orders", response_model=OrderList)
async def list_orders(user: CurrentUser, db: DB, status: Status | None = None,
                      q: str | None = Query(None, max_length=50), technician_id: int | None = None,
                      limit: int = Query(20, ge=1, le=100), cursor: int | None = None):
    items, next_cursor = await search_orders(db, status, q, technician_id, limit, cursor)
    return {"items": items, "next_cursor": next_cursor}


@router.post("/orders", response_model=OrderOut, status_code=201)
async def add_order(data: OrderIn, user: CurrentUser, db: DB, cache: Cache, tasks: BackgroundTasks,
                    idempotency_key: str | None = Header(None, max_length=100)):
    key = f"{user.id}:{idempotency_key}"
    body = data.model_dump()
    if idempotency_key and (saved := await limits.idem_start(key, body)):
        return saved  # same request retried: return the first answer
    try:
        order = await create_order(db, cache, data)
    except Exception:
        if idempotency_key:
            await limits.idem_cancel(key)
        raise
    result = jsonable_encoder(OrderOut.model_validate(order, from_attributes=True))
    if idempotency_key:
        await limits.idem_save(key, body, result)
    tasks.add_task(send_sms, order.code)
    return result


@router.get("/orders/{code}", response_model=OrderOut)
async def get_order(code: str, user: CurrentUser, db: DB):
    return await find_order(db, code)


@router.patch("/orders/{code}", response_model=OrderOut)
async def edit_order(code: str, data: OrderPatch, user: CurrentUser, db: DB, cache: Cache):
    order = await find_order(db, code)
    changes = data.model_dump(exclude_unset=True)  # only fields the client sent
    await check_technician(db, changes.get("technician_id"))
    for field, value in changes.items():
        setattr(order, field, value)
    await db.commit()
    await cache.delete("stats")
    return await find_order(db, code)


@router.post("/orders/{code}/status", response_model=OrderOut)
async def set_status(code: str, data: StatusIn, user: CurrentUser, db: DB, cache: Cache,
                     tasks: BackgroundTasks):
    order = await change_status(db, cache, code, data.status, data.note)
    tasks.add_task(send_sms, order.code)
    return order


@router.delete("/orders/{code}", status_code=204)
async def delete_order(code: str, owner: Owner, db: DB, cache: Cache):
    await db.delete(await find_order(db, code))
    await db.commit()
    await cache.delete("stats")


@router.post("/orders/import")
async def import_csv(file: UploadFile, owner: Owner, db: DB, cache: Cache):
    # CSV columns: customer_name, phone, device, issue, price
    raw = await file.read(1_000_001)
    if len(raw) > 1_000_000:
        raise HTTPException(413, "File is larger than 1 MB")
    try:
        rows = list(csv.DictReader(io.StringIO(raw.decode("utf-8-sig"))))
    except UnicodeDecodeError:
        raise HTTPException(422, "File must be a UTF-8 CSV") from None

    imported, rejected = [], []
    for line, row in enumerate(rows, start=2):  # line 1 is the header
        try:
            data = OrderIn(**{k.strip(): (v or "").strip() for k, v in row.items() if k})
        except ValidationError as e:
            rejected.append({"line": line, "errors": [f"{err['loc'][0]}: {err['msg']}" for err in e.errors()]})
            continue
        imported.append((await create_order(db, cache, data)).code)
    return {"imported": len(imported), "codes": imported, "rejected": rejected}


@router.get("/stats")
async def stats(user: CurrentUser, db: DB, cache: Cache):
    return await shop_stats(db, cache)


@router.get("/sms")
async def sent_sms(user: CurrentUser, db: DB, limit: int = Query(10, le=50)):
    rows = await db.execute(select(Sms.phone, Sms.text, Sms.created_at, Order.code)
                            .join(Order).order_by(Sms.id.desc()).limit(limit))
    return [row._asdict() for row in rows]
