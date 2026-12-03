"""Two desks, one server: what one books, the other sees.

Runs the real API against the real database, then drives two independent
SQLite files through the same seam the desktop app uses. Skipped when no
database is reachable, so it is safe to keep in the repo.
"""
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

DB_URL = os.environ.get("DATABASE_URL", "postgresql://hotel:hotel@127.0.0.1:5432/hotel_e2e")
PORT = int(os.environ.get("E2E_PORT", "8079"))
BASE = f"http://127.0.0.1:{PORT}"


def database_up() -> bool:
    try:
        import psycopg
        with psycopg.connect(DB_URL, connect_timeout=2):
            return True
    except Exception:
        return False


@unittest.skipUnless(database_up(), "no Postgres reachable")
class TwoTerminals(unittest.TestCase):
    server = None

    @classmethod
    def setUpClass(cls):
        env = dict(os.environ, DATABASE_URL=DB_URL, HOTEL_REQUIRE_AUTH="0",
                   PYTHONPATH=str(ROOT / "backend"))
        cls.server = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1",
             "--port", str(PORT)],
            cwd=str(ROOT / "backend"), env=env,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        for _ in range(60):
            try:
                with urllib.request.urlopen(f"{BASE}/health", timeout=2) as r:
                    if r.status == 200:
                        return
            except Exception:
                time.sleep(0.5)
        raise RuntimeError("API did not start")

    @classmethod
    def tearDownClass(cls):
        if cls.server:
            cls.server.terminate()
            try:
                cls.server.wait(timeout=10)
            except Exception:
                cls.server.kill()

    def terminal(self, name):
        from hotel_app import Database
        from api_repository import ApiRepository
        db = Database(os.path.join(tempfile.mkdtemp(), f"{name}.db"))
        return ApiRepository(db, BASE), db

    def test_a_booking_made_at_one_desk_appears_at_the_other(self):
        a, db_a = self.terminal("desk-a")
        b, db_b = self.terminal("desk-b")
        ca = db_a.conn
        ca.execute("INSERT INTO room_types(name,base_price,capacity,facilities) VALUES ('Standard',80000,2,'')")
        ca.commit()
        type_id = ca.execute("SELECT id FROM room_types").fetchone()["id"]
        a.q("insert_rooms_housekeeping", ("201", type_id, "Available", "", "")); a.commit()
        a.q("insert_guests", ("G-E2E-1", "Amina K", "", "0700", "", "Ugandan", "", "", "", "",
                              "2026-12-03 09:00")); a.commit()
        a.flush()

        guest_id = ca.execute("SELECT id FROM guests").fetchone()["id"]
        room_id = ca.execute("SELECT id FROM rooms WHERE room_number='201'").fetchone()["id"]
        a.create_booking(guest_id=guest_id, room_type_id=type_id, room_id=room_id,
                         arrival="2027-01-05", departure="2027-01-07",
                         discount=0, deposit=0, user_id=1)

        self.assertEqual(a.pending_writes(), 0, "the desk's queue should be empty once online")

        with urllib.request.urlopen(f"{BASE}/bookings", timeout=5) as r:
            on_server = json.load(r)
        self.assertTrue(any(x["room_number"] == "201" for x in on_server),
                        "the server should hold the booking")

        b.pull()
        row = db_b.conn.execute("SELECT booking_ref, arrival_date FROM bookings WHERE arrival_date='2027-01-05'").fetchone()
        self.assertIsNotNone(row, "the second desk should see the booking after pulling")
        self.assertTrue(row["booking_ref"].startswith("BK-"))

    def test_an_offline_desk_keeps_working_and_sends_later(self):
        a, db_a = self.terminal("desk-c")
        a.base_url = "http://127.0.0.1:9"          # nothing is listening
        ca = db_a.conn
        ca.execute("INSERT INTO room_types(name,base_price,capacity,facilities) VALUES ('Standard',80000,2,'')")
        ca.commit()
        type_id = ca.execute("SELECT id FROM room_types").fetchone()["id"]
        a.q("insert_rooms_housekeeping", ("301", type_id, "Available", "", ""))
        a.commit()
        guest_id = ca.execute("INSERT INTO guests(guest_ref,full_name,phone,created_at)"
                              " VALUES ('G-OFF-1','Offline Guest','0700',datetime('now')) RETURNING id").fetchone()["id"]
        ca.commit()
        room_id = ca.execute("SELECT id FROM rooms WHERE room_number='301'").fetchone()["id"]
        a.create_booking(guest_id=guest_id, room_type_id=type_id, room_id=room_id,
                         arrival="2027-02-01", departure="2027-02-03",
                         discount=0, deposit=0, user_id=1)
        self.assertGreater(a.pending_writes(), 0, "the booking must wait in the queue")
        self.assertIsNotNone(db_a.conn.execute("SELECT id FROM bookings WHERE booking_ref LIKE 'BK-%'").fetchone(),
                             "the desk must still have its own record")
