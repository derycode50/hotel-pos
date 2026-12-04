"""The seam between the desktop app and whatever holds the data.

The interface is deliberately small and business-shaped: book a room, take a
payment, check someone in. It is not a table wrapper, so a different backend
can be dropped in without the screens noticing.

Three implementations exist:

  SqliteRepository    the local file the app has always used, still the default
  ApiRepository       the hotel's own Postgres server over HTTP, with an offline
                      queue so a dropped connection never blocks the desk
  FirebaseRepository  Firestore as the cloud of record, same offline queue, and
                      a tenant is a path rather than a column

Choose with the HOTEL_BACKEND environment variable (sqlite, api or firebase).
"""
from __future__ import annotations

import os
from abc import ABC, abstractmethod
from datetime import date
from typing import Any


class Repository(ABC):
    """Everything the interface is allowed to ask of the data layer."""

    # A screen sometimes reaches past the seam: it wants `db.conn` for a list
    # query, or a helper the seam has no business naming. Those calls go to the
    # local database, so wiring a backend in does not mean rewriting 45
    # statements in main.py first.
    def __getattr__(self, name: str):
        for attribute in ("local", "db"):
            target = self.__dict__.get(attribute)
            if target is not None:
                return getattr(target, name)
        raise AttributeError(f"{type(self).__name__!s} has no attribute {name!r}")

    # ── the screens' own queries, by name ──
    # The interface never writes SQL. It asks for a named result, and each
    # backend decides where that result comes from.
    @abstractmethod
    def q(self, name: str, params: tuple = ()): ...

    @abstractmethod
    def commit(self) -> None: ...

    @abstractmethod
    def rollback(self) -> None: ...

    # ── setup ──
    @abstractmethod
    def setting(self, key: str) -> str: ...

    @abstractmethod
    def log(self, user_id: str | None, action: str, details: str = "") -> None: ...

    @abstractmethod
    def password_hash(self, password: str) -> str: ...

    # ── reads ──
    @abstractmethod
    def dashboard_stats(self, today: date | None = None) -> dict: ...

    @abstractmethod
    def booking_overlap(self, room_id: str, arrival: str, departure: str, exclude_id: str | None = None) -> bool: ...

    @abstractmethod
    def trial_balance(self, start: date | None = None, end: date | None = None) -> list[dict]: ...

    # ── writes ──
    @abstractmethod
    def create_booking(self, **kwargs) -> dict: ...

    @abstractmethod
    def record_payment(self, **kwargs) -> dict: ...

    @abstractmethod
    def check_in(self, **kwargs) -> dict: ...

    @abstractmethod
    def checkout(self, **kwargs) -> dict: ...

    # ── housekeeping ──
    @abstractmethod
    def backup(self, destination: str) -> str: ...

    @abstractmethod
    def restore(self, source: str) -> None: ...

    # ── offline queue, if the backend has one ──
    def pending_writes(self) -> int:
        return 0

    def flush(self) -> int:
        return 0

    def pull(self) -> int:
        """Bring changes made on other terminals into the local copy."""
        return 0


# Every statement the screens use, in one place, so the SQL can be reviewed
# and ported to another engine without hunting through 1,600 lines of Tk code.
NAMED_QUERIES = {
    "select_users_users":
        "SELECT u.*, r.name role FROM users u JOIN roles r ON r.id=u.role_id WHERE u.username=? AND u.password_hash=? AND u.active=1",
    "select_maintenance_requests_open":
        "SELECT COUNT(*) FROM maintenance_requests WHERE status='Open'",
    "select_rooms_housekeeping":
        "SELECT COUNT(*) FROM rooms WHERE cleaning_status='Dirty' OR status='Dirty'",
    "select_payments_by_month":
        "SELECT substr(created_at,1,7) AS period,COALESCE(SUM(amount),0) AS total FROM payments WHERE status='Completed' AND substr(created_at,1,7)>=? AND substr(created_at,1,7)<=? GROUP BY substr(created_at,1,7)",
    "select_checkins_occupancy":
        "SELECT COUNT(DISTINCT c.room_id) FROM checkins c LEFT JOIN checkouts co ON co.booking_id=c.booking_id WHERE date(c.checked_in_at)<=? AND (co.checked_out_at IS NULL OR date(co.checked_out_at)>?)",
    "select_bookings_by_day":
        "SELECT substr(created_at,1,10) AS period,COUNT(*) AS total FROM bookings WHERE substr(created_at,1,10)>=? AND substr(created_at,1,10)<=? GROUP BY substr(created_at,1,10)",
    "select_payments_by_day":
        "SELECT substr(created_at,1,10) AS period,COALESCE(SUM(amount),0) AS total FROM payments WHERE status='Completed' AND substr(created_at,1,10)>=? AND substr(created_at,1,10)<=? GROUP BY substr(created_at,1,10)",
    "select_bookings":
        "SELECT b.booking_ref,g.full_name,r.room_number,b.arrival_date,b.departure_date,b.status FROM bookings b JOIN guests g ON g.id=b.guest_id LEFT JOIN rooms r ON r.id=b.room_id ORDER BY b.id DESC LIMIT 12",
    "select_rooms_housekeeping_2":
        "SELECT r.room_number,rt.name,r.status,r.cleaning_status,r.photo_path,r.description FROM rooms r JOIN room_types rt ON rt.id=r.room_type_id ORDER BY r.room_number",
    "select_rooms_housekeeping_3":
        "SELECT r.room_number,rt.name,r.status,r.cleaning_status,r.photo_path,r.description FROM rooms r JOIN room_types rt ON rt.id=r.room_type_id WHERE r.status=? ORDER BY r.room_number",
    "select_room_types":
        "SELECT id,name FROM room_types ORDER BY name",
    "insert_rooms_housekeeping":
        "INSERT INTO rooms(room_number,room_type_id,status,description,cleaning_status,photo_path) VALUES (?,?,?,?,'Ready',?)",
    "update_rooms_photo":
        "UPDATE rooms SET photo_path=? WHERE room_number=?",
    "select_rooms_photo":
        "SELECT photo_path FROM rooms WHERE room_number=?",
    "select_guests":
        "SELECT guest_ref,full_name,phone,email,nationality,id_type,id_number,created_at FROM guests WHERE full_name LIKE ? OR phone LIKE ? OR id_number LIKE ? ORDER BY id DESC",
    "select_guests_2":
        "SELECT id FROM guests WHERE phone=? AND phone<>''",
    "insert_guests":
        "INSERT INTO guests(guest_ref,full_name,gender,phone,email,nationality,address,id_type, id_number,emergency_contact,created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
    "select_bookings_2":
        "SELECT b.id,b.booking_ref,g.full_name,r.room_number,b.arrival_date,b.departure_date, b.status,b.rate,b.deposit FROM bookings b JOIN guests g ON g.id=b.guest_id LEFT JOIN rooms r ON r.id=b.room_id ORDER BY b.id DESC",
    "select_guests_3":
        "SELECT id,full_name FROM guests ORDER BY full_name",
    "select_room_types_2":
        "SELECT id,name,base_price FROM room_types ORDER BY name",
    "select_rooms":
        "SELECT r.id,r.room_number,rt.name FROM rooms r JOIN room_types rt ON rt.id=r.room_type_id WHERE r.status='Available' ORDER BY r.room_number",
    "select_bookings_3":
        "SELECT b.id,b.booking_ref,g.full_name,r.room_number,b.arrival_date,b.status FROM bookings b JOIN guests g ON g.id=b.guest_id LEFT JOIN rooms r ON r.id=b.room_id WHERE b.status='Confirmed' ORDER BY b.arrival_date",
    "select_bookings_4":
        "SELECT room_id FROM bookings WHERE id=?",
    "select_bookings_5":
        "SELECT b.id,b.booking_ref,g.full_name,r.room_number,b.departure_date,b.status FROM bookings b JOIN guests g ON g.id=b.guest_id LEFT JOIN rooms r ON r.id=b.room_id WHERE b.status='Checked In' ORDER BY b.departure_date",
    "select_payments":
        "SELECT p.id,p.receipt_number,g.full_name,p.amount,p.method,p.kind,p.status,p.created_at,u.username FROM payments p LEFT JOIN guests g ON g.id=p.guest_id LEFT JOIN users u ON u.id=p.processed_by ORDER BY p.id DESC",
    "select_payments_2":
        "SELECT p.receipt_number,p.amount,p.method,p.kind,p.created_at, g.full_name,g.phone,b.booking_ref FROM payments p LEFT JOIN guests g ON g.id=p.guest_id LEFT JOIN bookings b ON b.id=p.booking_id WHERE p.id=?",
    "select_bookings_6":
        "SELECT b.id,g.full_name FROM bookings b JOIN guests g ON g.id=b.guest_id WHERE b.status NOT IN ('Cancelled','Checked Out') ORDER BY b.id DESC",
    "select_rooms_housekeeping_4":
        "SELECT r.room_number,r.status,r.cleaning_status,r.description FROM rooms r WHERE r.cleaning_status IN ('Dirty','Cleaning') OR r.status='Dirty' ORDER BY r.room_number",
    "update_rooms_housekeeping":
        "UPDATE rooms SET cleaning_status=?, status=? WHERE room_number=?",
    "select_maintenance_requests_maintenance":
        "SELECT r.room_number,m.issue,m.status,m.created_at,m.resolved_at FROM maintenance_requests m JOIN rooms r ON r.id=m.room_id ORDER BY m.id DESC",
    "select_rooms_2":
        "SELECT id,room_number FROM rooms ORDER BY room_number",
    "insert_maintenance_requests_maintenance":
        "INSERT INTO maintenance_requests(room_id,issue,status,requested_by,created_at) VALUES (?,?,?,?,?)",
    "update_rooms_maintenance":
        "UPDATE rooms SET status='Under Maintenance' WHERE id=?",
    "select_rooms_housekeeping_5":
        "SELECT room_number,status,cleaning_status FROM rooms ORDER BY room_number",
    "select_payments_3":
        "SELECT b.booking_ref,g.full_name,b.rate, COALESCE((SELECT SUM(amount) FROM payments p WHERE p.booking_id=b.id AND p.status='Completed'),0) paid FROM bookings b JOIN guests g ON g.id=b.guest_id WHERE b.status!='Cancelled'",
    "select_payments_by_day_2":
        "SELECT receipt_number,amount,method,created_at FROM payments WHERE substr(created_at,1,10)=? AND status='Completed'",
    "select_payments_4":
        "SELECT receipt_number,amount,method,kind,status,created_at FROM payments WHERE status='Completed' ORDER BY id DESC",
    "insert_settings":
        "INSERT INTO settings(key,value) VALUES ('website_admin_url',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
    "select_users_roles":
        "SELECT u.id,u.username,u.full_name,r.name,u.active FROM users u JOIN roles r ON r.id=u.role_id ORDER BY u.username",
    "select_roles":
        "SELECT id,name FROM roles ORDER BY name",
    "insert_users_users":
        "INSERT INTO users(username,password_hash,full_name,role_id,active) VALUES (?,?,?,?,1)",
    "select_rows":
        "BEGIN",
    "insert_settings_2":
        "INSERT INTO settings(key,value) VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
}


def make_repository(db=None, db_path: str | None = None) -> Repository:
    """Pick the implementation the hotel is configured for.

    The default stays local SQLite. Nothing changes for an existing install
    until someone sets HOTEL_BACKEND and points it at a server or a project.
    """
    from hotel_app import Database

    backend = os.environ.get("HOTEL_BACKEND", "sqlite").strip().lower()
    local = db or (Database(db_path) if db_path else Database())

    if backend == "api":
        from api_repository import ApiRepository
        return ApiRepository(
            local=local,
            base_url=os.environ.get("HOTEL_API_URL", "http://127.0.0.1:8000"),
            token=os.environ.get("HOTEL_API_TOKEN", ""),
        )

    if backend == "firebase":
        from firebase_repository import FirebaseRepository
        return FirebaseRepository(
            local=local,
            project_id=os.environ.get("FIREBASE_PROJECT_ID", ""),
            credentials_path=os.environ.get("FIREBASE_CREDENTIALS", ""),
            tenant=os.environ.get("HOTEL_TENANT_ID", "default"),
        )

    from sqlite_repository import SqliteRepository
    return SqliteRepository(local)
