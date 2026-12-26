# Shop assistant using DeepSeek with tool calling.
# The model never touches the database. It asks us to run a tool, we run it with the
# same rules as the API (orders.py), send back the result, and repeat until it answers.
import json
import logging
from datetime import date

from fastapi import APIRouter, Depends, HTTPException
from openai import APIError, AsyncOpenAI

from app import orders
from app.auth import CurrentUser
from app.config import settings
from app.db import DB, Cache
from app.limits import rate_limit
from app.models import Status
from app.schemas import ChatIn, OrderIn

router = APIRouter(prefix="/api/assistant", tags=["assistant"])
log = logging.getLogger("warsha")

PROMPT = """You are the assistant inside Warsha, the system of a phone and laptop repair shop
in Syria. Today is {today}. You are talking to {name} ({role}).
- Reply in {language}. Be short and practical. Plain text only: short lines and "- " lists, no tables or headings.
- Always use tools to read or change data. Never invent codes, names or numbers.
- Prices are in Syrian pounds (SYP). Write order codes exactly, like WR-7K3FQ.
- Status flow: received -> diagnosing -> (waiting_parts) -> repairing -> ready -> delivered.
- If the user says the work is done, move the order through each step in order
  (for example diagnosing -> repairing -> ready), one change_status call per step.
- If a tool returns an error, explain it simply and say what is allowed next.
- After changing something, say exactly what you changed."""

STATUSES = {"type": "string", "enum": [s.value for s in Status]}


def tool(name, description, params, required=()):
    return {"type": "function", "function": {
        "name": name, "description": description,
        "parameters": {"type": "object", "properties": params, "required": list(required)}}}


TOOLS = [
    tool("search_orders", "Find orders by status and/or text (code, device, customer name, phone)",
         {"status": STATUSES, "text": {"type": "string"}}),
    tool("get_order", "One order with its full status history", {"code": {"type": "string"}}, ["code"]),
    tool("create_order", "Register a device a customer brought in",
         {"customer_name": {"type": "string"}, "phone": {"type": "string"},
          "device": {"type": "string"}, "issue": {"type": "string"},
          "price": {"type": "integer", "description": "estimated price in SYP, 0 if unknown"}},
         ["customer_name", "phone", "device", "issue"]),
    tool("change_status", "Move an order to a new status. The customer gets an SMS.",
         {"code": {"type": "string"}, "status": STATUSES, "note": {"type": "string"}},
         ["code", "status"]),
    tool("shop_stats", "Open orders, ready for pickup, delivered today, revenue this month", {}),
]


def short(order):
    return {"code": order.code, "customer": order.customer.name, "phone": order.customer.phone,
            "device": order.device, "issue": order.issue, "status": order.status,
            "price": order.price, "since": order.created_at.date().isoformat()}


async def run_tool(name, args, db, cache):
    # Returns (data for the model, short summary for the UI)
    if name == "search_orders":
        found, _ = await orders.search_orders(db, args.get("status"), args.get("text"), limit=30)
        return [short(o) for o in found], f"found {len(found)} orders"
    if name == "get_order":
        order = await orders.find_order(db, args["code"])
        history = [{"status": e.status, "note": e.note, "at": str(e.created_at)} for e in order.events]
        return short(order) | {"history": history}, f"opened {order.code}"
    if name == "create_order":
        order = await orders.create_order(db, cache, OrderIn(**args))
        return short(order), f"created {order.code}"
    if name == "change_status":
        order = await orders.change_status(db, cache, args["code"], args["status"], args.get("note", ""))
        return short(order), f"{order.code} → {order.status}"
    if name == "shop_stats":
        return await orders.shop_stats(db, cache), "read shop numbers"
    raise ValueError(f"unknown tool {name}")


@router.post("/chat", dependencies=[Depends(rate_limit("ai", 20, 60))])
async def chat(body: ChatIn, user: CurrentUser, db: DB, cache: Cache):
    if not settings.deepseek_api_key:
        raise HTTPException(503, "Assistant is off: DEEPSEEK_API_KEY is not set")
    llm = AsyncOpenAI(api_key=settings.deepseek_api_key, base_url=settings.ai_base_url,
                      timeout=60)

    user_messages = [{"role": m.get("role"), "content": str(m.get("content", ""))[:4000]}
                     for m in body.messages if m.get("role") in ("user", "assistant")]
    # Answer in the language of the last message (Arabic letters are in this Unicode range)
    last = user_messages[-1]["content"] if user_messages else ""
    language = "Arabic" if any("\u0600" <= ch <= "\u06ff" for ch in last) else "English"
    system = PROMPT.format(today=date.today(), name=user.name, role=user.role, language=language)
    messages = [{"role": "system", "content": system}, *user_messages]
    actions = []

    for _ in range(6):  # at most 6 rounds of tool calls
        try:
            reply = await llm.chat.completions.create(
                model=settings.deepseek_model, messages=messages, tools=TOOLS, temperature=0.2)
        except APIError as e:
            raise HTTPException(502, f"AI provider error: {e.__class__.__name__}") from None
        message = reply.choices[0].message
        if not message.tool_calls:
            return {"reply": message.content, "actions": actions}

        messages.append(message.model_dump(exclude_none=True))
        for call in message.tool_calls:
            name, args = call.function.name, {}
            try:
                args = json.loads(call.function.arguments or "{}")
                result, summary = await run_tool(name, args, db, cache)
                ok = True
            except HTTPException as e:  # e.g. 409 wrong status order
                await db.rollback()
                result, summary, ok = {"error": e.detail}, e.detail, False
            except Exception as e:  # bad arguments from the model
                await db.rollback()
                result, summary, ok = {"error": str(e)}, "invalid input", False
            log.info("AI tool %s ok=%s: %s", name, ok, summary)
            actions.append({"tool": name, "args": args, "ok": ok, "summary": summary})
            messages.append({"role": "tool", "tool_call_id": call.id,
                             "content": json.dumps(result, ensure_ascii=False, default=str)})

    return {"reply": "Sorry, I could not finish that. Please ask in a simpler way.", "actions": actions}
