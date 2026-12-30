"""SQLite persistence and queries for job applications."""

import sqlite3
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

from jobtrack.duplicates import ApplicationIdentity, DuplicateIndex
from jobtrack.migrations import migrate
from jobtrack.models import Application, ApplicationDetails, JobDescription, Status, validate_job_description


class ApplicationNotFound(LookupError):
    """An application no longer exists."""


class DuplicateApplication(ValueError):
    """Another application already tracks the same listing or role."""


class JobDescriptionNotFound(LookupError):
    """A saved job description no longer exists."""


@dataclass(frozen=True)
class ImportResult:
    added: int
    skipped_duplicates: int


class ApplicationRepository:
    def __init__(self, path: Path) -> None:
        self.path = path

    @contextmanager
    def connection(self) -> Iterator[sqlite3.Connection]:
        connection = sqlite3.connect(self.path)
        try:
            connection.row_factory = sqlite3.Row
            connection.execute("PRAGMA foreign_keys = ON")
            connection.create_function("casefold", 1, str.casefold, deterministic=True)
            with connection:
                yield connection
        finally:
            connection.close()

    def initialize(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connection() as connection:
            migrate(connection)

    def check_database(self) -> None:
        with self.connection() as connection:
            connection.execute("SELECT id FROM applications LIMIT 1").fetchone()
            connection.execute("SELECT id FROM job_descriptions LIMIT 1").fetchone()
            connection.execute("SELECT id FROM automation_runs LIMIT 1").fetchone()
            connection.execute("SELECT run_id FROM automation_attempts LIMIT 1").fetchone()

    def get(self, application_id: int) -> Application:
        with self.connection() as connection:
            return read_application(connection, application_id)

    def save_job_description(self, text: str, description_id: int | None = None) -> int:
        text = validate_job_description(text)
        with self.connection() as connection:
            if description_id is None:
                cursor = connection.execute("INSERT INTO job_descriptions (text) VALUES (?)", (text,))
                assert cursor.lastrowid is not None
                return cursor.lastrowid
            cursor = connection.execute("UPDATE job_descriptions SET text = ? WHERE id = ?", (text, description_id))
            if cursor.rowcount == 0:
                raise JobDescriptionNotFound(description_id)
            return description_id

    def list_job_descriptions(self) -> list[JobDescription]:
        with self.connection() as connection:
            rows = connection.execute("SELECT id, text FROM job_descriptions ORDER BY id DESC")
            return [JobDescription(row["id"], row["text"]) for row in rows]

    def add(self, details: ApplicationDetails) -> int:
        with self.connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            return insert_application(connection, details)

    def update(self, application_id: int, details: ApplicationDetails) -> None:
        details = details.validated()
        with self.connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            previous = connection.execute(
                "SELECT company, title, location, url FROM applications WHERE id = ?", (application_id,)
            ).fetchone()
            if previous is None:
                raise ApplicationNotFound(application_id)

            identity = _identity(details)
            if identity != _row_identity(previous) and _duplicate_index(connection, application_id).contains(identity):
                raise DuplicateApplication("Another application already tracks this listing or role.")

            connection.execute(
                """
                UPDATE applications
                SET company = ?, title = ?, location = ?, salary = ?, url = ?, application_date = ?, status = ?,
                    deadline = ?, notes = ?, follow_up_date = ?, has_been_submitted = MAX(has_been_submitted, ?)
                WHERE id = ?
                """,
                (*_values(details), details.status != Status.SAVED, application_id),
            )

    def import_applications(self, records: Iterable[ApplicationDetails]) -> ImportResult:
        added = skipped = 0
        with self.connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            index = _duplicate_index(connection)
            for record in records:
                details = record.validated()
                identity = _identity(details)
                if index.contains(identity):
                    skipped += 1
                    continue
                _insert(connection, details)
                index.add(identity)
                added += 1
        return ImportResult(added, skipped)

    def delete(self, application_id: int) -> None:
        with self.connection() as connection:
            cursor = connection.execute("DELETE FROM applications WHERE id = ?", (application_id,))
            if cursor.rowcount == 0:
                raise ApplicationNotFound(application_id)

    def list(self, query: str = "", status: Status | None = None) -> list[Application]:
        sql = "SELECT * FROM applications WHERE 1 = 1"
        params: list[str] = []
        term = query.strip().casefold()
        if term:
            sql += """
                AND (instr(casefold(company), ?) > 0 OR instr(casefold(title), ?) > 0
                     OR instr(casefold(location), ?) > 0)
            """
            params.extend((term, term, term))
        if status is not None:
            sql += " AND status = ?"
            params.append(status.value)
        sql += " ORDER BY application_date DESC, id DESC"
        with self.connection() as connection:
            return [_application(row) for row in connection.execute(sql, params)]

    def status_counts(self) -> dict[Status, int]:
        with self.connection() as connection:
            return _status_counts(connection)

    def weekly_counts(self, as_of: date) -> dict[date, int]:
        """Count dated submissions in the eight Monday-start weeks ending at as_of."""
        with self.connection() as connection:
            return _weekly_counts(connection, as_of)

    def dashboard_counts(self, as_of: date) -> tuple[dict[Status, int], dict[date, int]]:
        with self.connection() as connection:
            connection.execute("BEGIN")
            return _status_counts(connection), _weekly_counts(connection, as_of)


def _status_counts(connection: sqlite3.Connection) -> dict[Status, int]:
    counts = dict.fromkeys(Status, 0)
    for row in connection.execute("SELECT status, COUNT(*) AS count FROM applications GROUP BY status"):
        counts[Status(row["status"])] = row["count"]
    return counts


def _weekly_counts(connection: sqlite3.Connection, as_of: date) -> dict[date, int]:
    current_week = as_of - timedelta(days=as_of.weekday())
    counts = dict.fromkeys((current_week - timedelta(weeks=offset) for offset in range(7, -1, -1)), 0)
    daily_counts = connection.execute(
        """
        SELECT application_date, COUNT(*) AS count
        FROM applications
        WHERE has_been_submitted = 1 AND application_date BETWEEN ? AND ?
        GROUP BY application_date
        """,
        (next(iter(counts)).isoformat(), as_of.isoformat()),
    )
    for row in daily_counts:
        applied_on = date.fromisoformat(row["application_date"])
        counts[applied_on - timedelta(days=applied_on.weekday())] += row["count"]
    return counts


def read_application(connection: sqlite3.Connection, application_id: int) -> Application:
    row = connection.execute("SELECT * FROM applications WHERE id = ?", (application_id,)).fetchone()
    if row is None:
        raise ApplicationNotFound(application_id)
    return _application(row)


def insert_application(connection: sqlite3.Connection, details: ApplicationDetails) -> int:
    """Insert into an active write transaction using the standard duplicate rules."""
    details = details.validated()
    if _duplicate_index(connection).contains(_identity(details)):
        raise DuplicateApplication("You already track an application for this listing or role.")
    return _insert(connection, details)


def _insert(connection: sqlite3.Connection, details: ApplicationDetails) -> int:
    cursor = connection.execute(
        """
        INSERT INTO applications (
            company, title, location, salary, url, application_date, status, deadline, notes, follow_up_date,
            has_been_submitted
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (*_values(details), details.status != Status.SAVED),
    )
    assert cursor.lastrowid is not None
    return cursor.lastrowid


def _identity(details: ApplicationDetails) -> ApplicationIdentity:
    return ApplicationIdentity.from_fields(details.company, details.title, details.location, details.url)


def _row_identity(row: sqlite3.Row) -> ApplicationIdentity:
    return ApplicationIdentity.from_fields(row["company"], row["title"], row["location"], row["url"])


def _duplicate_index(connection: sqlite3.Connection, excluded_id: int | None = None) -> DuplicateIndex:
    index = DuplicateIndex()
    for row in connection.execute("SELECT id, company, title, location, url FROM applications"):
        if row["id"] != excluded_id:
            index.add(_row_identity(row))
    return index


def _values(details: ApplicationDetails) -> tuple[str | None, ...]:
    return (
        details.company,
        details.title,
        details.location,
        details.salary,
        details.url,
        details.application_date.isoformat() if details.application_date else None,
        details.status.value,
        details.deadline.isoformat() if details.deadline else None,
        details.notes,
        details.follow_up_date.isoformat() if details.follow_up_date else None,
    )


def _application(row: sqlite3.Row) -> Application:
    return Application(
        id=row["id"],
        details=ApplicationDetails(
            company=row["company"],
            title=row["title"],
            location=row["location"],
            salary=row["salary"],
            url=row["url"],
            application_date=date.fromisoformat(row["application_date"]) if row["application_date"] else None,
            status=Status(row["status"]),
            deadline=date.fromisoformat(row["deadline"]) if row["deadline"] else None,
            notes=row["notes"],
            follow_up_date=date.fromisoformat(row["follow_up_date"]) if row["follow_up_date"] else None,
        ),
    )
