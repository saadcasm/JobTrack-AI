"""Run against a disposable schema in a caller-supplied PostgreSQL test database."""

import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Iterator
from uuid import uuid4

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg import sql
from psycopg.conninfo import make_conninfo

from jobtrack.api.main import create_app
from jobtrack.api.security import APISecurity
from jobtrack.csv_io import parse_csv
from jobtrack.matching.providers import MockProvider
from jobtrack.secrets import read_secret


@pytest.fixture
def postgres_dsn() -> Iterator[str]:
    dsn = os.environ.get("JOBTRACK_TEST_POSTGRES_DSN")
    if not dsn:
        pytest.skip("Set JOBTRACK_TEST_POSTGRES_DSN to run PostgreSQL integration tests.")
    schema = "jobtrack_test_" + uuid4().hex
    with psycopg.connect(dsn, password=read_secret("JOBTRACK_POSTGRES_PASSWORD") or None, autocommit=True) as db:
        db.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
        try:
            yield make_conninfo(dsn, options=f"-c search_path={schema}")
        finally:
            db.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))


def test_postgres_tracker_and_automation(postgres_dsn: str, tmp_path: Path) -> None:
    user_key, automation_key = "user-" + "0" * 40, "automation-" + "1" * 40
    url = "http://127.0.0.1"
    applications = "/api/v1/applications"
    automation = "/api/v1/automation"
    options = dict(
        database_path=tmp_path / "unused.sqlite3", provider_factory=MockProvider,
        postgres_dsn=postgres_dsn, security=APISecurity(user_key, automation_key),
    )
    role = {"company": "Straße Labs", "title": "Engineer", "status": "Applied", "application_date": "2026-01-05"}
    with TestClient(create_app(**options), base_url=url, headers={"X-API-Key": user_key}) as client:
        assert client.get("/health").status_code == 200
        with ThreadPoolExecutor(max_workers=2) as pool:
            writes = list(pool.map(lambda _: client.post(applications, json=role).status_code, range(2)))
        assert sorted(writes) == [201, 409]
        record, = client.get(applications, params={"search": "STRASSE", "status": "Applied"}).json()
        role_id = record["id"]
        assert client.put(f"{applications}/{role_id}", json=role | {"status": "Saved"}).status_code == 200
        export = client.get(f"{applications}/export").raise_for_status().content
        assert [item.company for item in parse_csv(export)] == [role["company"]]
        assert client.post("/api/v1/job-descriptions", json={"text": "Required: Python."}).status_code == 201

        scoped = {"X-API-Key": automation_key}
        assert client.get(applications, headers=scoped).status_code == 403
        intake = {
            "source": "synthetic", "event_id": "intake",
            "application": {"company": "Paper Moon", "title": "Designer", "status": "Saved",
                            "application_date": "2026-01-06", "deadline": "2026-01-08"},
        }
        run = client.post(f"{automation}/webhooks/applications", json=intake, headers=scoped).raise_for_status().json()
        replay = client.post(f"{automation}/webhooks/applications", json=intake, headers=scoped).raise_for_status().json()
        assert replay["replayed"] and replay["id"] == run["id"]
        due = client.post(f"{automation}/reminders/run", json={"as_of": "2026-01-07"}, headers=scoped).raise_for_status().json()
        assert due["outcomes"]["succeeded"] == 1
        for index, event in enumerate(("interview_invitation", "rejection"), start=8):
            result = client.post(f"{automation}/webhooks/status", json={
                "source": "synthetic", "event_id": event, "application_id": role_id,
                "event": event, "occurred_at": f"2026-01-0{index}T12:00:00Z",
            }, headers=scoped).raise_for_status().json()
            assert result["state"] == "succeeded"
        report = client.post(f"{automation}/reports/weekly", json={"week_start": "2026-01-05"}, headers=scoped).raise_for_status().json()
        notification = report["result"]["notification"]
        assert notification["channel"] == "mock"
        assert notification["message"]["submitted"] == 1
        assert notification["message"]["status_updates"] == {"interviews": 1, "rejections": 1}
        assert client.get(f"{automation}/runs/{run['id']}/attempts").raise_for_status().json()[0]["number"] == 1
        assert client.get(f"{automation}/activity").raise_for_status().json()["counts"]["succeeded"] == 5
        assert client.get("/api/v1/dashboard").status_code == 200

    with TestClient(create_app(**options), base_url=url, headers={"X-API-Key": user_key}) as reopened:
        assert len(reopened.get(applications).json()) == 2
        assert reopened.get(f"{applications}/{role_id}").json()["details"]["status"] == "Rejected"
        assert reopened.delete(f"{applications}/{role_id}").status_code == 204
    assert not options["database_path"].exists()
