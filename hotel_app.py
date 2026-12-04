import sqlite3
import tkinter as tk
from tkinter import ttk, messagebox, filedialog
from datetime import date, datetime, timedelta
from decimal import Decimal
import hashlib
import os
import shutil
import csv
from uuid import uuid4


APP_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(APP_DIR, "hotel.db")


def money(value):
    return Decimal(str(value or 0)).quantize(Decimal("0.01"))


class Database:
    def __init__(self, path=DB_PATH):
        self.path = path
        self.conn = sqlite3.connect(path, timeout=30)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys = ON")
        self.conn.execute("PRAGMA busy_timeout = 30000")
        self.conn.execute("PRAGMA journal_mode = WAL")
        self.conn.execute("PRAGMA synchronous = FULL")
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
        CREATE TABLE IF NOT EXISTS accounts (
            code TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            account_type TEXT NOT NULL CHECK(
                account_type IN ('Asset','Liability','Equity','Revenue','Expense')
            ),
            active INTEGER NOT NULL DEFAULT 1
        );
        CREATE TABLE IF NOT EXISTS journal_entries (
            id INTEGER PRIMARY KEY,
            entry_number TEXT NOT NULL UNIQUE,
            source_type TEXT NOT NULL,
            source_id INTEGER NOT NULL,
            booking_id INTEGER REFERENCES bookings(id),
            description TEXT NOT NULL,
            posted_at TEXT NOT NULL,
            posted_by INTEGER REFERENCES users(id),
            debit_total_cents INTEGER NOT NULL CHECK(debit_total_cents > 0),
            credit_total_cents INTEGER NOT NULL
                CHECK(credit_total_cents = debit_total_cents),
            UNIQUE(source_type, source_id)
        );
        CREATE TABLE IF NOT EXISTS journal_lines (
            id INTEGER PRIMARY KEY,
            entry_id INTEGER NOT NULL REFERENCES journal_entries(id),
            account_code TEXT NOT NULL REFERENCES accounts(code),
            debit_cents INTEGER NOT NULL DEFAULT 0 CHECK(debit_cents >= 0),
            credit_cents INTEGER NOT NULL DEFAULT 0 CHECK(credit_cents >= 0),
            CHECK(
                (debit_cents > 0 AND credit_cents = 0)
                OR (credit_cents > 0 AND debit_cents = 0)
            )
        );
        CREATE INDEX IF NOT EXISTS idx_booking_dates ON bookings(room_id, arrival_date, departure_date);
        CREATE INDEX IF NOT EXISTS idx_payments_booking ON payments(booking_id);
        CREATE INDEX IF NOT EXISTS idx_guest_name ON guests(full_name);
        CREATE INDEX IF NOT EXISTS idx_journal_lines_account ON journal_lines(account_code);
        CREATE INDEX IF NOT EXISTS idx_journal_entries_booking ON journal_entries(booking_id);
        CREATE TRIGGER IF NOT EXISTS prevent_journal_entry_update
        BEFORE UPDATE ON journal_entries
        BEGIN SELECT RAISE(ABORT, 'Posted journal entries are immutable.'); END;
        CREATE TRIGGER IF NOT EXISTS prevent_journal_entry_delete
        BEFORE DELETE ON journal_entries
        BEGIN SELECT RAISE(ABORT, 'Posted journal entries cannot be deleted.'); END;
        CREATE TRIGGER IF NOT EXISTS prevent_journal_line_update
        BEFORE UPDATE ON journal_lines
        BEGIN SELECT RAISE(ABORT, 'Posted journal lines are immutable.'); END;
        CREATE TRIGGER IF NOT EXISTS prevent_journal_line_delete
        BEFORE DELETE ON journal_lines
        BEGIN SELECT RAISE(ABORT, 'Posted journal lines cannot be deleted.'); END;
        """)
        self.seed()
        self.conn.commit()

    @staticmethod
    def password_hash(password):
        return hashlib.sha256(password.encode("utf-8")).hexdigest()

    def seed(self):
        for name in (
            "Administrator", "Hotel Manager", "Receptionist", "Cashier",
            "Accountant", "Housekeeping Staff",
        ):
            self.conn.execute("INSERT OR IGNORE INTO roles(name) VALUES (?)", (name,))
        self.conn.executemany(
            """INSERT OR IGNORE INTO accounts(code,name,account_type) VALUES (?,?,?)""",
            (
                ("1000", "Payment clearing", "Asset"),
                ("1100", "Accounts receivable", "Asset"),
                ("2100", "Guest deposits", "Liability"),
                ("2200", "Tax payable", "Liability"),
                ("4000", "Accommodation revenue", "Revenue"),
                ("4100", "Hotel services revenue", "Revenue"),
            ),
        )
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

    def _begin(self):
        """Start a write transaction, unless the caller already opened one.

        sqlite3 refuses BEGIN inside a transaction, so a screen that wrote a row
        and then called one of the money methods crashed with OperationalError.
        """
        if not self.conn.in_transaction:
            self.conn.execute("BEGIN IMMEDIATE")

    def log(self, user_id, action, details=""):
        transaction_active = self.conn.in_transaction
        self.conn.execute(
            "INSERT INTO audit_logs(user_id,action,details,created_at) VALUES (?,?,?,?)",
            (user_id, action, details, datetime.now().isoformat(timespec="seconds")),
        )
        if not transaction_active:
            self.conn.commit()

    @staticmethod
    def _cents(value):
        amount = money(value)
        if not amount.is_finite():
            raise ValueError("Journal amounts must be finite.")
        return int(amount * 100)

    def post_journal_entry(self, source_type, source_id, booking_id, description,
                           lines, user_id, posted_at=None):
        if not source_type or not description:
            raise ValueError("Journal source and description are required.")
        normalized_lines = []
        total_debits = 0
        total_credits = 0
        for account_code, debit, credit in lines:
            debit_cents = self._cents(debit)
            credit_cents = self._cents(credit)
            if (debit_cents > 0) == (credit_cents > 0):
                raise ValueError("Each journal line must contain either a debit or a credit.")
            account = self.conn.execute(
                "SELECT active FROM accounts WHERE code=?", (account_code,)
            ).fetchone()
            if not account or not account["active"]:
                raise ValueError(f"Account {account_code} is missing or inactive.")
            normalized_lines.append((account_code, debit_cents, credit_cents))
            total_debits += debit_cents
            total_credits += credit_cents
        if len(normalized_lines) < 2 or total_debits == 0 or total_debits != total_credits:
            raise ValueError("Journal entry must contain at least two lines with equal debits and credits.")

        timestamp = posted_at or datetime.now().isoformat(timespec="seconds")
        transaction_active = self.conn.in_transaction
        if transaction_active:
            self.conn.execute("SAVEPOINT post_journal_entry")
        else:
            self.conn.execute("BEGIN IMMEDIATE")
        try:
            existing = self.conn.execute(
                "SELECT 1 FROM journal_entries WHERE source_type=? AND source_id=?",
                (source_type, source_id),
            ).fetchone()
            if existing:
                raise ValueError("This source transaction has already been posted.")
            entry_number = f"JE-{source_type.upper()}-{source_id}"
            cursor = self.conn.execute(
                """INSERT INTO journal_entries(
                       entry_number,source_type,source_id,booking_id,description,posted_at,posted_by,
                       debit_total_cents,credit_total_cents
                   ) VALUES (?,?,?,?,?,?,?,?,?)""",
                (entry_number, source_type, source_id, booking_id, description, timestamp,
                 user_id, total_debits, total_credits),
            )
            self.conn.executemany(
                """INSERT INTO journal_lines(entry_id,account_code,debit_cents,credit_cents)
                   VALUES (?,?,?,?)""",
                [
                    (cursor.lastrowid, account_code, debit_cents, credit_cents)
                    for account_code, debit_cents, credit_cents in normalized_lines
                ],
            )
            self.log(user_id, "POST_JOURNAL_ENTRY", entry_number)
            if transaction_active:
                self.conn.execute("RELEASE SAVEPOINT post_journal_entry")
            else:
                self.conn.commit()
        except Exception:
            if transaction_active:
                self.conn.execute("ROLLBACK TO SAVEPOINT post_journal_entry")
                self.conn.execute("RELEASE SAVEPOINT post_journal_entry")
            else:
                self.conn.rollback()
            raise
        return entry_number

    def _account_net_cents(self, account_code, booking_id):
        row = self.conn.execute(
            """SELECT COALESCE(SUM(l.debit_cents-l.credit_cents),0)
               FROM journal_lines l JOIN journal_entries e ON e.id=l.entry_id
               WHERE l.account_code=? AND e.booking_id=?""",
            (account_code, booking_id),
        ).fetchone()
        return row[0]

    def _post_payment(self, payment_id, booking_id, amount, user_id, description, posted_at):
        amount_cents = self._cents(amount)
        receivable_cents = max(0, self._account_net_cents("1100", booking_id))
        applied_cents = min(amount_cents, receivable_cents)
        unapplied_cents = amount_cents - applied_cents
        lines = [("1000", amount, 0)]
        if applied_cents:
            lines.append(("1100", 0, money(applied_cents) / 100))
        if unapplied_cents:
            lines.append(("2100", 0, money(unapplied_cents) / 100))
        return self.post_journal_entry(
            "payment", payment_id, booking_id, description, lines, user_id, posted_at
        )

    def _post_invoice(self, invoice_id, booking_id, accommodation, services, tax,
                      total, user_id, posted_at):
        total_cents = self._cents(total)
        if total_cents == 0:
            return None
        deposit_cents = max(0, -self._account_net_cents("2100", booking_id))
        applied_deposit_cents = min(total_cents, deposit_cents)
        lines = [("1100", total, 0)]
        if self._cents(accommodation):
            lines.append(("4000", 0, accommodation))
        if self._cents(services):
            lines.append(("4100", 0, services))
        if self._cents(tax):
            lines.append(("2200", 0, tax))
        if applied_deposit_cents:
            applied_deposit = money(applied_deposit_cents) / 100
            lines.extend((("2100", applied_deposit, 0), ("1100", 0, applied_deposit)))
        return self.post_journal_entry(
            "invoice", invoice_id, booking_id, f"Hotel invoice {invoice_id}",
            lines, user_id, posted_at,
        )

    def trial_balance(self, start_date=None, end_date=None):
        date_filters = []
        params = []
        if start_date:
            date_filters.append("substr(e.posted_at,1,10)>=?")
            params.append(start_date)
        if end_date:
            date_filters.append("substr(e.posted_at,1,10)<=?")
            params.append(end_date)
        date_filter = " AND ".join(date_filters)
        if date_filter:
            date_filter = " AND " + date_filter
        rows = self.conn.execute(
            f"""SELECT a.code,a.name,a.account_type,
                       COALESCE(SUM(CASE WHEN e.id IS NOT NULL THEN l.debit_cents ELSE 0 END),0) AS debits,
                       COALESCE(SUM(CASE WHEN e.id IS NOT NULL THEN l.credit_cents ELSE 0 END),0) AS credits
                FROM accounts a
                LEFT JOIN journal_lines l ON l.account_code=a.code
                LEFT JOIN journal_entries e ON e.id=l.entry_id{date_filter}
                GROUP BY a.code,a.name,a.account_type
                ORDER BY a.code""",
            params,
        ).fetchall()
        accounts = []
        for row in rows:
            debits = money(row["debits"]) / 100
            credits = money(row["credits"]) / 100
            balance = debits - credits
            accounts.append({
                "code": row["code"],
                "name": row["name"],
                "account_type": row["account_type"],
                "debits": debits,
                "credits": credits,
                "debit_balance": max(money(0), balance),
                "credit_balance": max(money(0), -balance),
            })
        return {
            "accounts": accounts,
            "total_debits": sum((row["debits"] for row in accounts), money(0)),
            "total_credits": sum((row["credits"] for row in accounts), money(0)),
            "total_debit_balance": sum((row["debit_balance"] for row in accounts), money(0)),
            "total_credit_balance": sum((row["credit_balance"] for row in accounts), money(0)),
        }

    def chart_of_accounts(self):
        return self.conn.execute(
            "SELECT code,name,account_type,active FROM accounts ORDER BY code"
        ).fetchall()

    def journal_entries(self, limit=250):
        if not isinstance(limit, int) or not 1 <= limit <= 1000:
            raise ValueError("Journal entry limit must be between 1 and 1000.")
        return self.conn.execute(
            """SELECT e.id,e.entry_number,e.source_type,e.description,e.posted_at,
                      COALESCE(u.full_name,'') AS posted_by,
                      SUM(l.debit_cents) AS debit_cents,
                      SUM(l.credit_cents) AS credit_cents
               FROM journal_entries e
               JOIN journal_lines l ON l.entry_id=e.id
               LEFT JOIN users u ON u.id=e.posted_by
               GROUP BY e.id
               ORDER BY e.id DESC
               LIMIT ?""",
            (limit,),
        ).fetchall()

    def journal_entry_lines(self, entry_number):
        return self.conn.execute(
            """SELECT l.account_code,a.name,l.debit_cents,l.credit_cents
               FROM journal_lines l
               JOIN journal_entries e ON e.id=l.entry_id
               JOIN accounts a ON a.code=l.account_code
               WHERE e.entry_number=?
               ORDER BY l.id""",
            (entry_number,),
        ).fetchall()

    def accounting_coverage(self):
        unposted_payments = self.conn.execute(
            """SELECT COUNT(*) FROM payments p
               LEFT JOIN journal_entries e ON e.source_type='payment' AND e.source_id=p.id
               WHERE p.status='Completed' AND e.id IS NULL"""
        ).fetchone()[0]
        unposted_invoices = self.conn.execute(
            """SELECT COUNT(*) FROM invoices i
               LEFT JOIN journal_entries e ON e.source_type='invoice' AND e.source_id=i.id
               WHERE i.total<>0 AND e.id IS NULL"""
        ).fetchone()[0]
        return {
            "unposted_payments": unposted_payments,
            "unposted_invoices": unposted_invoices,
        }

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
        return f"RCPT-{timestamp}-{booking_id}-{uuid4().hex}"

    def record_payment(self, booking_id, user_id, amount, payment_method):
        self._begin()
        try:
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
            method = (payment_method or "").strip()
            if not method:
                raise ValueError("Select a payment method.")

            receipt = self.new_receipt_number(booking_id)
            created_at = datetime.now().isoformat(timespec="seconds")
            payment = self.conn.execute(
                """INSERT INTO payments(receipt_number,booking_id,guest_id,amount,method,kind,
                   status,processed_by,created_at) VALUES (?,?,?,?,?,'Payment','Completed',?,?)""",
                (receipt, booking_id, booking["guest_id"], float(value), method, user_id, created_at),
            )
            self._post_payment(
                payment.lastrowid, booking_id, value, user_id,
                f"Payment receipt {receipt}", created_at,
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
        self._begin()
        try:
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
            rt = self.conn.execute(
                "SELECT base_price FROM room_types WHERE id=?", (room_type_id,)
            ).fetchone()
            nights = (departure_date - arrival_date).days
            gross = money(rt["base_price"]) * nights
            discount_amount = money(discount)
            if discount_amount < 0 or discount_amount > gross:
                raise ValueError("Discount is invalid.")
            deposit_amount = money(deposit)
            if deposit_amount < 0 or deposit_amount > gross - discount_amount:
                raise ValueError("Deposit must be between zero and the booking total.")
            # Microseconds, like receipts already use: a reference is also a
            # document id in the cloud, so two desks booking in the same second
            # must not produce the same one and overwrite each other.
            ref = f"BK-{datetime.now().strftime('%Y%m%d%H%M%S%f')}-{guest_id}"
            rate = float(gross - discount_amount)
            cursor = self.conn.execute(
                """INSERT INTO bookings(booking_ref,guest_id,room_id,room_type_id,arrival_date,
                   departure_date,status,rate,discount,deposit,created_by,created_at)
                   VALUES (?,?,?,?,?,?, 'Confirmed',?,?,?,?,?)""",
                (ref, guest_id, room_id, room_type_id, arrival, departure,
                 float(rate), float(discount_amount), float(deposit_amount), user_id,
                 datetime.now().isoformat(timespec="seconds")),
            )
            booking_id = cursor.lastrowid
            if deposit_amount > 0:
                receipt = self.new_receipt_number(booking_id)
                created_at = datetime.now().isoformat(timespec="seconds")
                payment = self.conn.execute(
                    """INSERT INTO payments(receipt_number,booking_id,guest_id,amount,method,kind,
                       status,processed_by,created_at) VALUES (?,?,?,?,'Cash','Deposit',
                       'Completed',?,?)""",
                    (receipt, booking_id, guest_id, float(deposit_amount), user_id, created_at),
                )
                self._post_payment(
                    payment.lastrowid, booking_id, deposit_amount, user_id,
                    f"Booking deposit {receipt}", created_at,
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
        self._begin()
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
        self._begin()
        try:
            booking = self.conn.execute(
                "SELECT * FROM bookings WHERE id=?", (booking_id,)
            ).fetchone()
            if not booking:
                raise ValueError("Booking not found.")
            if self.conn.execute(
                "SELECT id FROM checkouts WHERE booking_id=?", (booking_id,)
            ).fetchone():
                raise ValueError("This booking is already checked out.")
            nights = (date.fromisoformat(booking["departure_date"]) -
                      date.fromisoformat(booking["arrival_date"])).days
            if nights <= 0:
                raise ValueError("Booking dates must include at least one night.")
            service_total = self.conn.execute(
                "SELECT COALESCE(SUM(amount),0) FROM service_charges WHERE booking_id=?",
                (booking_id,),
            ).fetchone()[0]
            accommodation = money(booking["rate"])
            subtotal = accommodation + money(service_total)
            tax_rate = money(self.setting("tax_rate")) / money(100)
            tax = money(subtotal * tax_rate)
            total = money(subtotal + tax)
            paid = money(self.conn.execute(
                "SELECT COALESCE(SUM(amount),0) FROM payments WHERE booking_id=? AND status='Completed'",
                (booking_id,),
            ).fetchone()[0])
            balance_before = total - paid
            final = money(final_payment)
            if final < 0:
                raise ValueError("Final payment cannot be negative.")
            method = (payment_method or "").strip()
            if final > 0 and not method:
                raise ValueError("Select a payment method.")
            if final < balance_before:
                raise ValueError(
                    f"Unpaid balance of {self.setting('currency')} {balance_before} must not be silently discarded."
                )
            paid += final
            invoice_number = f"INV-{datetime.now().strftime('%Y%m%d%H%M%S%f')}"
            created_at = datetime.now().isoformat(timespec="seconds")
            invoice = self.conn.execute(
                """INSERT INTO invoices(invoice_number,booking_id,guest_id,subtotal,tax,total,paid,balance,created_at)
                   VALUES (?,?,?,?,?,?,?,?,?)""",
                (invoice_number, booking_id, booking["guest_id"], float(subtotal), float(tax),
                 float(total), float(paid), float(max(money(0), total-paid)),
                 created_at),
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
            self._post_invoice(
                invoice.lastrowid, booking_id, accommodation, money(service_total),
                tax, total, user_id, created_at,
            )
            if final > 0:
                receipt = self.new_receipt_number(booking_id)
                payment = self.conn.execute(
                    """INSERT INTO payments(receipt_number,booking_id,guest_id,amount,method,kind,status,
                       processed_by,created_at) VALUES (?,?,?,?,?,'Payment','Completed',?,?)""",
                    (receipt, booking_id, booking["guest_id"], float(final), method, user_id, created_at),
                )
                self._post_payment(
                    payment.lastrowid, booking_id, final, user_id,
                    f"Payment receipt {receipt}", created_at,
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
                money(subtotal + money(subtotal * tax_rate))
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
