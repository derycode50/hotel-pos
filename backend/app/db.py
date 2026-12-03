"""One place that knows how to reach Postgres and how a unit of work is shaped."""
from contextlib import contextmanager

import psycopg
from psycopg.rows import dict_row

from .config import settings


@contextmanager
def connection():
    with psycopg.connect(settings.database_url, row_factory=dict_row) as conn:
        # Every write in this service is a transaction; a hotel desk cannot
        # afford a half-written booking.
        conn.execute("SET TIME ZONE 'UTC'")
        yield conn


@contextmanager
def transaction():
    with connection() as conn:
        with conn.transaction():
            yield conn


def fetch_all(sql: str, params: tuple = ()) -> list[dict]:
    with connection() as conn:
        return conn.execute(sql, params).fetchall()


def fetch_one(sql: str, params: tuple = ()) -> dict | None:
    with connection() as conn:
        return conn.execute(sql, params).fetchone()
