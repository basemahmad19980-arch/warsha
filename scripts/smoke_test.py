# End-to-end check against a running server (real Postgres, Redis and DeepSeek).
# Usage: uv run python scripts/smoke_test.py http://localhost:8000
import sys
import threading
import time

import httpx

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://localhost:8000"
api = httpx.Client(base_url=BASE, timeout=90)


def check(name, ok, extra=""):
    print(("PASS " if ok else "FAIL ") + name, extra)
    if not ok:
        sys.exit(1)


token = api.post("/api/auth/login", data={"username": "owner@warsha.demo", "password": "warsha-demo"})
check("login", token.status_code == 200)
auth = {"Authorization": f"Bearer {token.json()['access_token']}"}

order = api.post("/api/orders", headers=auth | {"Idempotency-Key": "smoke-1"}, json={
    "customer_name": "Smoke Test", "phone": "0999000111", "device": "Galaxy A15", "issue": "Screen", "price": 1})
again = api.post("/api/orders", headers=auth | {"Idempotency-Key": "smoke-1"}, json={
    "customer_name": "Smoke Test", "phone": "0999000111", "device": "Galaxy A15", "issue": "Screen", "price": 1})
code = order.json()["code"]
check("create order + idempotent retry", order.status_code == 201 and again.json()["code"] == code, code)

# Live tracking: listen with SSE while we change the status
received = []


def listen():
    with httpx.stream("GET", f"{BASE}/api/track/{code}/live", timeout=20) as r:
        for line in r.iter_lines():
            if line.startswith("data:"):
                received.append(line)
                return


t = threading.Thread(target=listen, daemon=True)
t.start()
time.sleep(1)
r = api.post(f"/api/orders/{code}/status", headers=auth, json={"status": "diagnosing", "note": "checking"})
t.join(10)
check("status change pushed live over SSE", r.status_code == 200 and received, str(received))

check("invalid transition is 409",
      api.post(f"/api/orders/{code}/status", headers=auth, json={"status": "delivered"}).status_code == 409)

for question in ["What devices are ready for pickup? Give codes.", "شو الأجهزة يلي ناطرة قطع؟"]:
    start = time.time()
    r = api.post("/api/assistant/chat", headers=auth, json={"messages": [{"role": "user", "content": question}]})
    body = r.json()
    check(f"assistant ({time.time() - start:.1f}s)", r.status_code == 200 and body["actions"],
          f"tools={[a['tool'] for a in body.get('actions', [])]} reply={body.get('reply', '')[:90]!r}")

r = api.post("/api/assistant/chat", headers=auth, json={"messages": [
    {"role": "user", "content": f"Start the repair on {code}, the part is available."}]})
status = api.get(f"/api/orders/{code}", headers=auth).json()["status"]
check("assistant changed the status with a tool", status == "repairing",
      f"actions={[(a['tool'], a['summary']) for a in r.json()['actions']]}")

codes = [httpx.post(f"{BASE}/api/auth/login", data={"username": "x@x.x", "password": "x"}).status_code
         for _ in range(7)]
check("login rate limit returns 429", codes[-1] == 429, str(codes))
print("ALL GOOD")
