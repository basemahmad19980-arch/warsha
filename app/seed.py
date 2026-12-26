# Fictional demo data, so the dashboard is not empty on the first run.
import random
from datetime import UTC, datetime, timedelta

from pwdlib import PasswordHash
from sqlalchemy import func, select

from app.models import Customer, Event, Order, Sms, User
from app.orders import SMS_TEXT, new_code

PASSWORD = "warsha-demo"
CUSTOMERS = [
    ("Ahmad Darwish", "0933412870"), ("Lama Haddad", "0944581203"), ("Yousef Khalil", "0955230917"),
    ("Rania Saleh", "0988714526"), ("Omar Nassar", "0933097412"), ("Hiba Mansour", "0947362158"),
    ("Kareem Awad", "0991245806"), ("Nour Barakat", "0936628401"), ("Fadi Shami", "0959471320"),
    ("Maya Ibrahim", "0940183765"), ("Bassel Hamdan", "0932856049"), ("Salma Youssef", "0968302174"),
]
JOBS = [
    ("Samsung Galaxy A54", "Cracked screen, touch still works", 450_000),
    ("iPhone 13", "Battery drains in a few hours", 380_000),
    ("Redmi Note 12", "Not charging, port looks damaged", 120_000),
    ("HP Pavilion 15", "Overheats and shuts down", 250_000),
    ("Lenovo ThinkPad T480", "Some keyboard keys not working", 300_000),
    ("iPhone 11", "Face ID stopped working", 520_000),
    ("Samsung Galaxy S21", "Back glass broken", 200_000),
    ("Dell Latitude 5490", "Windows does not boot", 150_000),
    ("Oppo A78", "Speaker crackles during calls", 90_000),
    ("iPad 9th gen", "Touch not responding", 400_000),
    ("Huawei Y9", "Water damage, does not turn on", 0),
    ("MacBook Air M1", "Coffee spilled on keyboard", 900_000),
]
NOTES = {
    "received": "Device received at the shop", "diagnosing": "Technician is checking it",
    "waiting_parts": "Part ordered from the supplier", "repairing": "Repair in progress",
    "ready": "Tested, ready for pickup", "delivered": "Handed to the customer",
}
ROUTE = ["received", "diagnosing", "repairing", "ready", "delivered"]
# (final status, hours ago the order came in)
PLAN = [("delivered", 300), ("delivered", 240), ("delivered", 170), ("delivered", 120),
        ("delivered", 30), ("delivered", 20), ("ready", 70), ("ready", 50), ("ready", 26),
        ("repairing", 45), ("repairing", 22), ("waiting_parts", 60), ("diagnosing", 8),
        ("diagnosing", 5), ("received", 2), ("received", 1)]


async def seed(db):
    if await db.scalar(select(func.count()).select_from(User)):
        return False
    hasher = PasswordHash.recommended()
    owner = User(name="Samer Haddad", email="owner@warsha.demo", role="owner",
                 password_hash=hasher.hash(PASSWORD))
    techs = [User(name="Rami Saeed", email="rami@warsha.demo", password_hash=hasher.hash(PASSWORD)),
             User(name="Lina Asaad", email="lina@warsha.demo", password_hash=hasher.hash(PASSWORD))]
    customers = [Customer(name=n, phone=p) for n, p in CUSTOMERS]
    db.add_all([owner, *techs, *customers])

    rnd = random.Random(3)
    now = datetime.now(UTC)
    for i, (final, hours_ago) in enumerate(PLAN):
        device, issue, price = JOBS[i % len(JOBS)]
        customer = customers[i % len(customers)]
        when = now - timedelta(hours=hours_ago)
        order = Order(code=new_code(), customer=customer, device=device, issue=issue, price=price,
                      technician=techs[i % 2], status=final, created_at=when, updated_at=when)
        steps = ROUTE[:ROUTE.index(final) + 1] if final in ROUTE else ["received", "diagnosing", final]
        gap = hours_ago / (len(steps) + 1)
        for step in steps:
            order.events.append(Event(status=step, note=NOTES[step], created_at=when))
            when += timedelta(hours=gap * rnd.uniform(0.6, 1.0))
        db.add(order)
        if final in SMS_TEXT:
            text = SMS_TEXT[final].format(name=customer.name.split()[0], device=device, code=order.code)
            db.add(Sms(order=order, phone=customer.phone, text=text, created_at=when))
    await db.commit()
    return True
