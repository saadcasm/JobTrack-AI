import json
import sqlite3
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import JsonValue

from jobtrack.api.security import API_KEY_HEADER, APISecurity
from jobtrack.automation.models import MockNotifications, Outcome, RetryableFailure, RunState, Workflow
from jobtrack.automation.repository import AutomationRepository
from jobtrack.models import ApplicationDetails, Status
from jobtrack.repository import ApplicationRepository, insert_application


BASE = "/api/v1/automation"
EXAMPLES = Path(__file__).resolve().parents[1] / "n8n" / "examples"


def example(name: str) -> dict[str, JsonValue]:
    return json.loads((EXAMPLES / f"{name}.json").read_text())


@pytest.fixture
def api(tmp_path: Path, api_client: Callable[..., TestClient]) -> TestClient:
    return api_client(tmp_path / "automation.sqlite3")


def test_ingestion_is_authenticated_idempotent_and_uses_tracker_duplicate_rules(api: TestClient, api_security: APISecurity) -> None:
    path = f"{BASE}/webhooks/applications"
    payload = example("application")
    assert api.post(path, headers={API_KEY_HEADER: "invalid"}, json=payload).status_code == 401
    assert api.get("/api/v1/applications").json() == []
    scoped = {API_KEY_HEADER: api_security.automation_key}
    assert api.get(f"{BASE}/activity", headers=scoped).status_code == 403
    accepted = api.post(path, headers=scoped, json=payload).json()
    assert accepted["state"] == "succeeded" and accepted["application_id"] == 1
    assert accepted["attempts"] == 1 and not accepted["replayed"]

    replayed = api.post(path, headers=scoped, json=payload).json()
    assert replayed["id"] == accepted["id"] and replayed["replayed"] and replayed["replays"] == 1
    modified = {**payload, "application": {**payload["application"], "title": "Changed role"}}
    conflict = api.post(path, headers=scoped, json=modified)
    assert conflict.status_code == 409 and conflict.json()["error"]["code"] == "event_conflict"
    duplicate = api.post(path, headers=scoped, json={
        **payload, "event_id": "different-event", "application": {
            **payload["application"], "url": "https://example.test/jobs?jobId=42&gclid=other",
        },
    }).json()
    assert duplicate["state"] == "duplicate"
    assert len(api.get("/api/v1/applications").json()) == 1
    assert api.get(f"{BASE}/activity").json()["counts"]["duplicate"] == 1
    assert len(api.get(f"{BASE}/runs/{accepted['id']}/attempts").json()) == 1
    assert api.get(f"{BASE}/runs/999/attempts").status_code == 404


def test_concurrent_replays_create_one_application_and_one_effective_run(api: TestClient) -> None:
    payload = example("application")
    with ThreadPoolExecutor(max_workers=2) as executor:
        pending = [executor.submit(api.post, f"{BASE}/webhooks/applications", json=payload) for _ in range(2)]
        responses = [future.result().json() for future in pending]
    assert {output["id"] for output in responses} == {1}
    assert sorted(output["replayed"] for output in responses) == [False, True]
    assert len(api.get("/api/v1/applications").json()) == 1


def test_status_updates_protect_manual_status_and_skip_stale_events(api: TestClient) -> None:
    first = api.post(f"{BASE}/webhooks/applications", json=example("application")).json()
    assert first["application_id"] == 1
    path = f"{BASE}/webhooks/status"
    invitation = api.post(path, json=example("interview")).json()
    assert invitation["result"] == {"action": "status_changed", "from_status": "Applied", "status": "Interviewing"}
    assert api.post(path, json=example("interview")).json()["replayed"]
    stale = {**example("rejection"), "event_id": "stale", "occurred_at": "2026-01-07T18:00:00Z"}
    assert api.post(path, json=stale).json()["result"]["action"] == "stale_status_event"
    assert api.post(path, json=example("rejection")).json()["result"]["status"] == "Rejected"
    late = {**example("interview"), "event_id": "late", "occurred_at": "2026-01-10T18:00:00Z"}
    assert api.post(path, json=late).json()["result"]["action"] == "protected_status"
    assert api.get("/api/v1/applications/1").json()["details"]["status"] == "Rejected"
    no_timezone = {**late, "event_id": "invalid-date", "occurred_at": "2026-01-10T18:00:00"}
    assert api.post(path, json=no_timezone).status_code == 422


def test_status_event_retry_recovers_after_ingestion_and_keeps_attempt_history(
    tmp_path: Path, api_client: Callable[..., TestClient],
) -> None:
    database = tmp_path / "persist.sqlite3"
    first_api = api_client(database)
    status_path = f"{BASE}/webhooks/status"
    first = first_api.post(status_path, json=example("interview"))
    assert first.status_code == 503 and first.json()["error"]["code"] == "workflow_retryable"
    assert first.headers["retry-after"] == "2"
    activity = first_api.get(f"{BASE}/activity").json()
    record = activity["recent"][0]
    assert record["state"] == "retryable" and record["attempts"] == 1

    reopened = api_client(database)
    reopened.post(f"{BASE}/webhooks/applications", json=example("application")).raise_for_status()
    resumed = reopened.post(status_path, json=example("interview")).json()
    assert resumed["id"] == record["id"] and resumed["attempts"] == 2
    history = reopened.get(f"{BASE}/runs/{record['id']}/attempts").json()
    assert [(attempt["number"], attempt["state"]) for attempt in history] == [(1, "retryable"), (2, "succeeded")]
    assert history[0]["error"] == "The application is not available yet."


def test_retry_limit_is_terminal_and_does_not_create_new_attempts(api: TestClient) -> None:
    path = f"{BASE}/webhooks/status"
    missing = {**example("interview"), "application_id": 42}
    assert [api.post(path, json=missing).status_code for _ in range(4)] == [503, 503, 409, 409]
    failed = api.get(f"{BASE}/activity").json()["recent"][0]
    assert failed["state"] == "failed" and failed["attempts"] == 3 and failed["replays"] == 1


def test_reminders_are_mocked_and_deduplicated_per_kind_and_date(api: TestClient) -> None:
    endpoint = f"{BASE}/reminders/run"
    api.post(f"{BASE}/webhooks/applications", json=example("application")).raise_for_status()
    api.post("/api/v1/applications", json={"company": "Closed Co", "title": "Engineer", "status": "Withdrawn",
                                         "deadline": "2026-01-07"}).raise_for_status()
    first = api.post(endpoint, json=example("reminders")).json()
    assert first["due_through"] == "2026-01-08" and first["outcomes"]["succeeded"] == 2
    repeated = api.post(endpoint, json={"as_of": "2026-01-08"}).json()
    assert repeated["replayed"] == 2
    activity = api.get(f"{BASE}/activity").json()
    messages = [run["result"]["notification"] for run in activity["recent"] if run["workflow"] == "reminder"]
    assert len(messages) == 2 and {message["channel"] for message in messages} == {"mock"}
    assert {message["message"]["kind"] for message in messages} == {"deadline", "follow_up_date"}

    updated = api.get("/api/v1/applications/1").json()["details"]
    api.put("/api/v1/applications/1", json={**updated, "deadline": "2026-01-09"}).raise_for_status()
    new = api.post(endpoint, json={"as_of": "2026-01-08"}).json()
    assert new["outcomes"]["succeeded"] == 2 and new["replayed"] == 1


def test_weekly_report_has_utc_cohort_counts_and_one_mock_delivery(api: TestClient) -> None:
    api.post(f"{BASE}/webhooks/applications", json=example("application")).raise_for_status()
    api.post(f"{BASE}/webhooks/status", json=example("interview")).raise_for_status()
    api.post(f"{BASE}/webhooks/status", json=example("rejection")).raise_for_status()
    api.post("/api/v1/applications", json={"company": "Later", "title": "Engineer", "application_date": "2026-01-12"}).raise_for_status()
    path = f"{BASE}/reports/weekly"
    report = api.post(path, json=example("weekly-report")).json()
    notification = report["result"]["notification"]
    assert notification["channel"] == "mock"
    message = notification["message"]
    assert (message["week_start"], message["week_end"]) == ("2026-01-05", "2026-01-11")
    assert message["submitted"] == 1 and message["current_status_counts"]["Rejected"] == 1
    assert message["status_updates"] == {"interviews": 1, "rejections": 1}
    again = api.post(path, json=example("weekly-report")).json()
    assert again["replayed"] and again["result"] == report["result"]
    assert api.post(path, json={"week_start": "2026-01-06"}).status_code == 422


def test_weekly_report_distinguishes_saved_roles_from_submission_history(api: TestClient) -> None:
    endpoint = "/api/v1/applications"

    def create(company: str, status: str, submitted_on: str | None = "2026-01-05") -> int:
        response = api.post(endpoint, json={
            "company": company, "title": "Engineer", "status": status, "application_date": submitted_on,
        })
        response.raise_for_status()
        return response.json()["id"]

    create("Saved only", "Saved")
    manual = create("Manually submitted", "Saved")
    automatic = create("Confirmed by interview", "Saved")
    create("Later withdrawn", "Withdrawn")
    create("Undated submission", "Applied", None)
    corrected = create("Corrected submission date", "Applied")

    for application_id, changes in (
        (manual, {"status": "Applied"}),
        (manual, {"status": "Saved"}),
        (corrected, {"application_date": "2026-01-12"}),
    ):
        url = f"{endpoint}/{application_id}"
        details = api.get(url).json()["details"]
        api.put(url, json={**details, **changes}).raise_for_status()
    api.post(f"{BASE}/webhooks/status", json={**example("interview"), "application_id": automatic}).raise_for_status()

    report = api.post(f"{BASE}/reports/weekly", json=example("weekly-report")).json()
    message = report["result"]["notification"]["message"]
    assert message["submitted"] == 3
    assert {status: count for status, count in message["current_status_counts"].items() if count} == {
        "Saved": 1, "Interviewing": 1, "Withdrawn": 1,
    }
    update = {**example("rejection"), "application_id": automatic}
    api.post(f"{BASE}/webhooks/status", json=update).raise_for_status()
    replay = api.post(f"{BASE}/reports/weekly", json=example("weekly-report")).json()
    assert replay["replayed"] and replay["result"] == report["result"]
    next_report = api.post(f"{BASE}/reports/weekly", json={"week_start": "2026-01-12"}).json()
    assert next_report["result"]["notification"]["message"]["submitted"] == 1


def test_temporary_mock_delivery_error_is_sanitized_and_retried(tmp_path: Path, api_client: Callable[..., TestClient]) -> None:
    class Flaky:
        calls = 0

        def record(self, message: dict[str, JsonValue]) -> dict[str, JsonValue]:
            self.calls += 1
            if self.calls == 1:
                raise RetryableFailure("private connector debug detail")
            return MockNotifications().record(message)

    sink = Flaky()
    client = api_client(tmp_path / "retry.sqlite3", notifications=sink)
    path = f"{BASE}/reports/weekly"
    assert client.post(path, json=example("weekly-report")).status_code == 503
    pending = client.get(f"{BASE}/activity").json()["recent"][0]
    assert pending["state"] == "retryable" and "private" not in pending["last_error"]
    assert client.post(path, json=example("weekly-report")).json()["attempts"] == 2
    assert client.post(path, json=example("weekly-report")).json()["replayed"]
    assert sink.calls == 2


def test_transient_failure_rolls_back_the_business_write(tmp_path: Path) -> None:
    apps = ApplicationRepository(tmp_path / "rollback.sqlite3")
    apps.initialize()
    repository = AutomationRepository(apps)
    details = ApplicationDetails("Example", "Engineer", "", "", "", None, Status.APPLIED)

    def action(connection: sqlite3.Connection) -> Outcome:
        insert_application(connection, details)
        raise RetryableFailure("simulated failure after write")

    run = repository.execute(Workflow.INGESTION, "test:event", {"company": "Example"}, action)
    assert run.state == RunState.RETRYABLE and apps.list() == []
    retried = repository.execute(Workflow.INGESTION, "test:event", {"company": "Example"}, lambda connection: Outcome(
        RunState.SUCCEEDED, {}, insert_application(connection, details),
    ))
    assert retried.attempts == 2 and len(apps.list()) == 1
