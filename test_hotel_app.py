import os
import sqlite3
import tempfile
import tkinter as tk
import unittest
from datetime import date, timedelta
from decimal import Decimal
from unittest.mock import patch

from PIL import Image

from main import HotelApp
from hotel_app import Database
from update_checker import find_newer_release, is_newer_version, release_page_url


class UpdateCheckerTests(unittest.TestCase):
    def test_version_comparison_orders_prereleases_and_stable_releases(self):
        self.assertTrue(is_newer_version("1.5.0-beta.10", "1.5.0-beta.3"))
        self.assertTrue(is_newer_version("1.5.0", "1.5.0-beta.3"))
        self.assertFalse(is_newer_version("1.5.0-beta.3", "1.5.0"))
        self.assertFalse(is_newer_version("1.5.0-beta.2", "1.5.0-beta.3"))

    def test_release_selection_ignores_drafts_and_invalid_tags(self):
        releases = [
            {"tag_name": "v1.5.0-beta.4"},
            {"tag_name": "v1.5.0", "name": "Stable release"},
            {"tag_name": "v9.0.0", "draft": True},
            {"tag_name": "not-a-version"},
            None,
        ]

        selected = find_newer_release(releases, "1.5.0-beta.3")

        self.assertEqual(selected["tag_name"], "v1.5.0")

    def test_older_public_release_is_not_offered_as_an_update(self):
        releases = [{"tag_name": "v1.2.6"}]

        self.assertIsNone(find_newer_release(releases, "1.5.0-beta.3"))

    def test_release_page_url_uses_the_configured_github_repository(self):
        self.assertEqual(
            release_page_url("v1.5.0-beta.4"),
            "https://github.com/derycode50/hotel-pos/releases/tag/v1.5.0-beta.4",
        )


class HotelAppStartupTests(unittest.TestCase):
    def test_tk_window_title_method_is_not_shadowed(self):
        self.assertIs(HotelApp.title, tk.Tk.title)

    def test_website_admin_url_requires_http_or_https_without_credentials(self):
        self.assertEqual(
            HotelApp.normalize_website_url("bagulegacyhomes.online/admin"),
            "https://bagulegacyhomes.online/admin",
        )
        with self.assertRaises(ValueError):
            HotelApp.normalize_website_url("file:///C:/Users/admin/secret.txt")
        with self.assertRaises(ValueError):
            HotelApp.normalize_website_url("https://admin:secret@example.com")

    def test_room_photo_validation_accepts_images_and_rejects_invalid_files(self):
        with tempfile.TemporaryDirectory() as directory:
            image_path = os.path.join(directory, "room.png")
            Image.new("RGB", (4, 3)).save(image_path)
            HotelApp.validate_image(image_path)

            invalid_path = os.path.join(directory, "not-an-image.png")
            with open(invalid_path, "w", encoding="utf-8") as invalid_file:
                invalid_file.write("not an image")
            with self.assertRaises(ValueError):
                HotelApp.validate_image(invalid_path)


class HotelBusinessTests(unittest.TestCase):
    def setUp(self):
        handle, path = tempfile.mkstemp(suffix=".db")
        os.close(handle)
        os.unlink(path)
        self.db = Database(path)
        admin = self.db.conn.execute("SELECT id FROM users WHERE username='admin'").fetchone()
        self.admin_id = admin["id"]
        rt = self.db.conn.execute("SELECT id FROM room_types WHERE name='Standard Single'").fetchone()
        self.room_type_id = rt["id"]
        self.db.conn.execute(
            "INSERT INTO rooms(room_number,room_type_id,status,cleaning_status) VALUES ('101',?, 'Available','Ready')",
            (self.room_type_id,),
        )
        self.db.conn.execute(
            "INSERT INTO guests(guest_ref,full_name,created_at) VALUES ('G-TEST','Test Guest','2026-01-01')"
        )
        self.db.conn.commit()
        self.guest_id = self.db.conn.execute("SELECT id FROM guests WHERE guest_ref='G-TEST'").fetchone()["id"]
        self.room_id = self.db.conn.execute("SELECT id FROM rooms WHERE room_number='101'").fetchone()["id"]

    def tearDown(self):
        self.db.conn.close()

    def test_receipt_numbers_remain_unique_when_generated_at_same_time(self):
        with patch("hotel_app.datetime") as mocked_datetime:
            mocked_datetime.now.return_value.strftime.return_value = "20261203000000000000"
            first = self.db.new_receipt_number(1)
            second = self.db.new_receipt_number(1)

        self.assertNotEqual(first, second)

    def test_business_profile_defaults_are_seeded(self):
        self.assertEqual(self.db.setting("hotel_name"), "Derycode Hotel")
        self.assertEqual(self.db.setting("currency"), "UGX")
        self.assertEqual(self.db.setting("theme"), "Warm Luxury")
        self.assertEqual(self.db.setting("logo_path"), "")
        self.assertEqual(self.db.setting("website_admin_url"), "")

    def test_accounting_page_roles_and_chart_are_seeded(self):
        codes = {account["code"] for account in self.db.chart_of_accounts()}
        accountant = self.db.conn.execute(
            "SELECT id FROM roles WHERE name='Accountant'"
        ).fetchone()

        self.assertTrue({"1000", "1100", "2100", "2200", "4000", "4100"} <= codes)
        self.assertIsNotNone(accountant)
        self.assertTrue(callable(HotelApp.accounting))

    def test_dashboard_stats_show_zero_activity_without_bookings(self):
        stats = self.db.dashboard_stats("2026-04-14")

        self.assertEqual(stats["total_rooms"], 1)
        self.assertEqual(stats["available"], 1)
        self.assertEqual(stats["occupied"], 0)
        self.assertEqual(stats["reserved"], 0)
        self.assertEqual(stats["occupancy"], 0)
        self.assertEqual(stats["arrivals"], 0)
        self.assertEqual(stats["departures"], 0)
        self.assertEqual(stats["revenue_today"], 0)
        self.assertEqual(stats["revenue_month"], 0)
        self.assertEqual(stats["outstanding"], 0)

    def test_dashboard_stats_use_room_booking_payment_and_tax_records(self):
        today = "2026-04-14"
        self.db.conn.execute("UPDATE settings SET value='10' WHERE key='tax_rate'")
        self.db.conn.commit()
        base_price = self.db.conn.execute(
            "SELECT base_price FROM room_types WHERE id=?", (self.room_type_id,)
        ).fetchone()["base_price"]
        booking_id, _ = self.db.create_booking(
            self.guest_id, self.room_type_id, self.room_id,
            today, "2026-04-15", 0, 100, self.admin_id,
        )
        service_id = self.db.conn.execute(
            "INSERT INTO services(name,price) VALUES ('Test service',5000)"
        ).lastrowid
        self.db.conn.execute(
            """INSERT INTO service_charges(booking_id,service_id,quantity,amount,charged_at)
               VALUES (?,?,1,5000,?)""",
            (booking_id, service_id, today),
        )
        self.db.conn.commit()
        self.db.record_payment(booking_id, self.admin_id, 200, "Cash")
        self.db.conn.execute(
            "UPDATE payments SET created_at=? WHERE booking_id=?",
            (today + "T12:00:00", booking_id),
        )
        self.db.conn.commit()
        self.db.check_in(booking_id, self.room_id, self.admin_id)
        self.db.conn.commit()

        stats = self.db.dashboard_stats(today)
        taxable_total = (base_price + 5000) * 1.1

        self.assertEqual(stats["occupied"], 1)
        self.assertEqual(stats["reserved"], 0)
        self.assertEqual(stats["occupancy"], 100)
        self.assertEqual(stats["arrivals"], 1)
        self.assertEqual(stats["revenue_today"], 300)
        self.assertEqual(stats["revenue_month"], 300)
        self.assertEqual(stats["outstanding"], round(taxable_total - 300, 2))

    def test_warm_luxury_upgrade_only_migrates_the_previous_default_once(self):
        self.db.conn.execute("UPDATE settings SET value='Ocean' WHERE key='theme'")
        self.db.conn.execute("DELETE FROM settings WHERE key='warm_luxury_theme_migration'")
        self.db.conn.commit()
        path = self.db.path
        self.db.conn.close()

        self.db = Database(path)
        self.assertEqual(self.db.setting("theme"), "Warm Luxury")
        self.db.conn.execute("UPDATE settings SET value='Ocean' WHERE key='theme'")
        self.db.conn.commit()
        self.db.conn.close()

        self.db = Database(path)
        self.assertEqual(self.db.setting("theme"), "Ocean")

    def test_double_booking_is_prevented(self):
        arrival = date.today().isoformat()
        departure = (date.today() + timedelta(days=2)).isoformat()
        self.db.create_booking(self.guest_id, self.room_type_id, self.room_id,
                               arrival, departure, 0, 0, self.admin_id)
        with self.assertRaises(ValueError):
            self.db.create_booking(self.guest_id, self.room_type_id, self.room_id,
                                   arrival, departure, 0, 0, self.admin_id)

    def test_check_in_and_checkout_update_status(self):
        arrival = date.today().isoformat()
        departure = (date.today() + timedelta(days=1)).isoformat()
        booking_id, _ = self.db.create_booking(
            self.guest_id, self.room_type_id, self.room_id,
            arrival, departure, 0, 5000, self.admin_id,
        )
        self.db.check_in(booking_id, self.room_id, self.admin_id)
        room = self.db.conn.execute("SELECT status FROM rooms WHERE id=?", (self.room_id,)).fetchone()
        self.assertEqual(room["status"], "Occupied")
        result = self.db.checkout(booking_id, self.admin_id, 100000, "Cash")
        room = self.db.conn.execute("SELECT status,cleaning_status FROM rooms WHERE id=?", (self.room_id,)).fetchone()
        self.assertEqual(room["status"], "Dirty")
        self.assertEqual(room["cleaning_status"], "Dirty")
        self.assertIn("invoice", result)

    def test_departure_must_follow_arrival(self):
        today = date.today().isoformat()
        with self.assertRaises(ValueError):
            self.db.create_booking(self.guest_id, self.room_type_id, self.room_id,
                                   today, today, 0, 0, self.admin_id)

    def test_record_payment_saves_correct_method_and_receipt(self):
        arrival = date.today().isoformat()
        departure = (date.today() + timedelta(days=1)).isoformat()
        booking_id, _ = self.db.create_booking(
            self.guest_id, self.room_type_id, self.room_id,
            arrival, departure, 0, 0, self.admin_id,
        )

        receipt = self.db.record_payment(booking_id, self.admin_id, 12500, "Bank transfer")
        payment = self.db.conn.execute(
            "SELECT receipt_number,amount,method,kind,status FROM payments WHERE booking_id=?",
            (booking_id,),
        ).fetchone()

        self.assertEqual(payment["receipt_number"], receipt)
        self.assertEqual(payment["amount"], 12500)
        self.assertEqual(payment["method"], "Bank transfer")
        self.assertEqual(payment["kind"], "Payment")
        self.assertEqual(payment["status"], "Completed")

    def test_record_payment_rejects_nonpositive_amount(self):
        arrival = date.today().isoformat()
        departure = (date.today() + timedelta(days=1)).isoformat()
        booking_id, _ = self.db.create_booking(
            self.guest_id, self.room_type_id, self.room_id,
            arrival, departure, 0, 0, self.admin_id,
        )

        with self.assertRaises(ValueError):
            self.db.record_payment(booking_id, self.admin_id, 0, "Cash")

    def test_audit_logging_does_not_commit_a_caller_transaction(self):
        self.db.conn.execute("BEGIN")

        self.db.log(self.admin_id, "TEST_TRANSACTION", "must roll back")
        self.db.conn.rollback()

        self.assertEqual(self.db.conn.execute(
            "SELECT COUNT(*) FROM audit_logs WHERE action='TEST_TRANSACTION'"
        ).fetchone()[0], 0)

    def test_booking_failure_rolls_back_audit_and_business_records(self):
        self.db.conn.execute(
            """CREATE TRIGGER reject_room_reservation
               BEFORE UPDATE OF status ON rooms
               BEGIN SELECT RAISE(ABORT, 'reservation rejected'); END"""
        )
        self.db.conn.commit()
        arrival = date.today().isoformat()
        departure = (date.today() + timedelta(days=1)).isoformat()

        with self.assertRaises(sqlite3.IntegrityError):
            self.db.create_booking(
                self.guest_id, self.room_type_id, self.room_id,
                arrival, departure, 0, 1000, self.admin_id,
            )

        self.assertEqual(self.db.conn.execute("SELECT COUNT(*) FROM bookings").fetchone()[0], 0)
        self.assertEqual(self.db.conn.execute("SELECT COUNT(*) FROM payments").fetchone()[0], 0)
        self.assertEqual(self.db.conn.execute("SELECT COUNT(*) FROM audit_logs").fetchone()[0], 0)
        room = self.db.conn.execute("SELECT status FROM rooms WHERE id=?", (self.room_id,)).fetchone()
        self.assertEqual(room["status"], "Available")

    def test_booking_rejects_negative_or_excessive_deposits(self):
        arrival = date.today().isoformat()
        departure = (date.today() + timedelta(days=1)).isoformat()

        for deposit in (-1, 80001):
            with self.subTest(deposit=deposit):
                with self.assertRaises(ValueError):
                    self.db.create_booking(
                        self.guest_id, self.room_type_id, self.room_id,
                        arrival, departure, 0, deposit, self.admin_id,
                    )

        self.assertEqual(self.db.conn.execute("SELECT COUNT(*) FROM bookings").fetchone()[0], 0)

    def test_checkout_rounds_tax_and_total_to_currency_minor_units(self):
        self.db.conn.execute(
            "UPDATE room_types SET base_price=100.05 WHERE id=?", (self.room_type_id,)
        )
        self.db.conn.execute("UPDATE settings SET value='10' WHERE key='tax_rate'")
        self.db.conn.commit()
        arrival = date.today().isoformat()
        departure = (date.today() + timedelta(days=1)).isoformat()
        booking_id, _ = self.db.create_booking(
            self.guest_id, self.room_type_id, self.room_id,
            arrival, departure, 0, 0, self.admin_id,
        )

        result = self.db.checkout(booking_id, self.admin_id, 110.05, "Cash")

        self.assertEqual(result["subtotal"], Decimal("100.05"))
        self.assertEqual(result["tax"], Decimal("10.00"))
        self.assertEqual(result["total"], Decimal("110.05"))

    def test_booking_payment_and_invoice_post_balanced_ledger_entries(self):
        self.db.conn.execute(
            "UPDATE room_types SET base_price=1000.05 WHERE id=?", (self.room_type_id,)
        )
        self.db.conn.execute("UPDATE settings SET value='10' WHERE key='tax_rate'")
        self.db.conn.commit()
        arrival = date.today().isoformat()
        departure = (date.today() + timedelta(days=1)).isoformat()
        booking_id, _ = self.db.create_booking(
            self.guest_id, self.room_type_id, self.room_id,
            arrival, departure, 0, 25, self.admin_id,
        )

        result = self.db.checkout(booking_id, self.admin_id, 1075.05, "Cash")

        self.assertEqual(result["total"], Decimal("1100.05"))
        entries = self.db.conn.execute(
            """SELECT e.source_type,SUM(l.debit_cents) debits,SUM(l.credit_cents) credits
               FROM journal_entries e JOIN journal_lines l ON l.entry_id=e.id
               WHERE e.booking_id=? GROUP BY e.id""",
            (booking_id,),
        ).fetchall()
        self.assertEqual({entry["source_type"] for entry in entries}, {"payment", "invoice"})
        for entry in entries:
            self.assertEqual(entry["debits"], entry["credits"])
        listed_entries = self.db.journal_entries()
        self.assertEqual(len(listed_entries), 3)
        invoice_entry = next(
            entry for entry in listed_entries if entry["source_type"] == "invoice"
        )
        invoice_lines = self.db.journal_entry_lines(invoice_entry["entry_number"])
        self.assertEqual(len(invoice_lines), 5)

        trial_balance = self.db.trial_balance()
        self.assertEqual(trial_balance["total_debits"], trial_balance["total_credits"])
        balances = {account["code"]: account for account in trial_balance["accounts"]}
        self.assertEqual(balances["1000"]["debit_balance"], Decimal("1100.05"))
        self.assertEqual(balances["4000"]["credit_balance"], Decimal("1000.05"))
        self.assertEqual(balances["2200"]["credit_balance"], Decimal("100.00"))
        self.assertEqual(self.db.accounting_coverage(), {
            "unposted_payments": 0,
            "unposted_invoices": 0,
        })

    def test_unbalanced_journal_is_rejected_without_writing(self):
        with self.assertRaises(ValueError):
            self.db.post_journal_entry(
                "manual", 1, None, "Invalid unbalanced entry",
                [("1000", 10, 0), ("4000", 0, 9)], self.admin_id,
            )

        self.assertEqual(self.db.conn.execute(
            "SELECT COUNT(*) FROM journal_entries WHERE source_type='manual'"
        ).fetchone()[0], 0)


if __name__ == "__main__":
    unittest.main()
   