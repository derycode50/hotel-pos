"""The wire format. Money crosses the boundary in integer cents, never floats."""
from datetime import date
from typing import Literal

from pydantic import BaseModel, Field


class LoginRequest(BaseModel):
    username: str
    password: str


class LoginResponse(BaseModel):
    token: str
    user_id: str
    username: str
    role: str


class BookingCreate(BaseModel):
    # A terminal that has never seen the server's UUIDs names the guest and room
    # the way a receptionist does. The service resolves those to ids.
    guest_ref: str | None = None
    room_number: str | None = None
    guest_id: str | None = None
    room_type_id: str | None = None
    room_id: str | None = None
    arrival_date: date
    departure_date: date
    discount_cents: int = Field(0, ge=0)
    deposit_cents: int = Field(0, ge=0)
    user_id: str | None = None
    # Set by the desktop app before the request is queued. A retry after a
    # dropped connection carries the same id, so the booking lands once.
    client_op_id: str | None = None


class PaymentCreate(BaseModel):
    booking_id: str
    amount_cents: int = Field(..., gt=0)
    method: Literal["Cash", "Mobile Money", "Card", "Bank", "Western Union"]
    kind: str = "Payment"
    reference: str = ""
    user_id: str | None = None
    client_op_id: str | None = None


class CheckInRequest(BaseModel):
    booking_id: str
    room_id: str | None = None
    user_id: str | None = None
    client_op_id: str | None = None


class CheckoutRequest(BaseModel):
    booking_id: str
    user_id: str | None = None
    final_payment_cents: int = Field(0, ge=0)
    payment_method: str = "Cash"
    client_op_id: str | None = None


class GuestCreate(BaseModel):
    # A desk that already numbers its guests keeps its own reference; the server
    # adopts it so both sides speak the same identity.
    guest_ref: str | None = None
    full_name: str
    phone: str = ""
    email: str = ""
    gender: str = ""
    nationality: str = ""
    address: str = ""
    id_type: str = ""
    id_number: str = ""
    emergency_contact: str = ""
    client_op_id: str | None = None
