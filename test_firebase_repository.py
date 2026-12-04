"""The Firestore backend, tested against an in-memory Firestore.

No credentials and no network: a fake stands in for the client, so these tests
prove the document shapes, the tenant path, the queue and the pull merge without
touching anyone's real project.
"""
import json
import os
import tempfile
import unittest
from datetime import datetime, timezone

os.environ.setdefault("HOTEL_DB_PATH", os.path.join(tempfile.mkdtemp(), "fb-test.db"))

from firebase_repository import CURSOR_KEY, FirebaseRepository      # noqa: E402
from hotel_app import Database                                      # noqa: E402


class FakeSnapshot:
    def __init__(self, doc_id, data):
        self.id = doc_id
        self._data = data

    def to_dict(self):
        return dict(self._data)


class FakeQuery:
    def __init__(self, docs, field, value):
        self._docs = docs
        self._field = field
        self._value = value

    def stream(self):
        out = []
        for doc_id, data in self._docs.items():
            stamp = data.get(self._field)
            if stamp is None:
                continue
            if isinstance(stamp, datetime):
                if stamp > self._value:
                    out.append(FakeSnapshot(doc_id, data))
            elif isinstance(stamp, str):
                parsed = datetime.strptime(stamp, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
                if parsed > self._value:
                    out.append(FakeSnapshot(doc_id, data))
        return out


class FakeDocument:
    def __init__(self, store, doc_id):
        self._store = store
        self._id = doc_id

    def set(self, data, merge=False):
        if self._id == "poison":
            raise RuntimeError("permission denied")
        if merge and self._id in self._store:
            self._store[self._id].update(data)
        else:
            self._store[self._id] = dict(data)


class FakeCollection:
    def __init__(self, store):
        self._store = store

    def document(self, doc_id):
        return FakeDocument(self._store, str(doc_id))

    def where(self, filter=None):
        return FakeQuery(self._store, filter.field_path, filter.value)


class FakeFirestore:
    """Just enough Firestore to exercise the repository."""

    def __init__(self):
        self.collections = {}

    def collection(self, path):
        return FakeCollection(self.collections.setdefault(path, {}))

    # convenience for assertions
    def docs(self, collection):
        return self.collections.get(collection, {})

    def put(self, collection, doc_id, data):
        self.collection(collection).document(doc_id).set(data)


def fresh():
    db = Database(os.path.join(tempfile.mkdtemp(), "desk.db"))
    fake = FakeFirestore()
    return db, fake, FirebaseRepository(local=db, project_id="demo", tenant="main-hotel", client=fake)


def seed(db):
    db.conn.execute("INSERT OR IGNORE INTO guests(guest_ref,full_name,phone,created_at) "
                    "VALUES ('G-100','Amina Kembabazi','0772','2026-12-04T09:00:00')")
    db.conn.execute("INSERT OR IGNORE INTO rooms(room_number,room_type_id,status,description,cleaning_status) "
                    "VALUES ('101',(SELECT id FROM room_types ORDER BY id LIMIT 1),'Available','','Ready')")
    db.conn.commit()
    guest = db.conn.execute("SELECT id FROM guests WHERE guest_ref='G-100'").fetchone()["id"]
    room = db.conn.execute("SELECT id FROM rooms WHERE room_number='101'").fetchone()["id"]
    kind = db.conn.execute("SELECT id FROM room_types ORDER BY id LIMIT 1").fetchone()["id"]
    admin = db.conn.execute("SELECT id FROM users WHERE username='admin'").fetchone()["id"]
    return guest, room, kind, admin


class MirroringTests(unittest.TestCase):
    def test_a_booking_reaches_the_cloud_under_the_hotels_own_reference(self):
        db, fake, repo = fresh()
        guest, room, kind, admin = seed(db)
        _, ref = repo.create_booking(guest, kind, room, "2027-01-05", "2027-01-07", 0, 50_000, admin)

        booking = fake.docs("hotels/main-hotel/bookings")[ref]
        self.assertEqual("G-100", booking["guest_ref"])
        self.assertEqual("101", booking["room_number"])
        self.assertEqual(16_000_000, booking["rate_cents"], "money travels as whole cents")
        self.assertEqual(5_000_000, booking["deposit_cents"], "a REAL of 50000 is 5,000,000 cents")

        guest_doc = fake.docs("hotels/main-hotel/guests")["G-100"]
        self.assertEqual("Amina Kembabazi", guest_doc["full_name"])
        self.assertEqual(0, repo.pending_writes(), "the queue should be empty once sent")

    def test_the_ledger_travels_balanced(self):
        db, fake, repo = fresh()
        guest, room, kind, admin = seed(db)
        repo.create_booking(guest, kind, room, "2027-02-05", "2027-02-07", 0, 30_000, admin)

        entries = fake.docs("hotels/main-hotel/journal")
        self.assertEqual(1, len(entries))
        entry = next(iter(entries.values()))
        self.assertEqual(entry["debit_total_cents"], entry["credit_total_cents"])
        self.assertEqual(sum(l["debit_cents"] for l in entry["lines"]), entry["debit_total_cents"])

    def test_a_payment_is_filed_under_its_receipt_number(self):
        db, fake, repo = fresh()
        guest, room, kind, admin = seed(db)
        booking_id, ref = repo.create_booking(guest, kind, room, "2027-03-05", "2027-03-07", 0, 0, admin)
        receipt = repo.record_payment(booking_id, admin, 40_000, "MTN Mobile Money")

        payment = fake.docs("hotels/main-hotel/payments")[receipt]
        self.assertEqual(ref, payment["booking_ref"], "the payment points at the booking by reference")
        self.assertEqual(4_000_000, payment["amount_cents"])

    def test_two_hotels_share_a_project_without_sharing_a_ledger(self):
        db, fake, repo = fresh()
        other_db = Database(os.path.join(tempfile.mkdtemp(), "lakeside.db"))
        other = FirebaseRepository(local=other_db, project_id="demo", tenant="lakeside", client=fake)
        guest, room, kind, admin = seed(db)
        other_guest, other_room, other_kind, other_admin = seed(other_db)
        repo.create_booking(guest, kind, room, "2027-04-05", "2027-04-07", 0, 0, admin)
        other.create_booking(other_guest, other_kind, other_room, "2027-05-05", "2027-05-07", 0, 0, other_admin)

        self.assertEqual(1, len(fake.docs("hotels/main-hotel/bookings")))
        self.assertEqual(1, len(fake.docs("hotels/lakeside/bookings")))
        self.assertFalse(set(fake.docs("hotels/main-hotel/bookings")) &
                         set(fake.docs("hotels/lakeside/bookings")))


class QueueTests(unittest.TestCase):
    def test_one_rejected_document_does_not_block_the_rest(self):
        """The API mirror stops dead at the first failure. This one must not."""
        db, fake, repo = fresh()
        repo._queue("guests", "poison", {"guest_ref": "poison"})
        repo._queue("guests", "G-200", {"guest_ref": "G-200", "full_name": "Later Guest"})

        sent = repo.flush()
        self.assertEqual(1, sent, "the good document should still go")
        self.assertIn("G-200", fake.docs("hotels/main-hotel/guests"))
        self.assertEqual(1, len(repo.failed_writes()), "the bad one is set aside, not lost")
        self.assertEqual(1, repo.pending_writes(), "it stays queued for a human to see")

    def test_a_desk_with_no_network_keeps_its_writes(self):
        db = Database(os.path.join(tempfile.mkdtemp(), "offline.db"))
        guest, room, kind, admin = seed(db)

        class NoNetwork:
            def collection(self, path):
                raise OSError("network unreachable")

        repo = FirebaseRepository(local=db, project_id="demo", client=NoNetwork())
        _, ref = repo.create_booking(guest, kind, room, "2027-06-05", "2027-06-07", 0, 0, admin)

        self.assertIsNotNone(db.conn.execute(
            "SELECT id FROM bookings WHERE booking_ref = ?", (ref,)).fetchone(),
            "the desk must still have its own record")
        self.assertGreater(repo.pending_writes(), 0, "and the write must wait in the queue")


class PullTests(unittest.TestCase):
    def test_a_status_change_and_a_payment_from_the_other_desk_arrive(self):
        db, fake, repo = fresh()
        guest, room, kind, admin = seed(db)
        booking_id, ref = repo.create_booking(guest, kind, room, "2027-07-05", "2027-07-07", 0, 0, admin)

        db.conn.execute("INSERT INTO settings(key,value) VALUES (?,?) ON CONFLICT(key) DO UPDATE "
                        "SET value=excluded.value", (CURSOR_KEY, "1970-01-01T00:00:00Z"))
        db.conn.commit()

        # what the other terminal wrote while this desk was closed
        fake.put("hotels/main-hotel/bookings", ref, {
            "booking_ref": ref, "guest_ref": "G-100", "room_number": "101",
            "room_type": db.conn.execute("SELECT name FROM room_types ORDER BY id LIMIT 1").fetchone()["name"],
            "arrival_date": "2027-07-05", "departure_date": "2027-07-07",
            "status": "Checked In", "rate_cents": 20_000_000,
            "updated_at": datetime.now(timezone.utc).replace(tzinfo=timezone.utc),
        })
        fake.put("hotels/main-hotel/payments", "RCP-FROM-OTHER-DESK", {
            "receipt_number": "RCP-FROM-OTHER-DESK", "booking_ref": ref, "guest_ref": "G-100",
            "amount_cents": 2_500_000, "method": "Cash", "kind": "Payment", "status": "Completed",
            "created_at": "2026-12-04T10:00:00",
            "updated_at": datetime.now(timezone.utc),
        })

        repo.pull()

        status = db.conn.execute("SELECT status FROM bookings WHERE booking_ref = ?", (ref,)).fetchone()["status"]
        self.assertEqual("Checked In", status)
        payment = db.conn.execute("SELECT amount, method FROM payments WHERE receipt_number = 'RCP-FROM-OTHER-DESK'").fetchone()
        self.assertIsNotNone(payment)
        self.assertEqual(25000, payment["amount"], "cents come back as the desk's own money")
        self.assertNotEqual("1970-01-01T00:00:00Z", db.setting(CURSOR_KEY), "the cursor must move")


class SelectionTests(unittest.TestCase):
    def test_the_environment_picks_the_backend(self):
        from repository import make_repository

        previous = os.environ.get("HOTEL_BACKEND")
        try:
            os.environ["HOTEL_BACKEND"] = "firebase"
            os.environ["HOTEL_TENANT_ID"] = "main-hotel"
            db = Database(os.path.join(tempfile.mkdtemp(), "pick.db"))
            repo = make_repository(db)
            self.assertIsInstance(repo, FirebaseRepository)
            self.assertEqual("main-hotel", repo.tenant)
            # a screen's own SQL still works through the seam
            self.assertGreater(len(repo.conn.execute("SELECT * FROM room_types").fetchall()), 0)

            os.environ["HOTEL_BACKEND"] = "sqlite"
            from sqlite_repository import SqliteRepository
            self.assertIsInstance(make_repository(db), SqliteRepository)
        finally:
            if previous is None:
                os.environ.pop("HOTEL_BACKEND", None)
            else:
                os.environ["HOTEL_BACKEND"] = previous


if __name__ == "__main__":
    unittest.main(verbosity=2)
