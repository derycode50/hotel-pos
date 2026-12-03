"""The seam between the desktop app and whatever holds the data.

The interface is deliberately small and business-shaped: book a room, take a
payment, check someone in. It is not a table wrapper, so a different backend
can be dropped in without the screens noticing.

Today two implementations exist:

  SqliteRepository  the local file the app has always used, still the default
  ApiRepository     the hotel's own Postgres server over HTTP, with an offline
                    queue so a dropped connection never blocks the desk

Choose with the HOTEL_BACKEND environment variable (sqlite or api).
"""
from __future__ import annotations

import os
from abc import ABC, abstractmethod
from datetime import date
from typing import Any


class Repository(ABC):
    """Everything the interface is allowed to ask of the data layer."""

    # ── setup ──
    @abstractmethod
    def setting(self, key: str) -> str: ...

    @abstractmethod
    def log(self, user_id: str | None, action: str, details: str = "") -> None: ...

    @abstractmethod
    def password_hash(self, password: str) -> str: ...

    # ── reads ──
    @abstractmethod
    def dashboard_stats(self, today: date | None = None) -> dict: ...

    @abstractmethod
    def booking_overlap(self, room_id: str, arrival: str, departure: str, exclude_id: str | None = None) -> bool: ...

    @abstractmethod
    def trial_balance(self, start: date | None = None, end: date | None = None) -> list[dict]: ...

    # ── writes ──
    @abstractmethod
    def create_booking(self, **kwargs) -> dict: ...

    @abstractmethod
    def record_payment(self, **kwargs) -> dict: ...

    @abstractmethod
    def check_in(self, **kwargs) -> dict: ...

    @abstractmethod
    def checkout(self, **kwargs) -> dict: ...

    # ── housekeeping ──
    @abstractmethod
    def backup(self, destination: str) -> str: ...

    @abstractmethod
    def restore(self, source: str) -> None: ...

    # ── offline queue, if the backend has one ──
    def pending_writes(self) -> int:
        return 0

    def flush(self) -> int:
        return 0


def make_repository(db_path: str | None = None) -> Repository:
    """Pick the implementation the hotel is configured for.

    The default stays local SQLite. Nothing changes for an existing install
    until someone sets HOTEL_BACKEND=api and points HOTEL_API_URL at the server.
    """
    from hotel_app import Database

    backend = os.environ.get("HOTEL_BACKEND", "sqlite").strip().lower()
    local = Database(db_path) if db_path else Database()

    if backend == "api":
        from api_repository import ApiRepository
        return ApiRepository(
            local=local,
            base_url=os.environ.get("HOTEL_API_URL", "http://127.0.0.1:8000"),
            token=os.environ.get("HOTEL_API_TOKEN", ""),
        )

    from sqlite_repository import SqliteRepository
    return SqliteRepository(local)
