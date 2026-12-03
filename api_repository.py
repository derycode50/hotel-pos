"""The hotel's own Postgres server, with the desk never blocked by the network.

The rule this file enforces: a booking or a payment is written locally first,
so the receptionist sees it confirmed immediately, and the same operation is
queued for the server. The queue carries a client_op_id, so replaying it after
a timeout cannot create the booking twice.

If the server is unreachable the queue simply grows and the desk keeps working.
When it returns, flush() drains it in order and reports what could not be sent.
"""
from __future__ import annotations

import json
import os
import urllib.error
import urllib.parse
import urllib.request
import uuid
from datetime import date, datetime

from repository import Repository


class ApiRepository(Repository):
    def __init__(self, local, base_url: str, token: str = "", timeout: float = 10.0):
        self.local = local
        self.base_url = base_url.rstrip("/")
        self.token = token
        self.timeout = timeout
        self._ensure_queue()

    # ── the screens' named queries ──────────────────────────────────────────
    # Reads always come from the local copy, which pull() keeps fresh, so a
    # screen never waits on the network. Writes run locally and are mirrored.
    def q(self, name: str, params: tuple = ()):
        from repository import NAMED_QUERIES
        sql = NAMED_QUERIES.get(name)
        if sql is None:
            raise KeyError(f"unknown query: {name}")
        cur = self.local.conn.execute(sql, params)
        mirror = WRITE_MIRRORS.get(name)
        if mirror:
            path, payload = mirror(self, params, cur)
            self._queue(path, payload)
        return cur

    def commit(self) -> None:
        self.local.conn.commit()
        if self.pending_writes():
            try:
                self.flush()
            except Exception:
                pass                      # the desk keeps working offline

    def rollback(self) -> None:
        self.local.conn.rollback()

    # ── the outbox ──────────────────────────────────────────────────────────
    def _ensure_queue(self) -> None:
        self.local.conn.execute(
            """
            CREATE TABLE IF NOT EXISTS sync_outbox (
                op_id      TEXT PRIMARY KEY,
                op         TEXT NOT NULL,
                payload    TEXT NOT NULL,
                created_at TEXT NOT NULL,
                attempts   INTEGER NOT NULL DEFAULT 0,
                last_error TEXT NOT NULL DEFAULT '',
                sent_at    TEXT
            )
            """
        )
        self.local.conn.commit()

    def _queue(self, op: str, payload: dict) -> str:
        op_id = payload.get("client_op_id") or str(uuid.uuid4())
        payload["client_op_id"] = op_id
        self.local.conn.execute(
            "INSERT OR IGNORE INTO sync_outbox (op_id, op, payload, created_at) VALUES (?,?,?,?)",
            (op_id, op, json.dumps(payload), datetime.utcnow().isoformat(timespec="seconds")),
        )
        self.local.conn.commit()
        return op_id

    def pending_writes(self) -> int:
        row = self.local.conn.execute("SELECT COUNT(*) AS n FROM sync_outbox WHERE sent_at IS NULL").fetchone()
        return int(row["n"] if row else 0)

    def flush(self) -> int:
        """Send queued writes in the order they happened. Returns how many landed."""
        rows = self.local.conn.execute(
            "SELECT op_id, op, payload FROM sync_outbox WHERE sent_at IS NULL ORDER BY created_at"
        ).fetchall()
        sent = 0
        for row in rows:
            try:
                self._post(row["op"], json.loads(row["payload"]))
            except Exception as exc:                      # keep the rest queued
                self.local.conn.execute(
                    "UPDATE sync_outbox SET attempts = attempts + 1, last_error = ? WHERE op_id = ?",
                    (str(exc)[:300], row["op_id"]),
                )
                self.local.conn.commit()
                break
            self.local.conn.execute(
                "UPDATE sync_outbox SET sent_at = ?, last_error = '' WHERE op_id = ?",
                (datetime.utcnow().isoformat(timespec="seconds"), row["op_id"]),
            )
            self.local.conn.commit()
            sent += 1
        return sent

    def pull(self) -> int:
        """Copy changes made on other terminals into the local database.

        Matched on natural keys, not row ids, because the server issues UUIDs
        while the local file has its own integers. Returns rows touched.
        """
        since = self.local.setting("sync_cursor") or "1970-01-01T00:00:00"
        try:
            data = self._request("GET", f"/sync/changes?since={urllib.parse.quote(since)}")
        except Exception:
            return 0

        touched = 0
        conn = self.local.conn
        for guest in data.get("guests", []):
            exists = conn.execute("SELECT id FROM guests WHERE guest_ref=?", (guest["guest_ref"],)).fetchone()
            if exists:
                conn.execute(
                    "UPDATE guests SET full_name=?, phone=?, email=?, nationality=?, address=? WHERE guest_ref=?",
                    (guest["full_name"], guest.get("phone", ""), guest.get("email", ""),
                     guest.get("nationality", ""), guest.get("address", ""), guest["guest_ref"]),
                )
            else:
                conn.execute(
                    "INSERT INTO guests(guest_ref,full_name,gender,phone,email,nationality,address,id_type,id_number,emergency_contact,created_at)"
                    " VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                    (guest["guest_ref"], guest["full_name"], guest.get("gender", ""), guest.get("phone", ""),
                     guest.get("email", ""), guest.get("nationality", ""), guest.get("address", ""),
                     guest.get("id_type", ""), guest.get("id_number", ""), guest.get("emergency_contact", ""),
                     guest.get("created_at") or datetime.utcnow().isoformat(timespec="seconds")),
                )
            touched += 1

        for room in data.get("rooms", []):
            exists = conn.execute("SELECT id FROM rooms WHERE room_number=?", (room["room_number"],)).fetchone()
            if exists:
                conn.execute("UPDATE rooms SET status=?, cleaning_status=? WHERE room_number=?",
                             (room.get("status", "Available"), room.get("cleaning_status", "Clean"), room["room_number"]))
            else:
                type_row = conn.execute("SELECT id FROM room_types ORDER BY id LIMIT 1").fetchone()
                if not type_row:                     # a fresh terminal has no types yet
                    conn.execute("INSERT INTO room_types(name,base_price,capacity,facilities)"
                                 " VALUES ('Standard',0,2,'')")
                    type_row = conn.execute("SELECT id FROM room_types ORDER BY id LIMIT 1").fetchone()
                conn.execute(
                    "INSERT INTO rooms(room_number,room_type_id,status,description,cleaning_status,photo_path)"
                    " VALUES (?,?,?,?,?,'')",
                    (room["room_number"], type_row["id"], room.get("status", "Available"),
                     room.get("description", ""), room.get("cleaning_status", "Clean")),
                )
            touched += 1

        for booking in data.get("bookings", []):
            guest = conn.execute("SELECT id FROM guests WHERE guest_ref=?", (booking.get("guest_ref", ""),)).fetchone()
            room = conn.execute("SELECT id FROM rooms WHERE room_number=?", (booking.get("room_number", ""),)).fetchone()
            if not (guest and room):
                continue
            room_type = conn.execute("SELECT room_type_id FROM rooms WHERE id=?", (room["id"],)).fetchone()
            creator = conn.execute("SELECT id FROM users ORDER BY id LIMIT 1").fetchone()
            exists = conn.execute("SELECT id FROM bookings WHERE booking_ref=?", (booking["booking_ref"],)).fetchone()
            if exists:
                conn.execute("UPDATE bookings SET status=?, arrival_date=?, departure_date=? WHERE booking_ref=?",
                             (booking["status"], booking["arrival_date"], booking["departure_date"], booking["booking_ref"]))
            else:
                conn.execute(
                    "INSERT INTO bookings(booking_ref,guest_id,room_id,room_type_id,arrival_date,departure_date,"
                    "status,rate,discount,deposit,created_by,created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                    (booking["booking_ref"], guest["id"], room["id"],
                     room_type["room_type_id"] if room_type else None,
                     booking["arrival_date"], booking["departure_date"], booking.get("status", "Reserved"),
                     float(booking.get("rate_cents", 0)) / 100.0, 0, 0,
                     creator["id"] if creator else None,
                     booking.get("created_at") or datetime.utcnow().isoformat(timespec="seconds")),
                )
            touched += 1

        conn.execute("INSERT INTO settings(key,value) VALUES ('sync_cursor',?) "
                     "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                     (data.get("server_time") or since,))
        conn.commit()
        return touched

    # ── HTTP ────────────────────────────────────────────────────────────────
    def _request(self, method: str, path: str, body: dict | None = None) -> dict:
        url = f"{self.base_url}{path}"
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(url, data=data, method=method)
        req.add_header("Content-Type", "application/json")
        if self.token:
            req.add_header("Authorization", f"Bearer {self.token}")
        with urllib.request.urlopen(req, timeout=self.timeout) as resp:
            raw = resp.read().decode() or "{}"
            return json.loads(raw)

    def _post(self, path: str, body: dict) -> dict:
        return self._request("POST", path, body)

    # ── writes: local first, then the server ────────────────────────────────
    def create_booking(self, **kwargs) -> dict:
        # The local database is the till's own record; the server is the system
        # of record for the books. Both get the same client_op_id.
        local = self.local.create_booking(**kwargs)
        payload = _booking_payload(self.local, kwargs)
        self._queue("/bookings", payload)
        self.flush()
        return local

    def record_payment(self, **kwargs) -> dict:
        local = self.local.record_payment(**kwargs)
        self._queue("/payments", dict(kwargs))
        self.flush()
        return local

    def check_in(self, **kwargs) -> dict:
        local = self.local.check_in(**kwargs)
        booking_id = kwargs.get("booking_id")
        self._queue(f"/bookings/{booking_id}/check-in", dict(kwargs))
        self.flush()
        return local

    def checkout(self, **kwargs) -> dict:
        local = self.local.checkout(**kwargs)
        booking_id = kwargs.get("booking_id")
        self._queue(f"/bookings/{booking_id}/checkout", dict(kwargs))
        self.flush()
        return local

    # ── reads: the server when it answers, the local copy when it does not ──
    def setting(self, key: str) -> str:
        return self.local.setting(key)

    def log(self, user_id, action, details=""):
        self.local.log(user_id, action, details)

    def password_hash(self, password: str) -> str:
        return self.local.password_hash(password)

    def booking_overlap(self, room_id, arrival, departure, exclude_id=None):
        return self.local.booking_overlap(room_id, arrival, departure, exclude_id)

    def dashboard_stats(self, today: date | None = None):
        try:
            return self._request("GET", "/dashboard")
        except Exception:
            return self.local.dashboard_stats(today)

    def trial_balance(self, start=None, end=None):
        query = []
        if start:
            query.append(f"start={start}")
        if end:
            query.append(f"end={end}")
        path = "/reports/trial-balance" + ("?" + "&".join(query) if query else "")
        try:
            return self._request("GET", path).get("accounts", [])
        except Exception:
            return self.local.trial_balance(start, end)

    def backup(self, destination: str) -> str:
        return self.local.backup(destination)

    def restore(self, source: str) -> None:
        self.local.restore(source)


# ── how each local write is mirrored to the server ──────────────────────────
# Only statements in this table leave the building, so the API surface stays
# small and explicit rather than accepting arbitrary SQL.
def _room_payload(repo, params, cur):
    number, type_id, status, description, photo = params
    # room types travel by name: a local integer id means nothing to the server
    row = repo.local.conn.execute("SELECT name FROM room_types WHERE id=?", (type_id,)).fetchone()
    return "/rooms", {"room_number": number, "room_type_name": row["name"] if row else "Standard",
                      "status": status, "description": description, "photo_path": photo}


def _room_photo(repo, params, cur):
    photo, number = params
    return f"/rooms/{number}/photo", {"photo_path": photo}


def _guest_payload(repo, params, cur):
    (ref, full_name, gender, phone, email, nationality, address,
     id_type, id_number, emergency, created) = params
    return "/guests", {"guest_ref": ref, "full_name": full_name, "gender": gender, "phone": phone,
                       "email": email, "nationality": nationality, "address": address,
                       "id_type": id_type, "id_number": id_number, "emergency_contact": emergency}


def _housekeeping(repo, params, cur):
    cleaning, status, number = params
    return f"/rooms/{number}/housekeeping", {"cleaning_status": cleaning, "status": status}


def _maintenance(repo, params, cur):
    room_id, issue, status, requested_by, created = params
    return "/maintenance", {"room_id": str(room_id), "issue": issue,
                            "status": status, "requested_by": requested_by}


def _room_status(repo, params, cur):
    (room_id,) = params
    return f"/rooms/id/{room_id}/status", {"status": "Under Maintenance"}


def _user(repo, params, cur):
    username, pw_hash, full_name, role_id = params
    row = repo.local.conn.execute("SELECT name FROM roles WHERE id=?", (role_id,)).fetchone()
    return "/users", {"username": username, "password_hash": pw_hash,
                      "full_name": full_name, "role_name": row["name"] if row else "Receptionist"}


def _setting_website(repo, params, cur):
    (url,) = params
    return "/settings", {"key": "website_admin_url", "value": url}


def _setting(repo, params, cur):
    key, value = params
    return "/settings", {"key": key, "value": value}


WRITE_MIRRORS = {
    "insert_rooms_housekeeping": _room_payload,
    "update_rooms_photo": _room_photo,
    "insert_guests": _guest_payload,
    "update_rooms_housekeeping": _housekeeping,
    "insert_maintenance_requests_maintenance": _maintenance,
    "update_rooms_maintenance": _room_status,
    "insert_users_users": _user,
    "insert_settings": _setting_website,
    "insert_settings_2": _setting,
}


def _booking_payload(local, kwargs: dict) -> dict:
    """Translate the desk's vocabulary into the API's, in cents and natural keys."""
    guest = local.conn.execute("SELECT guest_ref FROM guests WHERE id=?", (kwargs.get("guest_id"),)).fetchone()
    room = local.conn.execute("SELECT room_number FROM rooms WHERE id=?", (kwargs.get("room_id"),)).fetchone()
    payload = {
        "arrival_date": kwargs.get("arrival") or kwargs.get("arrival_date"),
        "departure_date": kwargs.get("departure") or kwargs.get("departure_date"),
        "discount_cents": int(round(float(kwargs.get("discount") or 0) * 100)),
        "deposit_cents": int(round(float(kwargs.get("deposit") or 0) * 100)),
    }
    if guest:
        payload["guest_ref"] = guest["guest_ref"]
    if room:
        payload["room_number"] = room["room_number"]
    user = str(kwargs.get("user_id") or "")
    if len(user) == 36 and user.count("-") == 4:
        payload["user_id"] = user
    return payload
