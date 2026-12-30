"""Versioned, transactional SQLite schema upgrades."""

import sqlite3


class UnsupportedSchema(sqlite3.DatabaseError):
    """The database schema requires a newer release of JobTrack AI."""


MIGRATIONS = (
    (
        """
        CREATE TABLE IF NOT EXISTS applications (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            company TEXT NOT NULL,
            title TEXT NOT NULL,
            location TEXT NOT NULL,
            salary TEXT NOT NULL,
            url TEXT NOT NULL,
            application_date TEXT,
            status TEXT NOT NULL
        )
        """,
    ),
    (
        "ALTER TABLE applications ADD COLUMN deadline TEXT",
        "ALTER TABLE applications ADD COLUMN notes TEXT NOT NULL DEFAULT ''",
        "ALTER TABLE applications ADD COLUMN follow_up_date TEXT",
        "CREATE INDEX applications_by_date ON applications (application_date)",
    ),
    (
        """
        CREATE TABLE job_descriptions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            text TEXT NOT NULL
        )
        """,
    ),
)
SCHEMA_VERSION = len(MIGRATIONS)


def _read_version(connection: sqlite3.Connection) -> int:
    version = int(connection.execute("PRAGMA user_version").fetchone()[0])
    if not 0 <= version <= SCHEMA_VERSION:
        raise UnsupportedSchema(f"Unsupported database schema version {version}.")
    return version


def migrate(connection: sqlite3.Connection) -> None:
    if _read_version(connection) == SCHEMA_VERSION:
        return

    connection.execute("BEGIN IMMEDIATE")
    # Another session may have upgraded the database while we waited for the lock.
    current_version = _read_version(connection)
    for version, statements in enumerate(MIGRATIONS[current_version:], start=current_version + 1):
        for statement in statements:
            connection.execute(statement)
        connection.execute(f"PRAGMA user_version = {version}")
