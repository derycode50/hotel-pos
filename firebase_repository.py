"""Firestore as the hotel's cloud of record, behind the same seam.

The desk keeps writing to its local SQLite file, so the till never waits on the
network. Every write is also queued in the outbox and pushed to Firestore when a
connection is available, and `pull()` brings back what the other terminals wrote.

Why Firestore and not the Postgres server in `backend/`:

  * nothing to host, patch or back up by hand;
  * the owner can read the books from a phone, through the Firebase console,
    without a server of ours in the path;
  * document ids here are the hotel's own references (guest_ref, booking_ref,
    receipt_number, room_number), so the identity mismatch that makes the
    Postgres mirror impossible to reconcile does not exist;
  * a tenant is a path, not a column: `hotels/{tenant}/bookings/{ref}`, so two
    branches can share one project without sharing one ledger.

What it is not: a place where the money rules are enforced. The desk still
decides whether a room is free and whether the books balance, exactly as it does
today, and Firestore stores the result. Moving those rules server-side means
Cloud Functions; see FIREBASE.md.

Configuration (environment):
  HOTEL_BACKEND=firebase
  FIREBASE_PROJECT_ID=your-project
  FIREBASE_CREDENTIALS=/path/to/service-account.json   (or GOOGLE_APPLICATION_CREDENTIALS)
  HOTEL_TENANT_ID=main-hotel                            (default: "default")
"""
from __future__ import annotations

import json
import os
from datetime import date, datetime, timezone

from repository import NAMED_QUERIES, Repository

OUTBOX = "sync_outbox"
CURSOR_KEY = "firebase_sync_cursor"


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _cents(value) -> int:
    """The desk keeps money as REAL; the cloud keeps it as whole cents."""
    try:
        return int(round(float(value or 0) * 100))
    except (TypeError, ValueError):
        return 0


def _row_dict(row) -> dict:
    return {k: row[k] for k in row.keys()}


class FirebaseRepository(Repository):
    """Local SQLite for speed, Firestore for reach."""

    def __init__(self, local, project_id: str | None = None,
                 credentials_path: str | None = None, tenant: str = "default",
                 client=None, timeout: float = 15.0):
        self.local = local
        self.project_id = project_id or os.environ.get("FIREBASE_PROJECT_ID", "")
        self.credentials_path = (
            credentials_path
            or os.environ.get("FIREBASE_CREDENTIALS")
            or os.environ.get("GOOGLE_APPLICATION_CREDENTIALS")
        )
        self.tenant = (tenant or os.environ.get("HOTEL_TENANT_ID") or "default").strip()
        self.timeout = timeout
        self._client = client

    # ── plumbing ─────────────────────────────────────────────────────────────
    @property
    def client(self):
        """Open the Firestore client on first use, not at import time.

        A desk with no credentials must still be able to open the app and take
        money; it simply queues its writes until someone configures the project.
        """
        if self._client is not None:
            return self._client
        import firebase_admin
        from firebase_admin import credentials, firestore

        if not firebase_admin._apps:
            if self.credentials_path:
                cred = credentials.Certificate(self.credentials_path)
            else:
                cred = credentials.ApplicationDefault()
            options = {"projectId": self.project_id} if self.project_id else {}
            firebase_admin.initialize_app(cred, options)
        self._client = firestore.client()
        return self._client

    def _path(self, collection: str) -> str:
        return f"hotels/{self.tenant}/{collection}"

    def _doc(self, collection: str, doc_id: str):
        return self.client.collection(self._path(collection)).document(str(doc_id))

    def _ensure_queue(self) -> None:
        self.local.conn.execute(
            f"""CREATE TABLE IF NOT EXISTS {OUTBOX} (
                    id INTEGER PRIMARY KEY,
                    op TEXT NOT NULL,
                    payload TEXT NOT NULL,
                    attempts INTEGER NOT NULL DEFAULT 0,
                    last_error TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    sent_at TEXT
                )"""
        )
        self.local.conn.commit()

    def _queue(self, collection: str, doc_id: str, data: dict) -> None:
        self._ensure_queue()
        self.local.conn.execute(
            f"INSERT INTO {OUTBOX}(op,payload,created_at) VALUES (?,?,?)",
            (f"fs:{collection}", json.dumps({"doc_id": str(doc_id), "data": data}, default=str), _now()),
        )
        self.local.conn.commit()

    # ── the seam ─────────────────────────────────────────────────────────────
    def q(self, name: str, params: tuple = ()):
        sql = NAMED_QUERIES.get(name)
        if sql is None:
            raise KeyError(f"unknown query: {name}")
        return self.local.conn.execute(sql, params)

    def commit(self) -> None:
        self.local.conn.commit()
        self.flush()

    def rollback(self) -> None:
        self.local.conn.rollback()

    def setting(self, key: str) -> str:
        return self.local.setting(key)

    def log(self, user_id, action, details=""):
        self.local.log(user_id, action, details)
        self._queue("audit", f"{_now()}-{action}", {
            "action": action, "details": details, "user_id": str(user_id or ""), "at": _now(),
        })

    def password_hash(self, password: str) -> str:
        return self.local.password_hash(password)

    def dashboard_stats(self, today: date | None = None):
        return self.local.dashboard_stats(today)

    def booking_overlap(self, room_id, arrival, departure, exclude_id=None):
        return self.local.booking_overlap(room_id, arrival, departure, exclude_id)

    def trial_balance(self, start=None, end=None):
        return self.local.trial_balance(start, end)

    def backup(self, destination: str) -> str:
        return self.local.backup(destination)

    def restore(self, source: str) -> None:
        self.local.restore(source)

    # ── writes: local first, then the cloud ──────────────────────────────────
    def create_booking(self, *args, **kwargs) -> dict:
        result = self.local.create_booking(*args, **kwargs)
        booking_id, ref = result[0], result[1]
        self._mirror_booking(booking_id, ref)
        self.flush()
        return result

    def record_payment(self, *args, **kwargs) -> dict:
        receipt = self.local.record_payment(*args, **kwargs)
        self._mirror_payment(receipt)
        self.flush()
        return receipt

    def check_in(self, *args, **kwargs) -> dict:
        result = self.local.check_in(*args, **kwargs)
        self._mirror_booking_status(args[0] if args else kwargs.get("booking_id"))
        self.flush()
        return result

    def checkout(self, *args, **kwargs) -> dict:
        result = self.local.checkout(*args, **kwargs)
        self._mirror_booking_status(args[0] if args else kwargs.get("booking_id"))
        self.flush()
        return result

    # ── document shapes ──────────────────────────────────────────────────────
    def _booking_row(self, booking_id):
        return self.local.conn.execute(
            """SELECT b.*, g.guest_ref, g.full_name, r.room_number, rt.name AS room_type_name
                 FROM bookings b
                 JOIN guests g ON g.id = b.guest_id
                 LEFT JOIN rooms r ON r.id = b.room_id
                 JOIN room_types rt ON rt.id = b.room_type_id
                WHERE b.id = ?""", (booking_id,)).fetchone()

    def _mirror_booking(self, booking_id, ref=None) -> None:
        row = self._booking_row(booking_id)
        if row is None:
            return
        self._queue("bookings", row["booking_ref"], {
            "booking_ref": row["booking_ref"],
            "guest_ref": row["guest_ref"],
            "guest_name": row["full_name"],
            "room_number": row["room_number"] or "",
            "room_type": row["room_type_name"],
            "arrival_date": row["arrival_date"],
            "departure_date": row["departure_date"],
            "status": row["status"],
            "rate_cents": _cents(row["rate"]),
            "discount_cents": _cents(row["discount"]),
            "deposit_cents": _cents(row["deposit"]),
            "updated_at": _now(),
        })
        self._mirror_guest(row["guest_ref"])
        if row["room_number"]:
            self._mirror_room(row["room_number"])
        self._mirror_latest_journal()

    def _mirror_booking_status(self, booking_id) -> None:
        row = self._booking_row(booking_id)
        if row is not None:
            self._mirror_booking(booking_id)

    def _mirror_guest(self, guest_ref: str) -> None:
        row = self.local.conn.execute("SELECT * FROM guests WHERE guest_ref = ?", (guest_ref,)).fetchone()
        if row is None:
            return
        self._queue("guests", guest_ref, {
            "guest_ref": row["guest_ref"], "full_name": row["full_name"],
            "phone": row["phone"] or "", "email": row["email"] or "",
            "nationality": row["nationality"] or "", "id_type": row["id_type"] or "",
            "id_number": row["id_number"] or "", "address": row["address"] or "",
            "emergency_contact": row["emergency_contact"] or "",
            "created_at": row["created_at"], "updated_at": _now(),
        })

    def _mirror_room(self, room_number: str) -> None:
        row = self.local.conn.execute(
            """SELECT r.*, rt.name AS room_type_name FROM rooms r
                 JOIN room_types rt ON rt.id = r.room_type_id
                WHERE r.room_number = ?""", (room_number,)).fetchone()
        if row is None:
            return
        self._queue("rooms", room_number, {
            "room_number": row["room_number"], "room_type": row["room_type_name"],
            "status": row["status"], "cleaning_status": row["cleaning_status"],
            "base_price_cents": _cents(
                self.local.conn.execute("SELECT base_price FROM room_types WHERE id = ?",
                                        (row["room_type_id"],)).fetchone()["base_price"]),
            "description": row["description"] or "", "updated_at": _now(),
        })

    def _mirror_payment(self, receipt: str) -> None:
        row = self.local.conn.execute(
            """SELECT p.*, b.booking_ref, g.guest_ref FROM payments p
                 LEFT JOIN bookings b ON b.id = p.booking_id
                 LEFT JOIN guests g ON g.id = p.guest_id
                WHERE p.receipt_number = ?""", (receipt,)).fetchone()
        if row is None:
            return
        self._queue("payments", row["receipt_number"], {
            "receipt_number": row["receipt_number"],
            "booking_ref": row["booking_ref"] or "",
            "guest_ref": row["guest_ref"] or "",
            "amount_cents": _cents(row["amount"]),
            "method": row["method"], "kind": row["kind"], "status": row["status"],
            "reference": row["reference"] or "", "created_at": row["created_at"],
            "updated_at": _now(),
        })
        self._mirror_latest_journal()

    def _mirror_latest_journal(self) -> None:
        """Mirror the newest double-entry posting, so the cloud has the ledger.

        The desk posts one entry per money event inside the same transaction as
        the business row, so the newest entry is the one just written. A desk is
        a single till operated by one person at a time; if that ever changes,
        this becomes a query by source_type and source_id.
        """
        entry = self.local.conn.execute(
            "SELECT * FROM journal_entries ORDER BY id DESC LIMIT 1").fetchone()
        if entry is None:
            return
        rows = self.local.conn.execute(
            "SELECT account_code, debit_cents, credit_cents FROM journal_lines WHERE entry_id = ?",
            (entry["id"],)).fetchall()
        self._queue("journal", entry["entry_number"], {
            "entry_number": entry["entry_number"],
            "source_type": entry["source_type"],
            "description": entry["description"],
            "posted_at": entry["posted_at"],
            "debit_total_cents": entry["debit_total_cents"],
            "credit_total_cents": entry["credit_total_cents"],
            "lines": [{"account": r["account_code"], "debit_cents": r["debit_cents"],
                       "credit_cents": r["credit_cents"]} for r in rows],
            "updated_at": _now(),
        })

    # ── the queue ────────────────────────────────────────────────────────────
    def pending_writes(self) -> int:
        self._ensure_queue()
        row = self.local.conn.execute(
            f"SELECT COUNT(*) AS n FROM {OUTBOX} WHERE sent_at IS NULL").fetchone()
        return row["n"]

    def failed_writes(self) -> list[dict]:
        self._ensure_queue()
        return [_row_dict(r) for r in self.local.conn.execute(
            f"SELECT * FROM {OUTBOX} WHERE sent_at IS NULL AND last_error <> '' ORDER BY id").fetchall()]

    def flush(self, max_attempts: int = 5) -> int:
        """Push queued writes. One poisoned document must not stop the till.

        The API mirror stops at the first failure, so a single rejected write
        silently blocks every write behind it. Here a document that keeps
        failing is set aside (visible in failed_writes) and the queue moves on.
        """
        self._ensure_queue()
        rows = self.local.conn.execute(
            f"SELECT * FROM {OUTBOX} WHERE sent_at IS NULL AND attempts < ? ORDER BY id",
            (max_attempts,)).fetchall()
        sent = 0
        for row in rows:
            collection = row["op"].split(":", 1)[1]
            payload = json.loads(row["payload"])
            try:
                self._doc(collection, payload["doc_id"]).set(payload["data"], merge=True)
            except Exception as exc:                     # network, rules, quota
                self.local.conn.execute(
                    f"UPDATE {OUTBOX} SET attempts = attempts + 1, last_error = ? WHERE id = ?",
                    (f"{type(exc).__name__}: {exc}"[:500], row["id"]))
                self.local.conn.commit()
                continue
            self.local.conn.execute(
                f"UPDATE {OUTBOX} SET sent_at = ?, last_error = '' WHERE id = ?", (_now(), row["id"]))
            self.local.conn.commit()
            sent += 1
        return sent

    # ── the pull ─────────────────────────────────────────────────────────────
    def pull(self) -> int:
        """Bring back what another terminal wrote, since the last cursor."""
        self._ensure_queue()
        since = self.local.setting(CURSOR_KEY) or "1970-01-01T00:00:00Z"
        try:
            since_dt = datetime.strptime(since, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
        except ValueError:
            since_dt = datetime(1970, 1, 1, tzinfo=timezone.utc)

        from google.cloud.firestore_v1.base_query import FieldFilter

        touched = 0
        conn = self.local.conn
        for collection, handler in (
            ("guests", self._merge_guest),
            ("rooms", self._merge_room),
            ("bookings", self._merge_booking),
            ("payments", self._merge_payment),
        ):
            docs = (self.client.collection(self._path(collection))
                    .where(filter=FieldFilter("updated_at", ">", since_dt)).stream())
            for doc in docs:
                data = doc.to_dict() or {}
                if handler(data):
                    touched += 1
        conn.commit()
        conn.execute(
            "INSERT INTO settings(key,value) VALUES (?,?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (CURSOR_KEY, _now()))
        conn.commit()
        return touched

    def _merge_guest(self, data: dict) -> bool:
        ref = data.get("guest_ref")
        if not ref:
            return False
        conn = self.local.conn
        existing = conn.execute("SELECT id FROM guests WHERE guest_ref = ?", (ref,)).fetchone()
        values = (data.get("full_name", ""), data.get("phone", ""), data.get("email", ""),
                  data.get("nationality", ""), data.get("address", ""), data.get("id_type", ""),
                  data.get("id_number", ""), data.get("emergency_contact", ""))
        if existing:
            conn.execute("""UPDATE guests SET full_name=?, phone=?, email=?, nationality=?,
                            address=?, id_type=?, id_number=?, emergency_contact=? WHERE guest_ref=?""",
                         values + (ref,))
        else:
            conn.execute("""INSERT INTO guests(guest_ref,full_name,phone,email,nationality,address,
                            id_type,id_number,emergency_contact,created_at)
                            VALUES (?,?,?,?,?,?,?,?,?,?)""",
                         (ref,) + values + (data.get("created_at") or _now(),))
        return True

    def _merge_room(self, data: dict) -> bool:
        number = data.get("room_number")
        if not number:
            return False
        conn = self.local.conn
        existing = conn.execute("SELECT id FROM rooms WHERE room_number = ?", (number,)).fetchone()
        if existing:
            conn.execute("UPDATE rooms SET status=?, cleaning_status=? WHERE room_number=?",
                         (data.get("status", "Available"), data.get("cleaning_status", "Clean"), number))
        else:
            # A room we have never seen: the type has to exist here already,
            # otherwise it is a room from a property this desk does not run.
            kind = conn.execute("SELECT id FROM room_types WHERE name = ?",
                                (data.get("room_type", ""),)).fetchone()
            if kind is None:
                return False
            conn.execute("""INSERT INTO rooms(room_number,room_type_id,status,description,cleaning_status)
                            VALUES (?,?,?,?,?)""",
                         (number, kind["id"], data.get("status", "Available"),
                          data.get("description", ""), data.get("cleaning_status", "Clean")))
        return True

    def _merge_booking(self, data: dict) -> bool:
        ref = data.get("booking_ref")
        if not ref:
            return False
        conn = self.local.conn
        existing = conn.execute("SELECT id FROM bookings WHERE booking_ref = ?", (ref,)).fetchone()
        if existing:
            # Status travels; the money on a booking is set once, at booking time.
            conn.execute("UPDATE bookings SET status=? WHERE booking_ref=?",
                         (data.get("status", "Confirmed"), ref))
            return True
        guest = conn.execute("SELECT id FROM guests WHERE guest_ref = ?", (data.get("guest_ref", ""),)).fetchone()
        room = conn.execute("SELECT id FROM rooms WHERE room_number = ?", (data.get("room_number", ""),)).fetchone()
        kind = conn.execute("SELECT id FROM room_types WHERE name = ?", (data.get("room_type", ""),)).fetchone()
        if guest is None or kind is None:
            return False
        conn.execute("""INSERT INTO bookings(booking_ref,guest_id,room_id,room_type_id,arrival_date,
                        departure_date,status,rate,discount,deposit,created_at)
                        VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                     (ref, guest["id"], room["id"] if room else None, kind["id"],
                      data.get("arrival_date", ""), data.get("departure_date", ""),
                      data.get("status", "Confirmed"), (data.get("rate_cents") or 0) / 100,
                      (data.get("discount_cents") or 0) / 100, (data.get("deposit_cents") or 0) / 100,
                      data.get("updated_at") or _now()))
        return True

    def _merge_payment(self, data: dict) -> bool:
        receipt = data.get("receipt_number")
        if not receipt:
            return False
        conn = self.local.conn
        if conn.execute("SELECT id FROM payments WHERE receipt_number = ?", (receipt,)).fetchone():
            return False
        booking = conn.execute("SELECT id, guest_id FROM bookings WHERE booking_ref = ?",
                               (data.get("booking_ref", ""),)).fetchone()
        guest = conn.execute("SELECT id FROM guests WHERE guest_ref = ?",
                             (data.get("guest_ref", ""),)).fetchone()
        conn.execute("""INSERT INTO payments(receipt_number,booking_id,guest_id,amount,method,kind,
                        reference,status,created_at) VALUES (?,?,?,?,?,?,?,?,?)""",
                     (receipt, booking["id"] if booking else None,
                      booking["guest_id"] if booking else (guest["id"] if guest else None),
                      (data.get("amount_cents") or 0) / 100, data.get("method", "Cash"),
                      data.get("kind", "Payment"), data.get("reference", ""),
                      data.get("status", "Completed"), data.get("created_at") or _now()))
        return True
