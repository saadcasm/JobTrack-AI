"""SQLite persistence and queries for job applications."""

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date
from pathlib import Path

from jobtrack.models import Application, ApplicationDetails, Status


class ApplicationNotFound(LookupError):
    """An application no longer exists."""


class ApplicationRepository:
    def __init__(self, path: Path) -> None:
        self.path = path

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        connection = sqlite3.connect(self.path)
        try:
            connection.row_factory = sqlite3.Row
            connection.create_function("casefold", 1, str.casefold, deterministic=True)
            with connection:
                yield connection
        finally:
            connection.close()

    def initialize(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as connection:
            connection.execute(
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
                """
            )

    def add(self, details: ApplicationDetails) -> int:
        values = _values(details.validated())
        with self._connect() as connection:
            cursor = connection.execute(
                """
                INSERT INTO applications (company, title, location, salary, url, application_date, status)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                values,
            )
            assert cursor.lastrowid is not None
            return cursor.lastrowid

    def update(self, application_id: int, details: ApplicationDetails) -> None:
        values = _values(details.validated())
        with self._connect() as connection:
            cursor = connection.execute(
                """
                UPDATE applications
                SET company = ?, title = ?, location = ?, salary = ?, url = ?, application_date = ?, status = ?
                WHERE id = ?
                """,
                (*values, application_id),
            )
            if cursor.rowcount == 0:
                raise ApplicationNotFound(application_id)

    def delete(self, application_id: int) -> None:
        with self._connect() as connection:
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
        with self._connect() as connection:
            return [_application(row) for row in connection.execute(sql, params)]

    def status_counts(self) -> dict[Status, int]:
        counts = dict.fromkeys(Status, 0)
        with self._connect() as connection:
            for row in connection.execute("SELECT status, COUNT(*) AS count FROM applications GROUP BY status"):
                counts[Status(row["status"])] = row["count"]
        return counts


def _values(details: ApplicationDetails) -> tuple[str | None, ...]:
    return (
        details.company,
        details.title,
        details.location,
        details.salary,
        details.url,
        details.application_date.isoformat() if details.application_date else None,
        details.status.value,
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
        ),
    )
