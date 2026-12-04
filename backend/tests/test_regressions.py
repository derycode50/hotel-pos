"""The bugs found by reading the repo, pinned so they cannot come back.

Each test names the failure it prevents. They run against the real database and
skip cleanly when none is reachable, like the rest of this suite.
"""
import base64
import hashlib
import hmac
import json
import os
import unittest
from datetime import date, timedelta

os.environ.setdefault("DATABASE_URL", "postgresql://hotel:hotel@127.0.0.1:5432/derycode_hotel")
os.environ.setdefault("HOTEL_API_SECRET", "test-secret")

try:
    from fastapi.testclient import TestClient
    from app.auth import hash_password, issue_token
    from app.config import settings
    from app.db import connection
    from app.main import app
    HAVE_DB = True
except Exception:
    HAVE_DB = False


@unittest.skipUnless(HAVE_DB, "no Postgres reachable")
class Regressions(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = TestClient(app, raise_server_exceptions=False)
        with connection() as conn:
            conn.execute("TRUNCATE bookings, guests, rooms, room_types, payments, invoices, "
                         "invoice_items, checkins, checkouts, journal_lines, journal_entries, "
                         "service_charges, counters CASCADE")
            admin_role = conn.execute("SELECT id FROM roles WHERE name='Administrator'").fetchone()["id"]
            desk_role = conn.execute("SELECT id FROM roles WHERE name='Receptionist'").fetchone()["id"]
            conn.execute("DELETE FROM users WHERE username IN ('reg-admin','reg-desk','reg-new')")
            cls.admin_id = conn.execute(
                "INSERT INTO users(username,password_hash,full_name,role_id) VALUES ('reg-admin',%s,'Admin',%s) RETURNING id",
                (hash_password("admin-pass-1"), admin_role)).fetchone()["id"]
            cls.desk_id = conn.execute(
                "INSERT INTO users(username,password_hash,full_name,role_id) VALUES ('reg-desk',%s,'Desk',%s) RETURNING id",
                (hash_password("desk-pass-1"), desk_role)).fetchone()["id"]
            cls.type_id = conn.execute(
                "INSERT INTO room_types(name,base_price_cents,capacity) VALUES ('Reg Standard',100000,2) RETURNING id"
            ).fetchone()["id"]
            cls.room_id = conn.execute(
                "INSERT INTO rooms(room_number,room_type_id) VALUES ('R-101',%s) RETURNING id",
                (cls.type_id,)).fetchone()["id"]
            conn.execute("INSERT INTO guests(guest_ref,full_name) VALUES ('G-REG-1','Amina Kembabazi')")
            conn.commit()

    # ── helpers ──────────────────────────────────────────────────────────────
    def login(self, username, password):
        r = self.client.post("/auth/login", json={"username": username, "password": password})
        self.assertEqual(200, r.status_code, r.text)
        return {"Authorization": f"Bearer {r.json()['token']}"}

    @property
    def admin(self):
        return self.login("reg-admin", "admin-pass-1")

    @property
    def desk(self):
        return self.login("reg-desk", "desk-pass-1")

    def book(self, headers, arrival, departure, deposit_cents=0):
        r = self.client.post("/bookings", json={
            "guest_ref": "G-REG-1", "room_number": "R-101",
            "arrival_date": arrival, "departure_date": departure,
            "deposit_cents": deposit_cents,
        }, headers=headers)
        self.assertEqual(201, r.status_code, r.text)
        return r.json()

    def account(self, code):
        with connection() as conn:
            row = conn.execute(
                "SELECT COALESCE(SUM(debit_cents),0) AS debit, COALESCE(SUM(credit_cents),0) AS credit "
                "FROM journal_lines WHERE account_code = %s", (code,)).fetchone()
        return row["debit"] - row["credit"]

    # ── money ────────────────────────────────────────────────────────────────
    def test_a_deposit_is_applied_to_the_invoice_at_checkout(self):
        """A deposit used to sit in Guest deposits forever while the receivable
        still claimed the guest owed it."""
        b = self.book(self.admin, "2027-01-10", "2027-01-12", deposit_cents=50_000)
        self.client.post(f"/bookings/{b['id']}/check-in", json={"booking_id": b["id"]}, headers=self.admin)
        out = self.client.post(f"/bookings/{b['id']}/checkout",
                               json={"booking_id": b["id"], "final_payment_cents": 150_000},
                               headers=self.admin)
        self.assertEqual(200, out.status_code, out.text)
        self.assertEqual(0, out.json()["balance_cents"])
        # Two nights at 100,000 = 200,000, of which 50,000 was already held.
        self.assertEqual(0, self.account("1100"), "nothing should still be owed on the receivable")
        self.assertEqual(0, self.account("2100"), "the deposit should have been released")
        self.assertEqual(-200_000, self.account("4000"), "revenue is the full stay")

    def test_a_final_payment_cannot_exceed_the_balance(self):
        b = self.book(self.admin, "2027-02-10", "2027-02-11")
        self.client.post(f"/bookings/{b['id']}/check-in", json={"booking_id": b["id"]}, headers=self.admin)
        r = self.client.post(f"/bookings/{b['id']}/checkout",
                             json={"booking_id": b["id"], "final_payment_cents": 99_999_999},
                             headers=self.admin)
        self.assertEqual(409, r.status_code, r.text)

    def test_a_guest_who_never_checked_in_cannot_check_out(self):
        b = self.book(self.admin, "2027-03-10", "2027-03-11")
        r = self.client.post(f"/bookings/{b['id']}/checkout",
                             json={"booking_id": b["id"], "final_payment_cents": 100_000},
                             headers=self.admin)
        self.assertEqual(409, r.status_code, r.text)

    # ── access ───────────────────────────────────────────────────────────────
    def test_a_receptionist_cannot_reset_another_users_password(self):
        """This used to lock the administrator out of their own hotel."""
        r = self.client.post(f"/users/{self.admin_id}/password",
                             json={"new_password": "hijacked-pass-1"}, headers=self.desk)
        self.assertEqual(403, r.status_code, r.text)
        self.assertEqual(200, self.client.post(
            "/auth/login", json={"username": "reg-admin", "password": "admin-pass-1"}).status_code)

    def test_an_administrator_can_reset_a_password_and_it_travels_in_the_body(self):
        r = self.client.post(f"/users/{self.desk_id}/password",
                             json={"new_password": "desk-pass-2"}, headers=self.admin)
        self.assertEqual(200, r.status_code, r.text)
        self.assertEqual(200, self.client.post(
            "/auth/login", json={"username": "reg-desk", "password": "desk-pass-2"}).status_code)
        # The old query-string form is gone: a password must not land in an access log.
        r = self.client.post(f"/users/{self.desk_id}/password?new_password=desk-pass-3", headers=self.admin)
        self.assertIn(r.status_code, (400, 422))
        self.client.post(f"/users/{self.desk_id}/password",
                         json={"new_password": "desk-pass-1"}, headers=self.admin)

    def test_a_user_can_change_their_own_password_only_with_the_current_one(self):
        r = self.client.post(f"/users/{self.desk_id}/password",
                             json={"new_password": "desk-pass-9", "old_password": "wrong"},
                             headers=self.login("reg-desk", "desk-pass-1"))
        self.assertEqual(403, r.status_code, r.text)

    def test_a_token_we_did_not_mint_is_refused_not_crashed(self):
        payload = base64.urlsafe_b64encode(json.dumps({"sub": "x", "exp": "never"}).encode()).decode().rstrip("=")
        sig = base64.urlsafe_b64encode(hmac.new(settings.secret.encode(), payload.encode(),
                                                hashlib.sha256).digest()).decode().rstrip("=")
        r = self.client.get("/guests", headers={"Authorization": f"Bearer {payload}.{sig}"})
        self.assertEqual(401, r.status_code, r.text)

    # ── the wire format ──────────────────────────────────────────────────────
    def test_the_desks_own_payment_methods_are_accepted(self):
        """The desktop offers 'MTN Mobile Money'; the API used to answer 422."""
        b = self.book(self.admin, "2027-04-10", "2027-04-11")
        for method, canonical in (("MTN Mobile Money", "Mobile Money"), ("Airtel Money", "Mobile Money"),
                                  ("Bank transfer", "Bank"), ("Debit card", "Card"), ("Cash", "Cash")):
            r = self.client.post("/payments", json={"booking_id": b["id"], "amount_cents": 1_000,
                                                    "method": method}, headers=self.admin)
            self.assertEqual(201, r.status_code, f"{method}: {r.text}")
            with connection() as conn:
                stored = conn.execute("SELECT method FROM payments WHERE receipt_number = %s",
                                      (r.json()["receipt_number"],)).fetchone()["method"]
            self.assertEqual(canonical, stored)
        r = self.client.post("/payments", json={"booking_id": b["id"], "amount_cents": 1_000,
                                                "method": "Sea shells"}, headers=self.admin)
        self.assertEqual(422, r.status_code)

    def test_a_bad_identifier_is_a_refusal_not_a_crash(self):
        """A desk sends its own integer ids; that must not be a 500."""
        r = self.client.post("/bookings/7/check-in", json={"booking_id": "7"}, headers=self.admin)
        self.assertEqual(400, r.status_code, r.text)
        r = self.client.post("/payments", json={"booking_id": "7", "amount_cents": 100,
                                                "method": "Cash"}, headers=self.admin)
        self.assertEqual(400, r.status_code, r.text)

    def test_an_unknown_guest_is_a_refusal_not_a_crash(self):
        r = self.client.post("/bookings", json={
            "guest_id": "00000000-0000-0000-0000-000000000000", "room_number": "R-101",
            "arrival_date": "2027-05-01", "departure_date": "2027-05-02"}, headers=self.admin)
        self.assertEqual(409, r.status_code, r.text)

    def test_a_room_status_must_be_one_of_the_known_words(self):
        """Free text here silently breaks occupancy, arrivals and housekeeping."""
        r = self.client.post("/rooms", json={"room_number": "R-102", "room_type_name": "Reg Standard",
                                            "status": "Hacked"}, headers=self.admin)
        self.assertEqual(400, r.status_code, r.text)
        r = self.client.post("/rooms/id/%s/status" % self.room_id, json={"status": "Hacked"}, headers=self.admin)
        self.assertEqual(400, r.status_code, r.text)

    def test_a_user_can_be_created_over_http_and_is_hashed_server_side(self):
        r = self.client.post("/users", json={"username": "reg-new", "full_name": "New Desk",
                                            "role_name": "Receptionist", "password": "new-desk-pass-1"},
                             headers=self.admin)
        self.assertEqual(201, r.status_code, r.text)
        with connection() as conn:
            stored = conn.execute("SELECT password_hash FROM users WHERE username = 'reg-new'").fetchone()["password_hash"]
        self.assertTrue(stored.startswith("pbkdf2_sha256$"), "the server must hash, not store")
        self.assertEqual(200, self.client.post(
            "/auth/login", json={"username": "reg-new", "password": "new-desk-pass-1"}).status_code)
        r = self.client.post("/users", json={"username": "reg-new", "password": "another-pass-1"},
                             headers=self.admin)
        self.assertEqual(409, r.status_code, r.text)

    # ── the pull feed ────────────────────────────────────────────────────────
    def test_the_feed_carries_payments_and_late_status_changes(self):
        """The feed used to be inserts only, so a check-in or a payment made at
        one desk never reached the other."""
        b = self.book(self.admin, "2027-06-10", "2027-06-12")
        first = self.client.get("/sync/changes?since=1970-01-01T00:00:00", headers=self.admin).json()
        for key in ("payments", "invoices", "checkins", "checkouts", "bookings", "guests", "rooms"):
            self.assertIn(key, first, f"the feed should carry {key}")

        cursor = first["server_time"]
        self.client.post(f"/bookings/{b['id']}/check-in", json={"booking_id": b["id"]}, headers=self.admin)
        self.client.post("/payments", json={"booking_id": b["id"], "amount_cents": 25_000,
                                            "method": "Cash"}, headers=self.admin)

        later = self.client.get(f"/sync/changes?since={cursor}", headers=self.admin).json()
        statuses = {row["booking_ref"]: row["status"] for row in later["bookings"]}
        self.assertEqual("Checked In", statuses.get(b["booking_ref"]),
                         "a status change must be visible to the other desk")
        self.assertTrue(any(row["booking_ref"] == b["booking_ref"] for row in later["payments"]),
                        "the other desk must see the payment")
        self.assertTrue(any(row["booking_ref"] == b["booking_ref"] for row in later["checkins"]))

    def test_a_malformed_cursor_is_a_refusal_not_a_crash(self):
        r = self.client.get("/sync/changes?since=not-a-date", headers=self.admin)
        self.assertEqual(400, r.status_code, r.text)


if __name__ == "__main__":
    unittest.main(verbosity=2)
