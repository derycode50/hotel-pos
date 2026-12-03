"""The desk must never lose a booking, and a retry must never double-book."""
import json
import os
import tempfile
import unittest

from api_repository import ApiRepository
from hotel_app import Database


class Recording(ApiRepository):
    """Stands in for the server so the queue can be tested without one."""

    def __init__(self, local):
        super().__init__(local, base_url="http://stub", token="t")
        self.sent = []
        self.online = True

    def _post(self, path, body):
        if not self.online:
            raise ConnectionError("the server is unreachable")
        self.sent.append((path, body))
        return {"ok": True}


class OutboxTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.repo = Recording(Database(os.path.join(self.tmp, "hotel.db")))
        conn = self.repo.local.conn
        conn.execute("INSERT INTO room_types (name, base_price, capacity) VALUES ('Standard', 80000, 2)")
        type_id = conn.execute("SELECT id FROM room_types").fetchone()["id"]
        conn.execute("INSERT INTO rooms (room_number, room_type_id, status) VALUES ('101', ?, 'Available')", (type_id,))
        room_id = conn.execute("SELECT id FROM rooms").fetchone()["id"]
        conn.execute("INSERT INTO guests (guest_ref, full_name, phone, created_at) VALUES ('G-1', 'Amina K', '0700', datetime('now'))")
        guest_id = conn.execute("SELECT id FROM guests").fetchone()["id"]
        conn.commit()
        self.type_id, self.room_id, self.guest_id = type_id, room_id, guest_id

    def book(self, **kw):
        payload = dict(guest_id=self.guest_id, room_type_id=self.type_id, room_id=self.room_id,
                       arrival="2026-12-10", departure="2026-12-12", discount=0, deposit=0, user_id=None)
        payload.update(kw)
        return self.repo.create_booking(**payload)

    def test_a_booking_is_kept_locally_even_when_the_server_is_down(self):
        self.repo.online = False
        booking = self.book()
        self.assertIsNotNone(booking, "the local write must succeed while offline")
        self.assertEqual(1, self.repo.pending_writes(), "the write must be queued, not lost")

    def test_the_queue_drains_when_the_server_returns(self):
        self.repo.online = False
        self.book()
        self.repo.online = True
        self.assertEqual(1, self.repo.flush())
        self.assertEqual(0, self.repo.pending_writes())
        self.assertEqual("/bookings", self.repo.sent[0][0])

    def test_a_retry_carries_the_same_id_so_the_booking_lands_once(self):
        self.repo.online = False
        self.book()
        first = json.loads(self.repo.local.conn.execute(
            "SELECT payload FROM sync_outbox").fetchone()["payload"])
        self.repo.online = True
        self.repo.flush()
        self.repo.flush()                       # nothing left to send
        self.assertEqual(1, len(self.repo.sent), "a drained queue must not resend")
        self.assertTrue(first["client_op_id"], "every queued write carries an idempotency id")

    def test_payments_and_checkins_queue_in_order(self):
        self.repo.online = False
        booking = self.book()
        booking_id = booking[0]          # the local database returns (id, ref)
        self.repo.record_payment(booking_id=booking_id, user_id=None, amount=50000, payment_method="Cash")
        self.repo.check_in(booking_id=booking_id, room_id=self.room_id, user_id=None)
        self.repo.online = True
        self.assertEqual(3, self.repo.flush())
        self.assertEqual(["/bookings", "/payments", f"/bookings/{booking_id}/check-in"],
                         [path for path, _ in self.repo.sent])


if __name__ == "__main__":
    unittest.main(verbosity=2)
