"""The HTTP surface. Thin: it authenticates, opens a transaction, and calls service.

Nothing here decides a business rule, so the same rules apply whether the caller
is the desktop app, a phone, or a script.
"""
from datetime import date

from fastapi import Depends, FastAPI, HTTPException, Header
from pydantic import BaseModel
from psycopg.errors import UniqueViolation

from . import service
from .auth import hash_password, issue_token, read_token, verify_password
from .config import settings
from .db import connection, fetch_all, fetch_one, transaction
from .schemas import (
    BookingCreate, CheckInRequest, CheckoutRequest, GuestCreate,
    LoginRequest, LoginResponse, PaymentCreate,
)

app = FastAPI(title="Derycode Hotel API", version="1.0.0")


def current_user(authorization: str = Header(default="")) -> dict:
    if not settings.require_auth:
        return {"sub": None, "usr": "anonymous", "role": "Administrator"}
    if not settings.secret:
        raise HTTPException(500, "The server has no HOTEL_API_SECRET configured.")
    token = authorization.removeprefix("Bearer ").strip()
    body = read_token(token, settings.secret) if token else None
    if not body:
        raise HTTPException(401, "Sign in again.")
    return body


@app.get("/health")
def health():
    row = fetch_one("SELECT 1 AS ok")
    return {"ok": bool(row and row["ok"] == 1)}


@app.post("/auth/login", response_model=LoginResponse)
def login(body: LoginRequest):
    user = fetch_one(
        """
        SELECT u.id, u.username, u.password_hash, COALESCE(r.name, 'Staff') AS role
          FROM users u LEFT JOIN roles r ON r.id = u.role_id
         WHERE u.username = %s AND u.active = true
        """,
        (body.username,),
    )
    if not user or not verify_password(body.password, user["password_hash"]):
        raise HTTPException(401, "Wrong username or password.")
    if settings.require_auth and not settings.secret:
        raise HTTPException(500, "The server has no HOTEL_API_SECRET configured.")
    token = issue_token(str(user["id"]), user["username"], user["role"], settings.secret, settings.token_ttl_minutes)
    return LoginResponse(token=token, user_id=str(user["id"]), username=user["username"], role=user["role"])


@app.get("/guests")
def list_guests(q: str = "", user=Depends(current_user)):
    if q:
        return fetch_all(
            "SELECT * FROM guests WHERE full_name ILIKE %s ORDER BY full_name LIMIT 200", (f"%{q}%",)
        )
    return fetch_all("SELECT * FROM guests ORDER BY full_name LIMIT 200")


@app.post("/guests", status_code=201)
def create_guest(body: GuestCreate, user=Depends(current_user)):
    with transaction() as conn:
        # A desk that already numbered this guest keeps its own reference, and a
        # retried push updates rather than duplicating.
        if body.guest_ref:
            existing = conn.execute("SELECT * FROM guests WHERE guest_ref = %s",
                                    (body.guest_ref,)).fetchone()
            if existing:
                return existing
        # Otherwise derive the next reference from the rows actually present, so a
        # restored backup or a hand-typed guest can never collide with the counter.
        ref = conn.execute(
            """
            SELECT COALESCE(MAX(NULLIF(regexp_replace(guest_ref, '\\D', '', 'g'), '')::bigint), 0) + 1 AS n
              FROM guests
            """
        ).fetchone()["n"]
        row = conn.execute(
            """
            INSERT INTO guests (guest_ref, full_name, phone, email, gender, nationality,
                                address, id_type, id_number, emergency_contact)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            RETURNING *
            """,
            (body.guest_ref or f"G-{ref:05d}", body.full_name, body.phone, body.email, body.gender, body.nationality,
             body.address, body.id_type, body.id_number, body.emergency_contact),
        ).fetchone()
    return row


@app.get("/rooms")
def list_rooms(user=Depends(current_user)):
    return fetch_all(
        """
        SELECT r.*, t.name AS room_type, t.base_price_cents
          FROM rooms r JOIN room_types t ON t.id = r.room_type_id
         ORDER BY r.room_number
        """
    )


@app.get("/bookings")
def list_bookings(day: date | None = None, user=Depends(current_user)):
    if day:
        return fetch_all(
            """
            SELECT b.*, g.full_name AS guest_name, r.room_number
              FROM bookings b
              JOIN guests g ON g.id = b.guest_id
              LEFT JOIN rooms r ON r.id = b.room_id
             WHERE b.arrival_date <= %s AND b.departure_date > %s
             ORDER BY b.arrival_date
            """,
            (day, day),
        )
    return fetch_all(
        """
        SELECT b.*, g.full_name AS guest_name, r.room_number
          FROM bookings b
          JOIN guests g ON g.id = b.guest_id
          LEFT JOIN rooms r ON r.id = b.room_id
         ORDER BY b.created_at DESC LIMIT 200
        """
    )


@app.post("/bookings", status_code=201)
def create_booking(body: BookingCreate, user=Depends(current_user)):
    data = body.model_dump()
    data["user_id"] = data.get("user_id") or user.get("sub")
    try:
        with transaction() as conn:
            return service.create_booking(conn, data)
    except service.BusinessError as e:
        raise HTTPException(409, str(e))
    except UniqueViolation:
        raise HTTPException(409, "That booking already exists.")


@app.post("/bookings/{booking_id}/check-in")
def check_in(booking_id: str, body: CheckInRequest, user=Depends(current_user)):
    data = body.model_dump()
    data["booking_id"] = booking_id
    data["user_id"] = data.get("user_id") or user.get("sub")
    try:
        with transaction() as conn:
            return service.check_in(conn, data)
    except service.BusinessError as e:
        raise HTTPException(409, str(e))


@app.post("/bookings/{booking_id}/checkout")
def checkout(booking_id: str, body: CheckoutRequest, user=Depends(current_user)):
    data = body.model_dump()
    data["booking_id"] = booking_id
    data["user_id"] = data.get("user_id") or user.get("sub")
    try:
        with transaction() as conn:
            return service.checkout(conn, data)
    except service.BusinessError as e:
        raise HTTPException(409, str(e))


@app.post("/payments", status_code=201)
def create_payment(body: PaymentCreate, user=Depends(current_user)):
    data = body.model_dump()
    data["user_id"] = data.get("user_id") or user.get("sub")
    try:
        with transaction() as conn:
            return service.record_payment(conn, data)
    except service.BusinessError as e:
        raise HTTPException(409, str(e))


@app.get("/reports/trial-balance")
def trial_balance(start: date | None = None, end: date | None = None, user=Depends(current_user)):
    with connection() as conn:
        rows = service.trial_balance(conn, start, end)
    debit = sum(r["debit_cents"] for r in rows)
    credit = sum(r["credit_cents"] for r in rows)
    return {"accounts": rows, "debit_cents": debit, "credit_cents": credit, "balanced": debit == credit}


@app.get("/dashboard")
def dashboard(user=Depends(current_user)):
    with connection() as conn:
        return service.dashboard_stats(conn)


@app.post("/users/{user_id}/password")
def set_password(user_id: str, new_password: str, user=Depends(current_user)):
    """Passwords are hashed here, never in the client, and never sent back."""
    if len(new_password) < 8:
        raise HTTPException(400, "Use at least eight characters.")
    with transaction() as conn:
        changed = conn.execute(
            "UPDATE users SET password_hash = %s WHERE id = %s RETURNING id",
            (hash_password(new_password), user_id),
        ).fetchone()
    if not changed:
        raise HTTPException(404, "No such user.")
    return {"ok": True}



# ── writes the desktop mirrors ────────────────────────────────────────────────

class RoomIn(BaseModel):
    room_number: str
    room_type_name: str = "Standard"
    status: str = "Available"
    description: str = ""
    photo_path: str = ""


@app.post("/rooms")
def add_room(body: RoomIn, user=Depends(current_user)):
    with transaction() as conn:
        kind = conn.execute("SELECT id FROM room_types WHERE name=%s", (body.room_type_name,)).fetchone()
        if not kind:
            kind = conn.execute(
                "INSERT INTO room_types(name, base_price_cents, capacity) VALUES (%s, 0, 2) RETURNING id",
                (body.room_type_name,)).fetchone()
        row = conn.execute(
            """INSERT INTO rooms(room_number,room_type_id,status,description,cleaning_status,photo_path)
               VALUES (%s,%s,%s,%s,'Clean',%s)
               ON CONFLICT (room_number) DO UPDATE
                  SET status=EXCLUDED.status, description=EXCLUDED.description,
                      photo_path=EXCLUDED.photo_path
               RETURNING id""",
            (body.room_number, kind["id"], body.status, body.description, body.photo_path),
        ).fetchone()
    return {"id": str(row["id"])}


@app.post("/rooms/{room_number}/photo")
def set_room_photo(room_number: str, body: dict, user=Depends(current_user)):
    with transaction() as conn:
        conn.execute("UPDATE rooms SET photo_path=%s WHERE room_number=%s",
                     (body.get("photo_path", ""), room_number))
    return {"ok": True}


@app.post("/rooms/{room_number}/housekeeping")
def set_housekeeping(room_number: str, body: dict, user=Depends(current_user)):
    with transaction() as conn:
        conn.execute("UPDATE rooms SET cleaning_status=%s, status=%s WHERE room_number=%s",
                     (body.get("cleaning_status", "Clean"), body.get("status", "Available"), room_number))
    return {"ok": True}


@app.post("/rooms/id/{room_id}/status")
def set_room_status(room_id: str, body: dict, user=Depends(current_user)):
    with transaction() as conn:
        conn.execute("UPDATE rooms SET status=%s WHERE id=%s", (body.get("status", "Available"), room_id))
    return {"ok": True}


@app.post("/maintenance")
def add_maintenance(body: dict, user=Depends(current_user)):
    with transaction() as conn:
        conn.execute(
            "INSERT INTO maintenance_requests(room_id,issue,status,requested_by) VALUES (%s,%s,%s,%s)",
            (body["room_id"], body["issue"], body.get("status", "Open"), body.get("requested_by")),
        )
    return {"ok": True}


@app.post("/settings")
def put_setting(body: dict, user=Depends(current_user)):
    with transaction() as conn:
        conn.execute(
            """INSERT INTO settings(key,value) VALUES (%s,%s)
               ON CONFLICT (key) DO UPDATE SET value=EXCLUDED.value""",
            (body["key"], body["value"]),
        )
    return {"ok": True}


# ── the pull feed ─────────────────────────────────────────────────────────────

@app.get("/sync/changes")
def sync_changes(since: str = "1970-01-01T00:00:00", user=Depends(current_user)):
    """Everything changed since the caller's cursor, in natural-key form.

    A terminal that has been offline asks for this and merges the answer into
    its own copy, so it sees bookings made at the other desk.
    """
    with transaction() as conn:
        guests = conn.execute(
            """SELECT guest_ref, full_name, gender, phone, email, nationality, address,
                      id_type, id_number, emergency_contact, created_at
                 FROM guests WHERE created_at >= %s ORDER BY created_at""", (since,)).fetchall()
        rooms = conn.execute(
            """SELECT room_number, status, cleaning_status, description, photo_path
                 FROM rooms ORDER BY room_number""").fetchall()
        bookings = conn.execute(
            """SELECT b.booking_ref, g.guest_ref, r.room_number, b.arrival_date, b.departure_date,
                      b.status, b.rate_cents, b.created_by, b.created_at
                 FROM bookings b
                 JOIN guests g ON g.id = b.guest_id
                 JOIN rooms r ON r.id = b.room_id
                WHERE b.created_at >= %s ORDER BY b.created_at""", (since,)).fetchall()
        now = conn.execute("SELECT now() AS t").fetchone()["t"]
    return {
        "server_time": now.isoformat(timespec="seconds"),
        "guests": [{**g, "created_at": g["created_at"].isoformat(timespec="seconds")} for g in guests],
        "rooms": rooms,
        "bookings": [{**b, "arrival_date": b["arrival_date"].isoformat(),
                      "departure_date": b["departure_date"].isoformat(),
                      "created_at": b["created_at"].isoformat(timespec="seconds")} for b in bookings],
    }
