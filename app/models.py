from datetime import UTC, datetime
from enum import StrEnum

from sqlalchemy import DateTime, ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base


def now():
    return datetime.now(UTC)


class Status(StrEnum):
    received = "received"
    diagnosing = "diagnosing"
    waiting_parts = "waiting_parts"
    repairing = "repairing"
    ready = "ready"
    delivered = "delivered"
    cancelled = "cancelled"


# Which status can come next. Anything else is refused with 409.
NEXT_STATUS = {
    "received": ["diagnosing", "cancelled"],
    "diagnosing": ["waiting_parts", "repairing", "cancelled"],
    "waiting_parts": ["repairing", "cancelled"],
    "repairing": ["ready", "waiting_parts"],
    "ready": ["delivered"],
    "delivered": [],
    "cancelled": [],
}


class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(80))
    email: Mapped[str] = mapped_column(String(120), unique=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    role: Mapped[str] = mapped_column(String(20), default="technician")  # owner | technician


class Customer(Base):
    __tablename__ = "customers"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(80))
    phone: Mapped[str] = mapped_column(String(20), unique=True)


class Order(Base):
    __tablename__ = "orders"
    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(12), unique=True)
    customer_id: Mapped[int] = mapped_column(ForeignKey("customers.id"))
    technician_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    device: Mapped[str] = mapped_column(String(80))
    issue: Mapped[str] = mapped_column(Text)
    price: Mapped[int] = mapped_column(default=0)
    status: Mapped[str] = mapped_column(String(20), default="received", index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, onupdate=now)

    customer: Mapped[Customer] = relationship()
    technician: Mapped[User | None] = relationship()
    events: Mapped[list["Event"]] = relationship(order_by="Event.id", cascade="all, delete-orphan")


class Event(Base):
    # One row per status change: the customer sees this history
    __tablename__ = "events"
    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id", ondelete="CASCADE"), index=True)
    status: Mapped[str] = mapped_column(String(20))
    note: Mapped[str] = mapped_column(String(200), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class Sms(Base):
    # Messages sent to customers (simulated SMS / WhatsApp)
    __tablename__ = "sms"
    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id", ondelete="CASCADE"))
    phone: Mapped[str] = mapped_column(String(20))
    text: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)

    order: Mapped[Order] = relationship()
