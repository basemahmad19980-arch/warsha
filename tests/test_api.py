from tests.conftest import NEW_ORDER


def new_order(client, headers, **changes):
    r = client.post("/api/orders", json=NEW_ORDER | changes, headers=headers)
    assert r.status_code == 201, r.text
    return r.json()


def test_health_and_ready(client):
    assert client.get("/health").json() == {"status": "ok"}
    assert client.get("/ready").json() == {"status": "ready"}


def test_login(client):
    bad = client.post("/api/auth/login", data={"username": "owner@warsha.demo", "password": "nope"})
    assert bad.status_code == 401
    assert client.get("/api/orders").status_code == 401  # no token


def test_me(client, tech):
    assert client.get("/api/auth/me", headers=tech).json()["role"] == "technician"


def test_create_order(client, owner):
    order = new_order(client, owner)
    assert order["code"].startswith("WR-")
    assert order["status"] == "received"
    assert order["events"][0]["status"] == "received"


def test_bad_phone_is_rejected(client, owner):
    r = client.post("/api/orders", json=NEW_ORDER | {"phone": "12345"}, headers=owner)
    assert r.status_code == 422
    assert "09XXXXXXXX" in r.text


def test_status_flow(client, tech):
    code = new_order(client, tech)["code"]
    skip = client.post(f"/api/orders/{code}/status", json={"status": "ready"}, headers=tech)
    assert skip.status_code == 409  # can't jump from received to ready
    for status in ["diagnosing", "repairing", "ready", "delivered"]:
        r = client.post(f"/api/orders/{code}/status", json={"status": status}, headers=tech)
        assert r.status_code == 200, r.text
    assert len(r.json()["events"]) == 5


def test_patch_changes_only_sent_fields(client, owner):
    order = new_order(client, owner)
    r = client.patch(f"/api/orders/{order['code']}", json={"price": 75000}, headers=owner)
    assert r.json()["price"] == 75000
    assert r.json()["device"] == order["device"]


def test_idempotency_key(client, owner):
    headers = owner | {"Idempotency-Key": "abc-123"}
    first = client.post("/api/orders", json=NEW_ORDER, headers=headers)
    again = client.post("/api/orders", json=NEW_ORDER, headers=headers)
    assert first.json()["code"] == again.json()["code"]  # no duplicate order
    other = client.post("/api/orders", json=NEW_ORDER | {"price": 1}, headers=headers)
    assert other.status_code == 422


def test_public_tracking_hides_private_data(client, owner):
    code = new_order(client, owner)["code"]
    r = client.get(f"/api/track/{code.lower()}")
    assert r.status_code == 200
    assert r.json()["phone"] == "099•••••22"
    assert "price" not in r.json()
    assert client.get("/api/track/WR-NOPE0").status_code == 404


def test_csv_import_reports_bad_rows(client, owner):
    csv = ("customer_name,phone,device,issue,price\n"
           "Ali Hasan,0933000111,iPhone 12,Broken screen,300000\n"
           "Bad Phone,123,Galaxy S9,No sound,1000\n"
           "Sara Ali,0944000222,Redmi 9,Battery,-5\n")
    r = client.post("/api/orders/import", files={"file": ("orders.csv", csv)}, headers=owner)
    assert r.json()["imported"] == 1
    assert [row["line"] for row in r.json()["rejected"]] == [3, 4]


def test_only_owner_can_delete(client, owner, tech):
    code = new_order(client, owner)["code"]
    assert client.delete(f"/api/orders/{code}", headers=tech).status_code == 403
    assert client.delete(f"/api/orders/{code}", headers=owner).status_code == 204
    assert client.get(f"/api/orders/{code}", headers=owner).status_code == 404


def test_refresh_token_works_once(client):
    client.post("/api/auth/login", data={"username": "lina@warsha.demo", "password": "warsha-demo"})
    old_cookie = client.cookies.get("refresh")
    assert client.post("/api/auth/refresh").status_code == 200
    client.cookies.clear()
    reuse = client.post("/api/auth/refresh", headers={"Cookie": f"refresh={old_cookie}"})
    assert reuse.status_code == 401  # a used refresh token is refused


def test_rate_limit(client):
    codes = [client.get("/api/track/WR-NOPE0").status_code for _ in range(31)]
    assert codes[-1] == 429
    assert int(client.get("/api/track/WR-NOPE0").headers["Retry-After"]) > 0


def test_stats_cache_is_refreshed(client, tech):
    before = client.get("/api/stats", headers=tech).json()["open_orders"]
    new_order(client, tech)
    assert client.get("/api/stats", headers=tech).json()["open_orders"] == before + 1


def test_cursor_pagination(client, owner):
    page1 = client.get("/api/orders?limit=5", headers=owner).json()
    page2 = client.get(f"/api/orders?limit=5&cursor={page1['next_cursor']}", headers=owner).json()
    codes1 = {o["code"] for o in page1["items"]}
    assert len(page2["items"]) == 5 and not codes1 & {o["code"] for o in page2["items"]}


def test_search(client, owner):
    r = client.get("/api/orders?q=macbook", headers=owner).json()
    assert r["items"] and all("MacBook" in o["device"] for o in r["items"])
