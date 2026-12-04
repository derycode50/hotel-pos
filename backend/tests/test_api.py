"""The HTTP surface, exercised end to end against the real database."""
import os
import unittest

os.environ.setdefault("DATABASE_URL", "postgresql://hotel:hotel@127.0.0.1:5432/derycode_hotel")
os.environ.setdefault("HOTEL_API_SECRET", "test-secret")

try:
    from fastapi.testclient import TestClient
    from app.auth import hash_password
    from app.db import connection
    from app.main import app
    HAVE_DB = True
except Exception:
    HAVE_DB = False


@unittest.skipUnless(HAVE_DB, "no Postgres reachable")
class ApiSurface(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = TestClient(app)
        with connection() as conn:
            role = conn.execute("SELECT id FROM roles WHERE name = 'Administrator'").fetchone()["id"]
            conn.execute("DELETE FROM users WHERE username = 'tester'")
            conn.execute(
                "INSERT INTO users (username, password_hash, full_name, role_id) VALUES ('tester', %s, 'Test', %s)",
                (hash_password("secret-pass-1"), role),
            )
            # Seed the house, so this file passes on a database of its own and
            # does not depend on another test file having run first.
            conn.execute("INSERT INTO room_types (name, base_price_cents, capacity) "
                         "VALUES ('API Standard', 8000000, 2) ON CONFLICT (name) DO NOTHING")
            conn.execute("INSERT INTO rooms (room_number, room_type_id) "
                         "SELECT 'API-101', id FROM room_types WHERE name = 'API Standard' "
                         "ON CONFLICT (room_number) DO NOTHING")
            conn.commit()

    def auth(self):
        r = self.client.post("/auth/login", json={"username": "tester", "password": "secret-pass-1"})
        self.assertEqual(200, r.status_code, r.text)
        return {"Authorization": f"Bearer {r.json()['token']}"}

    def test_health(self):
        self.assertEqual(200, self.client.get("/health").status_code)

    def test_a_wrong_password_is_refused(self):
        r = self.client.post("/auth/login", json={"username": "tester", "password": "nope"})
        self.assertEqual(401, r.status_code)

    def test_endpoints_need_a_token(self):
        self.assertEqual(401, self.client.get("/bookings").status_code)
        self.assertEqual(401, self.client.get("/dashboard").status_code)

    def test_a_guest_and_a_booking_over_http(self):
        h = self.auth()
        g = self.client.post("/guests", json={"full_name": "HTTP Guest", "phone": "0772"}, headers=h)
        self.assertEqual(201, g.status_code, g.text)
        guest_id = g.json()["id"]

        with connection() as conn:
            type_id = conn.execute("SELECT id FROM room_types WHERE name = 'API Standard'").fetchone()["id"]
            room_id = conn.execute("SELECT id FROM rooms WHERE room_number = 'API-101'").fetchone()["id"]
            conn.commit()

        b = self.client.post("/bookings", json={
            "guest_id": guest_id, "room_type_id": str(type_id), "room_id": str(room_id),
            "arrival_date": "2027-09-01", "departure_date": "2027-09-03",
        }, headers=h)
        self.assertEqual(201, b.status_code, b.text)
        self.assertTrue(b.json()["booking_ref"].startswith("BK-"))

    def test_the_trial_balance_over_http_balances(self):
        h = self.auth()
        r = self.client.get("/reports/trial-balance", headers=h)
        self.assertEqual(200, r.status_code)
        body = r.json()
        self.assertEqual(body["debit_cents"], body["credit_cents"])
        self.assertTrue(body["balanced"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
