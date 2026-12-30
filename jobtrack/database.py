"""Shared SQL operations for the SQLite installation and PostgreSQL demo."""

import sqlite3
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from enum import StrEnum
from pathlib import Path
from typing import Any

import psycopg
from psycopg.rows import dict_row

from jobtrack.migrations import migrate, migrate_postgres


Row = sqlite3.Row | dict[str, Any]
Cursor = sqlite3.Cursor | psycopg.Cursor[dict[str, Any]]


class Connection:
    def __init__(self, driver: sqlite3.Connection | psycopg.Connection[dict[str, Any]]) -> None:
        self.driver = driver

    def execute(self, query: str, parameters: Sequence[object] = ()) -> Cursor:
        if isinstance(self.driver, sqlite3.Connection):
            return self.driver.execute(query, parameters)
        # Statements are application-owned SQL. Caller values always go through binding.
        values = tuple(str(value) if isinstance(value, StrEnum) else value for value in parameters)
        return self.driver.execute(query.replace("?", "%s"), values or None)


class Database:
    def __init__(self, path: Path, *, postgres_dsn: str = "", postgres_password: str = "") -> None:
        self.path = path
        self._postgres_dsn = postgres_dsn
        self._postgres_password = postgres_password

    @contextmanager
    def connection(self, *, write: bool = False, snapshot: bool = False) -> Iterator[Connection]:
        if self._postgres_dsn:
            options = {"password": self._postgres_password} if self._postgres_password else {}
            with psycopg.connect(self._postgres_dsn, row_factory=dict_row, connect_timeout=5, **options) as driver:
                if write:
                    # Serialize duplicate checks and ledger changes, as SQLite BEGIN IMMEDIATE does.
                    driver.execute("SELECT pg_advisory_xact_lock(812053, 1)")
                if snapshot:
                    driver.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
                yield Connection(driver)
            return
        driver = sqlite3.connect(self.path)
        try:
            driver.row_factory = sqlite3.Row
            driver.execute("PRAGMA foreign_keys = ON")
            with driver:
                if write or snapshot:
                    driver.execute("BEGIN IMMEDIATE" if write else "BEGIN")
                yield Connection(driver)
        finally:
            driver.close()

    def initialize(self) -> None:
        if self._postgres_dsn:
            with self.connection() as connection:
                assert isinstance(connection.driver, psycopg.Connection)
                migrate_postgres(connection.driver)
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connection() as connection:
            assert isinstance(connection.driver, sqlite3.Connection)
            migrate(connection.driver)
