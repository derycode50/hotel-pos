"""The existing local file, dressed in the seam. Behaviour is unchanged."""
from __future__ import annotations

from datetime import date

from repository import NAMED_QUERIES, Repository


class SqliteRepository(Repository):
    def __init__(self, db):
        self.db = db

    # ── the screens' named queries ──
    def q(self, name: str, params: tuple = ()):
        """Run one of the registry's statements against the local file."""
        sql = NAMED_QUERIES.get(name)
        if sql is None:
            raise KeyError(f"unknown query: {name}")
        return self.db.conn.execute(sql, params)

    def commit(self) -> None:
        self.db.conn.commit()

    def rollback(self) -> None:
        self.db.conn.rollback()

    def setting(self, key: str) -> str:
        return self.db.setting(key)

    def log(self, user_id, action, details=""):
        self.db.log(user_id, action, details)

    def password_hash(self, password: str) -> str:
        return self.db.password_hash(password)

    def dashboard_stats(self, today: date | None = None):
        return self.db.dashboard_stats(today)

    def booking_overlap(self, room_id, arrival, departure, exclude_id=None):
        return self.db.booking_overlap(room_id, arrival, departure, exclude_id)

    def trial_balance(self, start=None, end=None):
        return self.db.trial_balance(start, end)

    def create_booking(self, **kwargs):
        return self.db.create_booking(**kwargs)

    def record_payment(self, **kwargs):
        return self.db.record_payment(**kwargs)

    def check_in(self, **kwargs):
        return self.db.check_in(**kwargs)

    def checkout(self, **kwargs):
        return self.db.checkout(**kwargs)

    def backup(self, destination: str) -> str:
        return self.db.backup(destination)

    def restore(self, source: str) -> None:
        self.db.restore(source)
