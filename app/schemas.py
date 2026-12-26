import re
from datetime import datetime

from pydantic import BaseModel, EmailStr, Field, field_validator

from app.models import Status


class OrderIn(BaseModel):
    customer_name: str = Field(min_length=2, max_length=80)
    phone: str = Field(examples=["0933123456"])
    device: str = Field(min_length=2, max_length=80, examples=["iPhone 12"])
    issue: str = Field(min_length=3, max_length=1000, examples=["Cracked screen"])
    price: int = Field(default=0, ge=0, le=100_000_000)  # SYP
    technician_id: int | None = None

    @field_validator("phone")
    @classmethod
    def syrian_phone(cls, value):
        value = value.replace(" ", "").replace("-", "").replace("+963", "0")
        if not re.fullmatch(r"09\d{8}", value):
            raise ValueError("phone must look like 09XXXXXXXX")
        return value


class OrderPatch(BaseModel):
    # PATCH: everything optional, only sent fields change
    device: str | None = Field(default=None, min_length=2, max_length=80)
    issue: str | None = Field(default=None, min_length=3, max_length=1000)
    price: int | None = Field(default=None, ge=0, le=100_000_000)
    technician_id: int | None = None


class StatusIn(BaseModel):
    status: Status
    note: str = Field(default="", max_length=200)


class UserIn(BaseModel):
    name: str = Field(min_length=2, max_length=80)
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    role: str = Field(default="technician", pattern="^(owner|technician)$")


class UserOut(BaseModel):
    id: int
    name: str
    email: str
    role: str


class CustomerOut(BaseModel):
    name: str
    phone: str


class EventOut(BaseModel):
    status: str
    note: str
    created_at: datetime


class OrderOut(BaseModel):
    code: str
    device: str
    issue: str
    price: int
    status: str
    customer: CustomerOut
    technician: UserOut | None
    created_at: datetime
    events: list[EventOut] = []


class OrderList(BaseModel):
    items: list[OrderOut]
    next_cursor: int | None


class TrackOut(BaseModel):
    # What the customer sees: first name, masked phone, no price
    code: str
    device: str
    status: str
    first_name: str
    phone: str
    events: list[EventOut]


class ChatIn(BaseModel):
    # [{"role": "user", "content": "What is ready for pickup?"}]
    messages: list[dict] = Field(min_length=1, max_length=30)
