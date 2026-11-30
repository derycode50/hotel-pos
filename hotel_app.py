import sqlite3
import tkinter as tk
from tkinter import ttk, messagebox, filedialog
from datetime import date, datetime, timedelta
from decimal import Decimal
import hashlib
import os
import shutil
import csv


APP_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(APP_DIR, "hotel.db")


def money(value):
    return Decimal(str(value or 0)).quantize(Decimal("0.01"))


class Database:
    def __init__(self, path=DB_PATH):
        self.path = path
        self.conn = sqlite3.connect(path)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys = ON")
        self.init_schema()

    def init_schema(self):
        self.conn.executescript("""
        CREATE TABLE IF NOT EXISTS roles (
            id INTEGER PRIMARY KEY, name TEXT UNIQUE NOT NULL
        );
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY,
            username TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL,
            full_name TEXT NOT NULL,
            role_id INTEGER NOT NULL REFERENCES roles(id),
            active INTEGER NOT NULL DEFAULT 1
        );
        CREATE TABLE IF NOT EXISTS guests (
            id INTEGER PRIMARY KEY,
            guest_ref TEXT UNIQUE,
            full_name TEXT NOT NULL,
            gender TEXT,
            phone TEXT,
            email TEXT,
            nationality TEXT,
            address TEXT,
            id_type TEXT,
            id_number TEXT,
            emergency_contact TEXT,
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS room_types (
            id INTEGER PRIMARY KEY,
            name TEXT UNIQUE NOT NULL,
            base_price REAL NOT NULL,
            capacity INTEGER NOT NULL,
            facilities TEXT
        );
        CREATE TABLE IF NOT EXISTS rooms (
            id INTEGER PRIMARY KEY,
            room_number TEXT UNIQUE NOT NULL,
            room_type_id INTEGER NOT NULL REFERENCES room_types(id),
            status TEXT NOT NULL DEFAULT 'Available',
            description TEXT,
            cleaning_status TEXT NOT NULL DEFAULT 'Ready',
            photo_path TEXT
        );
        CREATE TABLE IF NOT EXISTS bookings (
            id INTEGER PRIMARY KEY,
            booking_ref TEXT UNIQUE NOT NULL,
            guest_id INTEGER NOT NULL REFERENCES guests(id),
            room_id INTEGER REFERENCES rooms(id),
            room_type_id INTEGER NOT NULL REFERENCES room_types(id),
            arrival_date TEXT NOT NULL,
            departure_date TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'Confirmed',
            rate REAL NOT NULL,
            discount REAL NOT NULL DEFAULT 0,
            deposit REAL NOT NULL DEFAULT 0,
            created_by INTEGER REFERENCES users(id),
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS checkins (
            id INTEGER PRIMARY KEY,
            booking_id INTEGER UNIQUE NOT NULL REFERENCES bookings(id),
            room_id INTEGER NOT NULL REFERENCES rooms(id),
            checked_in_at TEXT NOT NULL,
            checked_in_by INTEGER REFERENCES users(id)
        );
        CREATE TABLE IF NOT EXISTS checkouts (
            id INTEGER PRIMARY KEY,
            booking_id INTEGER UNIQUE NOT NULL REFERENCES bookings(id),
            room_id INTEGER NOT NULL REFERENCES rooms(id),
            checked_out_at TEXT NOT NULL,
            checked_out_by INTEGER REFERENCES users(id)
        );
        CREATE TABLE IF NOT EXISTS payments (
            id INTEGER PRIMARY KEY,
            receipt_number TEXT UNIQUE NOT NULL,
            booking_id INTEGER REFERENCES bookings(id),
            guest_id INTEGER REFERENCES guests(id),
            amount REAL NOT NULL,
            method TEXT NOT NULL,
            kind TEXT NOT NULL DEFAULT 'Payment',
            reference TEXT,
            status TEXT NOT NULL DEFAULT 'Completed',
            processed_by INTEGER REFERENCES users(id),
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS invoices (
            id INTEGER PRIMARY KEY,
            invoice_number TEXT UNIQUE NOT NULL,
            booking_id INTEGER NOT NULL REFERENCES bookings(id),
            guest_id INTEGER NOT NULL REFERENCES guests(id),
            subtotal REAL NOT NULL,
            tax REAL NOT NULL DEFAULT 0,
            total REAL NOT NULL,
            paid REAL NOT NULL DEFAULT 0,
            balance REAL NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS invoice_items (
            id INTEGER PRIMARY KEY,
            invoice_id INTEGER NOT NULL REFERENCES invoices(id),
            description TEXT NOT NULL,
            quantity INTEGER NOT NULL DEFAULT 1,
            unit_price REAL NOT NULL,
            amount REAL NOT NULL
        );
        CREATE TABLE IF NOT EXISTS services (
            id INTEGER PRIMARY KEY,
            name TEXT UNIQUE NOT NULL,
            price REAL NOT NULL,
            active INTEGER NOT NULL DEFAULT 1
        );
        CREATE TABLE IF NOT EXISTS service_charges (
            id INTEGER PRIMARY KEY,
            booking_id INTEGER NOT NULL REFERENCES bookings(id),
            service_id INTEGER NOT NULL REFERENCES services(id),
            quantity INTEGER NOT NULL DEFAULT 1,
            amount REAL NOT NULL,
            charged_at TEXT NOT NULL,
            charged_by INTEGER REFERENCES users(id)
        );
        CREATE TABLE IF NOT EXISTS housekeeping_tasks (
            id INTEGER PRIMARY KEY,
            room_id INTEGER NOT NULL REFERENCES rooms(id),
            status TEXT NOT NULL DEFAULT 'Dirty',
            assigned_to INTEGER REFERENCES users(id),
            notes TEXT,
            updated_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS maintenance_requests (
            id INTEGER PRIMARY KEY,
            room_id INTEGER NOT NULL REFERENCES rooms(id),
            issue TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'Open',
            requested_by INTEGER REFERENCES users(id),
            resolved_by INTEGER REFERENCES users(id),
            created_at TEXT NOT NULL,
            resolved_at TEXT
        );
        CREATE TABLE IF NOT EXISTS settings (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS audit_logs (
            id INTEGER PRIMARY KEY,
            user_id INTEGER REFERENCES users(id),
            action TEXT NOT NULL,
            details TEXT,
            created_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_booking_dates ON bookings(room_id, arrival_date, departure_date);
        CREATE INDEX IF NOT EXISTS idx_payments_booking ON payments(booking_id);
        CREATE INDEX IF NOT EXISTS idx_guest_name ON guests(full_name);
        """)
        self.seed()
        self.conn.commit()

    @staticmethod
    def password_hash(password):
        return hashlib.sha256(password.encode("utf-8")).hexdigest()

    def seed(self):
        for name in ("Administrator", "Hotel Manager", "Receptionist", "Cashier", "Housekeeping Staff"):
            self.conn.execute("INSERT OR IGNORE INTO roles(name) VALUES (?)", (name,))
        admin = self.conn.execute("SELECT id FROM users WHERE username='admin'").fetchone()
        if not admin:
            role = self.conn.execute("SELECT id FROM roles WHERE name='Administrator'").fetchone()
            self.conn.execute(
                "INSERT INTO users(username,password_hash,full_name,role_id,active) VALUES (?,?,?,?,1)",
                ("admin", self.password_hash("admin123"), "System Administrator", role["id"]),
            )
        defaults = {
            "hotel_name": "Derycode Hotel",
            "business_legal_name": "",
            "hotel_address": "Kampala, Uganda",
            "hotel_phone": "",
            "hotel_email": "",
            "website": "",
            "website_admin_url": "",
            "business_registration": "",
            "tax_id": "",
            "logo_path": "",
            "currency": "UGX",
            "tax_rate": "0",
            "check_in_time": "14:00",
            "check_out_time": "11:00",
            "theme": "Warm Luxury",
        }
        for key, value in defaults.items():
            self.conn.execute("INSERT OR IGNORE INTO settings(key,value) VALUES (?,?)", (key, value))
        if not self.conn.execute(
            "SELECT 1 FROM settings WHERE key='warm_luxury_theme_migration'"
        ).fetchone():
            self.conn.execute(
                "UPDATE settings SET value='Warm Luxury' WHERE key='theme' AND value='Ocean'"
            )
            self.conn.execute(
                "INSERT INTO settings(key,value) VALUES ('warm_luxury_theme_migration','1')"
            )
        if self.conn.execute("SELECT COUNT(*) FROM room_types").fetchone()[0] == 0:
            types = [
                ("Standard Single", 80000, 1, "Single bed"),
                ("Standard Double", 120000, 2, "Double bed"),
                ("Twin Room", 140000, 2, "Two beds"),
                ("Deluxe Room", 180000, 2, "Air conditioning, TV"),
                ("Executive Room", 220000, 2, "Lounge, TV, Wi-Fi"),
                ("Suite", 300000, 4, "Living room, Wi-Fi"),
                ("Family Room", 250000, 5, "Family facilities"),
            ]
            self.conn.executemany(
                "INSERT INTO room_types(name,base_price,capacity,facilities) VALUES (?,?,?,?)", types
            )

    def log(self, user_id, action, details=""):
        self.conn.execute(
            "INSERT INTO audit_logs(user_id,action,details,created_at) VALUES (?,?,?,?)",
            (user_id, action, details, datetime.now().isoformat(timespec="seconds")),
        )
        self.conn.commit()

    def backup(self, destination):
        os.makedirs(destination, exist_ok=True)
        name = f"hotel-backup-{datetime.now().strftime('%Y%m%d-%H%M%S')}.db"
        path = os.path.join(destination, name)
        with sqlite3.connect(path) as target:
            self.conn.backup(target)
        return path

    def restore(self, source):
        if not os.path.isfile(source):
            raise ValueError("The selected backup file does not exist.")
        with sqlite3.connect(source) as source_conn:
            result = source_conn.execute("PRAGMA integrity_check").fetchone()
            if not result or result[0] != "ok":
                raise ValueError("Backup integrity check failed.")
            source_conn.backup(self.conn)
        self.conn.execute("PRAGMA foreign_keys = ON")

    def booking_overlap(self, room_id, arrival, departure, exclude_id=None):
        sql = """
            SELECT id FROM bookings
            WHERE room_id=? AND status NOT IN ('Cancelled','Checked Out')
              AND date(?) < date(departure_date) AND date(?) > date(arrival_date)
        """
        params = [room_id, arrival, departure]
        if exclude_id:
            sql += " AND id <> ?"
            params.append(exclude_id)
        return self.conn.execute(sql, params).fetchone()

    @staticmethod
    def new_receipt_number(booking_id):
        timestamp = datetime.now().strftime("%Y%m%d%H%M%S%f")
        return f"RCPT-{timestamp}-{booking_id}"

    def record_payment(self, booking_id, user_id, amount, payment_method):
        booking = self.conn.execute(
            "SELECT guest_id,status FROM bookings WHERE id=?", (booking_id,)
        ).fetchone()
        if not booking:
            raise ValueError("Booking not found.")
        if booking["status"] in ("Cancelled", "Checked Out"):
            raise ValueError("Payments cannot be recorded for this booking.")
        value = money(amount)
        if not value.is_finite() or value <= 0:
            raise ValueError("Amount must be greater than zero.")
        method = payment_method.strip()
        if not method:
            raise ValueError("Select a payment method.")

        receipt = self.new_receipt_number(booking_id)
        created_at = datetime.now().isoformat(timespec="seconds")
        self.conn.execute("BEGIN")
        try:
            self.conn.execute(
                """INSERT INTO payments(receipt_number,booking_id,guest_id,amount,method,kind,
                   status,processed_by,created_at) VALUES (?,?,?,?,?,'Payment','Completed',?,?)""",
                (receipt, booking_id, booking["guest_id"], float(value), method, user_id, created_at),
            )
            self.conn.execute(
                "INSERT INTO audit_logs(user_id,action,details,created_at) VALUES (?,?,?,?)",
                (user_id, "RECORD_PAYMENT", f"{receipt}: {value}", created_at),
            )
            self.conn.commit()
        except Exception:
            self.conn.rollback()
            raise
        return receipt

    def create_booking(self, guest_id, room_type_id, room_id, arrival, departure,
                       discount, deposit, user_id):
        arrival_date = date.fromisoformat(arrival)
        departure_date = date.fromisoformat(departure)
        if departure_date <= arrival_date:
            raise ValueError("Departure date must be after arrival date.")
        if room_id:
            if self.booking_overlap(room_id, arrival, departure):
                raise ValueError("The selected room is already reserved for these dates.")
        else:
            available = self.conn.execute(
                "SELECT id FROM rooms WHERE room_type_id=? AND status='Available'",
                (room_type_id,),
            ).fetchall()
            room_id = None
            for room in available:
                if not self.booking_overlap(room["id"], arrival, departure):
                    room_id = room["id"]
                    break
            if not room_id:
                raise ValueError("No room of this type is available for these dates.")
        rt = self.conn.execute("SELECT base_price FROM room_types WHERE id=?", (room_type_id,)).fetchone()
        nights = (departure_date - arrival_date).days
        gross = money(rt["base_price"]) * nights
        discount_amount = money(discount)
        if discount_amount < 0 or discount_amount > gross:
            raise ValueError("Discount is invalid.")
        self.conn.execute("BEGIN")
        try:
            ref = f"BK-{datetime.now().strftime('%Y%m%d%H%M%S')}-{guest_id}"
            rate = float(gross - discount_amount)
            cursor = self.conn.execute(
                """INSERT INTO bookings(booking_ref,guest_id,room_id,room_type_id,arrival_date,
                   departure_date,status,rate,discount,deposit,created_by,created_at)
                   VALUES (?,?,?,?,?,?, 'Confirmed',?,?,?,?,?)""",
                (ref, guest_id, room_id, room_type_id, arrival, departure,
                 float(rate), float(discount_amount), float(deposit), user_id,
                 datetime.now().isoformat(timespec="seconds")),
            )
            booking_id = cursor.lastrowid
            if money(deposit) > 0:
                receipt = self.new_receipt_number(booking_id)
                self.conn.execute(
                    """INSERT INTO payments(receipt_number,booking_id,guest_id,amount,method,kind,
                       status,processed_by,created_at) VALUES (?,?,?,?,'Cash','Deposit',
                       'Completed',?,?)""",
                    (receipt, booking_id, guest_id, float(deposit), user_id,
                     datetime.now().isoformat(timespec="seconds")),
                )
            self.conn.execute("UPDATE rooms SET status='Reserved' WHERE id=?", (room_id,))
            self.log(user_id, "CREATE_BOOKING", f"Booking {ref}")
            self.conn.commit()
            return cursor.lastrowid, ref
        except Exception:
            self.conn.rollback()
            raise

    def check_in(self, booking_id, room_id, user_id):
        booking = self.conn.execute("SELECT * FROM bookings WHERE id=?", (booking_id,)).fetchone()
        if not booking:
            raise ValueError("Booking not found.")
        if booking["status"] == "Cancelled":
            raise ValueError("Cancelled bookings cannot be checked in.")
        if self.conn.execute("SELECT id FROM checkins WHERE booking_id=?", (booking_id,)).fetchone():
            raise ValueError("This booking is already checked in.")
        overlap = self.booking_overlap(room_id, booking["arrival_date"], booking["departure_date"], booking_id)
        if overlap:
            raise ValueError("Room has a conflicting booking.")
        self.conn.execute("BEGIN")
        try:
            self.conn.execute(
                "INSERT INTO checkins(booking_id,room_id,checked_in_at,checked_in_by) VALUES (?,?,?,?)",
                (booking_id, room_id, datetime.now().isoformat(timespec="seconds"), user_id),
            )
            self.conn.execute("UPDATE bookings SET status='Checked In', room_id=? WHERE id=?", (room_id, booking_id))
            self.conn.execute("UPDATE rooms SET status='Occupied' WHERE id=?", (room_id,))
            self.log(user_id, "CHECK_IN", f"Booking ID {booking_id}")
            self.conn.commit()
        except Exception:
            self.conn.rollback()
            raise

    def checkout(self, booking_id, user_id, final_payment, payment_method):
        booking = self.conn.execute("SELECT * FROM bookings WHERE id=?", (booking_id,)).fetchone()
        if not booking:
            raise ValueError("Booking not found.")
        if self.conn.execute("SELECT id FROM checkouts WHERE booking_id=?", (booking_id,)).fetchone():
            raise ValueError("This booking is already checked out.")
        nights = (date.fromisoformat(booking["departure_date"]) -
                  date.fromisoformat(booking["arrival_date"])).days
        service_total = self.conn.execute(
            "SELECT COALESCE(SUM(amount),0) FROM service_charges WHERE booking_id=?", (booking_id,)
        ).fetchone()[0]
        accommodation = money(booking["rate"])
        subtotal = accommodation + money(service_total)
        tax_rate = money(self.setting("tax_rate")) / money(100)
        tax = subtotal * tax_rate
        total = subtotal + tax
        paid = money(self.conn.execute(
            "SELECT COALESCE(SUM(amount),0) FROM payments WHERE booking_id=? AND status='Completed'",
            (booking_id,),
        ).fetchone()[0])
        balance_before = total - paid
        final = money(final_payment)
        if final < balance_before:
            raise ValueError(
                f"Unpaid balance of {self.setting('currency')} {balance_before} must not be silently discarded."
            )
        self.conn.execute("BEGIN")
        try:
            if final > 0:
                receipt = self.new_receipt_number(booking_id)
                self.conn.execute(
                    """INSERT INTO payments(receipt_number,booking_id,guest_id,amount,method,kind,status,
                       processed_by,created_at) VALUES (?,?,?,?,?,'Payment','Completed',?,?)""",
                    (receipt, booking_id, booking["guest_id"], float(final), payment_method,
                     user_id, datetime.now().isoformat(timespec="seconds")),
                )
            paid += final
            invoice_number = f"INV-{datetime.now().strftime('%Y%m%d%H%M%S')}"
            invoice = self.conn.execute(
                """INSERT INTO invoices(invoice_number,booking_id,guest_id,subtotal,tax,total,paid,balance,created_at)
                   VALUES (?,?,?,?,?,?,?,?,?)""",
                (invoice_number, booking_id, booking["guest_id"], float(subtotal), float(tax),
                 float(total), float(paid), float(max(money(0), total-paid)),
                 datetime.now().isoformat(timespec="seconds")),
            )
            self.conn.execute(
                "INSERT INTO invoice_items(invoice_id,description,quantity,unit_price,amount) VALUES (?,?,?,?,?)",
                (invoice.lastrowid, "Accommodation", nights, float(accommodation / nights), float(accommodation)),
            )
            if money(service_total) > 0:
                self.conn.execute(
                    "INSERT INTO invoice_items(invoice_id,description,quantity,unit_price,amount) VALUES (?,?,?,?,?)",
                    (invoice.lastrowid, "Additional hotel services", 1, float(service_total), float(service_total)),
                )
            room_id = booking["room_id"]
            self.conn.execute(
                "INSERT INTO checkouts(booking_id,room_id,checked_out_at,checked_out_by) VALUES (?,?,?,?)",
                (booking_id, room_id, datetime.now().isoformat(timespec="seconds"), user_id),
            )
            self.conn.execute("UPDATE bookings SET status='Checked Out' WHERE id=?", (booking_id,))
            self.conn.execute(
                "UPDATE rooms SET status='Dirty', cleaning_status='Dirty' WHERE id=?", (room_id,)
            )
            self.log(user_id, "CHECK_OUT", f"Booking ID {booking_id}")
            self.conn.commit()
            return {"invoice": invoice_number, "subtotal": subtotal, "tax": tax,
                    "total": total, "paid": paid, "balance": max(money(0), total-paid)}
        except Exception:
            self.conn.rollback()
            raise

    def setting(self, key):
        row = self.conn.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
        return row["value"] if row else ""

    def dashboard_stats(self, today=None):
        today = today or date.today().isoformat()
        month_start = today[:8] + "01"
        counts = self.conn.execute(
            """SELECT COUNT(*) AS total,
                      SUM(status='Occupied') AS occupied,
                      SUM(status='Available') AS available,
                      SUM(status='Reserved') AS reserved
               FROM rooms"""
        ).fetchone()
        total_rooms = counts["total"] or 0
        occupied = counts["occupied"] or 0
        tax_rate = money(self.setting("tax_rate")) / money(100)
        outstanding = money(0)
        balances = self.conn.execute(
            """SELECT b.rate,
                      COALESCE((SELECT SUM(sc.amount) FROM service_charges sc
                                WHERE sc.booking_id=b.id),0) AS services,
                      (SELECT i.total FROM invoices i WHERE i.booking_id=b.id
                       ORDER BY i.id DESC LIMIT 1) AS invoice_total,
                      COALESCE((SELECT SUM(p.amount) FROM payments p
                                WHERE p.booking_id=b.id AND p.status='Completed'),0) AS paid
               FROM bookings b WHERE b.status!='Cancelled'"""
        ).fetchall()
        for booking in balances:
            subtotal = money(booking["rate"]) + money(booking["services"])
            total = money(booking["invoice_total"]) if booking["invoice_total"] is not None else \
                money(subtotal + subtotal * tax_rate)
            outstanding += max(money(0), total - money(booking["paid"]))

        revenue = self.conn.execute(
            """SELECT COALESCE(SUM(amount),0) FROM payments
               WHERE status='Completed' AND substr(created_at,1,10)=?""",
            (today,),
        ).fetchone()[0]
        month_revenue = self.conn.execute(
            """SELECT COALESCE(SUM(amount),0) FROM payments
               WHERE status='Completed' AND substr(created_at,1,10)>=?
                 AND substr(created_at,1,10)<=?""",
            (month_start, today),
        ).fetchone()[0]
        arrivals = self.conn.execute(
            """SELECT COUNT(*) FROM bookings WHERE arrival_date=?
               AND status IN ('Confirmed','Checked In')""",
            (today,),
        ).fetchone()[0]
        departures = self.conn.execute(
            """SELECT COUNT(*) FROM bookings WHERE departure_date=?
               AND status IN ('Confirmed','Checked In')""",
            (today,),
        ).fetchone()[0]
        return {
            "total_rooms": total_rooms,
            "occupied": occupied,
            "available": counts["available"] or 0,
            "reserved": counts["reserved"] or 0,
            "occupancy": round(occupied * 100 / total_rooms) if total_rooms else 0,
            "arrivals": arrivals,
            "departures": departures,
            "revenue_today": money(revenue),
            "revenue_month": money(month_revenue),
            "outstanding": outstanding,
        }
