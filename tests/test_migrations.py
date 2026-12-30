import sqlite3
from collections.abc import Callable
from contextlib import closing
from dataclasses import replace
from datetime import date
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from jobtrack.migrations import MIGRATIONS, SCHEMA_VERSION, UnsupportedSchema
from jobtrack.models import MAX_JOB_DESCRIPTION_CHARS, Application, ApplicationDetails, JobDescription, Status, ValidationError
from jobtrack.repository import ApplicationRepository, JobDescriptionNotFound


@pytest.fixture
def mvp_database(tmp_path: Path) -> Path:
    path = tmp_path / "mvp.sqlite3"
    with closing(sqlite3.connect(path)) as connection, connection:
        connection.execute("""
            CREATE TABLE applications (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                company TEXT NOT NULL,
                title TEXT NOT NULL,
                location TEXT NOT NULL,
                salary TEXT NOT NULL,
                url TEXT NOT NULL,
                application_date TEXT,
                status TEXT NOT NULL
            )
        """)
        connection.executemany("INSERT INTO applications VALUES (?, ?, ?, ?, ?, ?, ?, ?)", [
            (17, "Acme", "Engineer", "Remote", "USD 100,000", "https://example.com/job", "2025-05-12", "Applied"),
            (29, "Acme", "Engineer", "Remote", "", "https://example.com/job", None, "Saved"),
        ])
    return path


def test_upgrade_preserves_existing_ids_and_fields_and_is_repeatable(mvp_database: Path) -> None:
    repository = ApplicationRepository(mvp_database)
    repository.initialize()
    repository.initialize()

    first = ApplicationDetails(
        "Acme", "Engineer", "Remote", "USD 100,000", "https://example.com/job", date(2025, 5, 12), Status.APPLIED,
    )
    second = replace(first, salary="", application_date=None, status=Status.SAVED)
    assert repository.list() == [Application(17, first), Application(29, second)]
    updated = replace(second, deadline=date(2025, 6, 1), notes="Revisit later", follow_up_date=date(2025, 5, 16))
    repository.update(29, updated)
    assert repository.add(replace(first, company="Other", url="")) > 29
    assert Application(29, updated) in repository.list()
    with closing(sqlite3.connect(mvp_database)) as connection:
        assert connection.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION


def test_failed_upgrade_rolls_back_schema_and_data(mvp_database: Path) -> None:
    with closing(sqlite3.connect(mvp_database)) as connection, connection:
        connection.execute("CREATE INDEX applications_by_date ON applications (company)")
    with pytest.raises(sqlite3.OperationalError, match="already exists"):
        ApplicationRepository(mvp_database).initialize()
    with closing(sqlite3.connect(mvp_database)) as connection, connection:
        assert connection.execute("PRAGMA user_version").fetchone()[0] == 0
        assert "deadline" not in {row[1] for row in connection.execute("PRAGMA table_info(applications)")}
        assert connection.execute("SELECT id FROM applications ORDER BY id").fetchall() == [(17,), (29,)]
        connection.execute("DROP INDEX applications_by_date")
    ApplicationRepository(mvp_database).initialize()
    assert len(ApplicationRepository(mvp_database).list()) == 2


def test_newer_schema_is_rejected_without_changes(mvp_database: Path) -> None:
    with closing(sqlite3.connect(mvp_database)) as connection, connection:
        connection.execute("PRAGMA user_version = 999")
    with pytest.raises(UnsupportedSchema):
        ApplicationRepository(mvp_database).initialize()
    with closing(sqlite3.connect(mvp_database)) as connection:
        assert connection.execute("PRAGMA user_version").fetchone()[0] == 999
        assert connection.execute("SELECT COUNT(*) FROM applications").fetchone()[0] == 2


def test_v03_migration_preserves_v02_data_and_saves_descriptions(mvp_database: Path) -> None:
    with closing(sqlite3.connect(mvp_database)) as connection, connection:
        for statement in MIGRATIONS[1]:
            connection.execute(statement)
        connection.execute("UPDATE applications SET notes = 'Original notes', deadline = '2025-06-02' WHERE id = 17")
        connection.execute("PRAGMA user_version = 2")

    repository = ApplicationRepository(mvp_database)
    repository.initialize()
    assert [app.id for app in repository.list()] == [17, 29]
    assert repository.list()[0].details.notes == "Original notes"
    assert repository.list()[0].details.deadline == date(2025, 6, 2)
    description_id = repository.save_job_description("\nRequired: Python\nPreferred: SQL ")
    reopened = ApplicationRepository(mvp_database)
    reopened.initialize()
    expected = [JobDescription(description_id, "Required: Python\nPreferred: SQL")]
    assert reopened.list_job_descriptions() == expected
    assert reopened.save_job_description("Required: Python", description_id) == description_id
    with pytest.raises(ValidationError, match="Paste a job description"):
        reopened.save_job_description("  ", description_id)
    with pytest.raises(ValidationError, match="20,000"):
        reopened.save_job_description("x" * (MAX_JOB_DESCRIPTION_CHARS + 1))
    with pytest.raises(JobDescriptionNotFound):
        reopened.save_job_description("Required: Python", description_id + 1)
    assert reopened.list_job_descriptions() == [JobDescription(description_id, "Required: Python")]


def test_api_health_upgrades_the_existing_database_before_serving_records(
    mvp_database: Path, api_client: Callable[..., TestClient],
) -> None:
    with api_client(mvp_database) as api:
        assert api.get("/health").status_code == 200
        items = api.get("/api/v1/applications").json()
        assert [item["id"] for item in items] == [17, 29]
        assert items[0]["details"]["company"] == "Acme"
        assert items[0]["details"]["salary"] == "USD 100,000"
        assert items[1]["details"]["status"] == "Saved"
        assert api.get("/api/v1/job-descriptions").json() == []
        assert api.get("/health").status_code == 200
    with closing(sqlite3.connect(mvp_database)) as connection:
        assert connection.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION
        assert connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"


def test_v05_migrates_a_v04_database_without_changing_user_records(
    mvp_database: Path, api_client: Callable[..., TestClient],
) -> None:
    with closing(sqlite3.connect(mvp_database)) as connection, connection:
        for statements in MIGRATIONS[1:3]:
            for statement in statements:
                connection.execute(statement)
        connection.execute("UPDATE applications SET notes = 'Original notes', follow_up_date = '2026-01-05' WHERE id = 17")
        connection.execute("INSERT INTO job_descriptions (id, text) VALUES (9, 'Saved description')")
        connection.execute("PRAGMA user_version = 3")
        existing = connection.execute("SELECT * FROM applications ORDER BY id").fetchall()
        descriptions = connection.execute("SELECT * FROM job_descriptions ORDER BY id").fetchall()

    with api_client(mvp_database) as api:
        assert api.get("/health").status_code == 200
        assert api.get("/api/v1/automation/activity").json()["recent"] == []
        assert api.get("/api/v1/job-descriptions").json() == [{"id": 9, "text": "Saved description"}]

    with closing(sqlite3.connect(mvp_database)) as connection:
        assert connection.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION == 5
        assert [row[:-1] for row in connection.execute("SELECT * FROM applications ORDER BY id")] == existing
        assert connection.execute("SELECT * FROM job_descriptions ORDER BY id").fetchall() == descriptions
        assert connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"


def test_submission_migration_uses_available_history_and_preserves_old_reports(
    mvp_database: Path, api_client: Callable[..., TestClient],
) -> None:
    with closing(sqlite3.connect(mvp_database)) as connection, connection:
        for statements in MIGRATIONS[1:4]:
            for statement in statements:
                connection.execute(statement)
        connection.execute("UPDATE applications SET application_date = '2026-01-05' WHERE id IN (17, 29)")
        connection.execute("""
            INSERT INTO applications (id, company, title, location, salary, url, application_date, status)
            VALUES (30, 'Historical', 'Engineer', '', '', '', '2026-01-05', 'Saved')
        """)
        connection.execute("""
            INSERT INTO automation_runs (workflow, event_key, request_hash, state, application_id, result, created_at, updated_at)
            VALUES ('status_update', 'mock-inbox:old-interview', 'old-hash', 'succeeded', 30,
                    '{"action":"status_changed","status":"Interviewing"}', '2026-01-06T12:00:00Z', '2026-01-06T12:00:00Z'),
                   ('weekly_report', '2026-01-05', 'old-report-hash', 'succeeded', NULL,
                    '{"notification":{"message":{"submitted":3}}}', '2026-01-12T12:00:00Z', '2026-01-12T12:00:00Z')
        """)
        connection.execute("PRAGMA user_version = 4")

    with api_client(mvp_database) as api:
        path = "/api/v1/automation/reports/weekly"
        fixed = api.post(path, json={"week_start": "2026-01-05"}).json()
        assert fixed["result"]["notification"]["message"]["submitted"] == 2
        assert api.post(path, json={"week_start": "2026-01-05"}).json()["id"] == fixed["id"]
        recorded = api.get("/api/v1/automation/activity").json()["recent"]
        assert next(row for row in recorded if row["event_key"] == "2026-01-05")["result"]["notification"]["message"]["submitted"] == 3

    with closing(sqlite3.connect(mvp_database)) as connection:
        assert connection.execute("SELECT id, has_been_submitted FROM applications ORDER BY id").fetchall() == [
            (17, 1), (29, 0), (30, 1),
        ]
