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
        payload = {**kwargs}
        for key in ("arrival_date", "departure_date"):
            if isinstance(payload.get(key), (date, datetime)):
                payload[key] = payload[key].isoformat()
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
