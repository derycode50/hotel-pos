"""Runs the hotel's real rules against a real Postgres.

Skipped automatically when no database is reachable, so the file is safe to
keep in the repo and run in CI with a service container.
"""
import os
import unittest
from datetime import date, timedelta

os.environ.setdefault("DATABASE_URL", "postgresql://hotel:hotel@127.0.0.1:5432/derycode_hotel")

try:
    import psycopg
    from app import service
    from app.auth import hash_password, verify_password, issue_token, read_token
    from app.db import connection, transaction
    HAVE_DB = True
except Exception:
    HAVE_DB = False


@unittest.skipUnless(HAVE_DB, "no Postgres reachable")
class HotelRules(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with connection() as conn:
            conn.execute("TRUNCATE bookings, guests, rooms, room_types, payments, invoices, "
                         "invoice_items, checkins, checkouts, journal_lines, journal_entries, "
                         "service_charges, counters CASCADE")
            cls.type_id = conn.execute(
                "INSERT INTO room_types (name, base_price_cents, capacity) VALUES ('Standard', 8000000, 2) "
                "ON CONFLICT (name) DO UPDATE SET base_price_cents = EXCLUDED.base_price_cents RETURNING id"
            ).fetchone()["id"]
            cls.room_id = conn.execute(
                "INSERT INTO rooms (room_number, room_type_id) VALUES ('101', %s) RETURNING id", (cls.type_id,)
            ).fetchone()["id"]
            cls.guest_id = conn.execute(
                "INSERT INTO guests (guest_ref, full_name) VALUES ('G-00001', 'Amina Kembabazi') RETURNING id"
            ).fetchone()["id"]
            conn.commit()

    def book(self, arrival, departure, deposit=0, op=None):
        with transaction() as conn:
            return service.create_booking(conn, {
                "guest_id": self.guest_id, "room_type_id": self.type_id, "room_id": self.room_id,
                "arrival_date": arrival, "departure_date": departure,
                "discount_cents": 0, "deposit_cents": deposit, "client_op_id": op,
            })

    def test_a_booking_takes_the_room_and_issues_a_reference(self):
        b = self.book(date(2027, 1, 5), date(2027, 1, 7))
        self.assertTrue(b["booking_ref"].startswith("BK-"))
        # two nights at 80,000 = 160,000
        self.assertEqual(16_000_000, b["rate_cents"])

    def test_the_same_room_cannot_be_booked_twice_for_the_same_night(self):
        self.book(date(2027, 2, 1), date(2027, 2, 3))
        with self.assertRaises(service.BusinessError):
            self.book(date(2027, 2, 2), date(2027, 2, 4))

    def test_a_guest_leaving_does_not_block_the_same_day_arrival(self):
        self.book(date(2027, 3, 1), date(2027, 3, 3))
        b = self.book(date(2027, 3, 3), date(2027, 3, 4))     # same-day turnover
        self.assertIsNotNone(b["id"])

    def test_a_retried_booking_lands_once(self):
        op = "11111111-1111-1111-1111-111111111111"
        first = self.book(date(2027, 4, 1), date(2027, 4, 2), op=op)
        again = self.book(date(2027, 4, 1), date(2027, 4, 2), op=op)
        self.assertEqual(first["id"], again["id"])

    def test_a_deposit_posts_balanced_books(self):
        self.book(date(2027, 5, 1), date(2027, 5, 3), deposit=4_000_000)
        with connection() as conn:
            tb = service.trial_balance(conn)
        debit = sum(r["debit_cents"] for r in tb)
        credit = sum(r["credit_cents"] for r in tb)
        self.assertEqual(debit, credit)
        self.assertGreater(debit, 0)
        clearing = next(r for r in tb if r["code"] == "1000")
        deposits = next(r for r in tb if r["code"] == "2100")
        self.assertEqual(4_000_000, clearing["debit_cents"])
        self.assertEqual(4_000_000, deposits["credit_cents"])

    def test_checkout_bills_the_stay_and_clears_the_room(self):
        b = self.book(date(2027, 6, 1), date(2027, 6, 3))
        with transaction() as conn:
            service.check_in(conn, {"booking_id": b["id"], "room_id": self.room_id})
        with transaction() as conn:
            out = service.checkout(conn, {"booking_id": b["id"], "final_payment_cents": 16_000_000, "payment_method": "Cash"})
        self.assertEqual(0, out["balance_cents"], "paying in full must leave nothing owing")
        with connection() as conn:
            status = conn.execute("SELECT status, cleaning_status FROM rooms WHERE id = %s", (self.room_id,)).fetchone()
        self.assertEqual("Available", status["status"])
        self.assertEqual("Dirty", status["cleaning_status"])

    def test_the_books_refuse_to_be_edited(self):
        self.book(date(2027, 7, 1), date(2027, 7, 2), deposit=1_000_000)
        with self.assertRaises(psycopg.errors.RaiseException):
            with transaction() as conn:
                conn.execute("UPDATE journal_entries SET description = 'tampered'")
        with self.assertRaises(psycopg.errors.RaiseException):
            with transaction() as conn:
                conn.execute("DELETE FROM journal_lines")

    def test_dashboard_counts_the_house(self):
        with connection() as conn:
            stats = service.dashboard_stats(conn)
        self.assertGreaterEqual(stats["rooms_total"], 1)
        self.assertIn("occupancy_percent", stats)


@unittest.skipUnless(HAVE_DB, "no Postgres reachable")
class Passwords(unittest.TestCase):
    def test_a_password_is_salted_and_verifiable(self):
        a = hash_password("correct horse")
        b = hash_password("correct horse")
        self.assertNotEqual(a, b, "the same password must not produce the same hash")
        self.assertTrue(verify_password("correct horse", a))
        self.assertFalse(verify_password("wrong", a))

    def test_a_legacy_unsalted_hash_still_signs_in(self):
        import hashlib
        legacy = hashlib.sha256(b"admin123").hexdigest()
        self.assertTrue(verify_password("admin123", legacy))

    def test_a_token_cannot_be_forged_or_replayed_after_expiry(self):
        token = issue_token("u1", "admin", "Administrator", "secret", ttl_minutes=60)
        self.assertEqual("admin", read_token(token, "secret")["usr"])
        self.assertIsNone(read_token(token, "another-secret"))
        expired = issue_token("u1", "admin", "Administrator", "secret", ttl_minutes=-1)
        self.assertIsNone(read_token(expired, "secret"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
