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
    (
        """
        CREATE TABLE automation_runs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            workflow TEXT NOT NULL,
            event_key TEXT NOT NULL,
            request_hash TEXT NOT NULL,
            state TEXT NOT NULL CHECK (state IN ('pending', 'succeeded', 'duplicate', 'skipped', 'retryable', 'failed')),
            application_id INTEGER,
            event_at TEXT,
            attempts INTEGER NOT NULL DEFAULT 0,
            replays INTEGER NOT NULL DEFAULT 0,
            result TEXT NOT NULL DEFAULT '{}',
            last_error TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            UNIQUE (workflow, event_key)
        )
        """,
        """
        CREATE TABLE automation_attempts (
            run_id INTEGER NOT NULL REFERENCES automation_runs(id),
            number INTEGER NOT NULL,
            state TEXT NOT NULL,
            error TEXT,
            occurred_at TEXT NOT NULL,
            PRIMARY KEY (run_id, number)
        )
        """,
        "CREATE INDEX automation_by_application_event ON automation_runs (workflow, application_id, event_at)",
        "CREATE INDEX automation_by_updated_time ON automation_runs (updated_at DESC, id DESC)",
    ),
    (
        "ALTER TABLE applications ADD COLUMN has_been_submitted INTEGER NOT NULL DEFAULT 0 CHECK (has_been_submitted IN (0, 1))",
        """
        UPDATE applications SET has_been_submitted = 1
        WHERE status <> 'Saved' OR EXISTS (
            SELECT 1 FROM automation_runs
            WHERE workflow = 'status_update' AND state = 'succeeded' AND application_id = applications.id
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
