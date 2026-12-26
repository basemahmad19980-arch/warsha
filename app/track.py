# Public pages for customers: no login, only the order code.
import asyncio

from fastapi import APIRouter, Depends, Request
from fastapi.responses import StreamingResponse

from app.db import DB, Cache
from app.limits import rate_limit
from app.orders import find_order
from app.schemas import TrackOut

router = APIRouter(prefix="/api/track", tags=["public tracking"])


@router.get("/{code}", response_model=TrackOut, dependencies=[Depends(rate_limit("track", 30, 60))])
async def track(code: str, db: DB):
    order = await find_order(db, code)
    phone = order.customer.phone
    return {
        "code": order.code, "device": order.device, "status": order.status,
        "first_name": order.customer.name.split()[0],
        "phone": phone[:3] + "•••••" + phone[-2:],
        "events": order.events,
    }


@router.get("/{code}/live", dependencies=[Depends(rate_limit("live", 10, 60))])
async def live(code: str, request: Request, cache: Cache):
    # Server-Sent Events: the page keeps this connection open and gets a message
    # each time the shop changes the status (published in orders.change_status).
    async def events():
        pubsub = cache.pubsub()
        await pubsub.subscribe(f"order:{code.upper()}")
        try:
            yield "retry: 3000\n\n"
            while not await request.is_disconnected():
                msg = await pubsub.get_message(ignore_subscribe_messages=True, timeout=15)
                yield f"event: status\ndata: {msg['data']}\n\n" if msg else ": ping\n\n"
                await asyncio.sleep(0)
        finally:
            await pubsub.aclose()

    return StreamingResponse(events(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})
