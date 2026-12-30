"""Database workflow ledger and automation queries."""

import json
from collections.abc import Callable
from dataclasses import replace
from datetime import date, datetime, timezone
from hashlib import sha256

from pydantic import JsonValue

from jobtrack.automation.models import Attempt, EventConflict, Execution, Outcome, RetryableFailure, RunNotFound, RunState, Workflow
from jobtrack.database import Connection, Row
from jobtrack.models import Status
from jobtrack.repository import ApplicationRepository


MAX_ATTEMPTS = 3


class AutomationRepository:
    def __init__(self, applications: ApplicationRepository) -> None:
        self._applications = applications

    def execute(
        self, workflow: Workflow, key: str, payload: dict[str, object], action: Callable[[Connection], Outcome],
    ) -> Execution:
        canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
        request_hash = sha256(canonical.encode()).hexdigest()
        with self._applications.database.connection(write=True) as connection:
            now = datetime.now(timezone.utc).isoformat(timespec="microseconds")
            previous = connection.execute(
                "SELECT * FROM automation_runs WHERE workflow = ? AND event_key = ?", (workflow, key),
            ).fetchone()
            if previous is None:
                row = connection.execute(
                    """INSERT INTO automation_runs (workflow, event_key, request_hash, state, created_at, updated_at)
                       VALUES (?, ?, ?, 'pending', ?, ?) RETURNING id""", (workflow, key, request_hash, now, now),
                ).fetchone()
                assert row is not None
                run_id, attempt = row["id"], 1
            else:
                run_id, attempt = previous["id"], previous["attempts"] + 1
                if previous["request_hash"] != request_hash:
                    raise EventConflict("This source and event ID already identify a different payload.")
                if previous["state"] != RunState.RETRYABLE:
                    connection.execute("UPDATE automation_runs SET replays = replays + 1 WHERE id = ?", (run_id,))
                    return replace(_execution(previous), replays=previous["replays"] + 1, replayed=True)

            connection.execute("SAVEPOINT workflow_action")
            error = None
            try:
                outcome = action(connection)
            except RetryableFailure as exc:
                connection.execute("ROLLBACK TO workflow_action")
                error = str(exc) or "The workflow action was temporarily unavailable."
                state = RunState.RETRYABLE if attempt < MAX_ATTEMPTS else RunState.FAILED
                outcome = Outcome(state, {})
            connection.execute("RELEASE workflow_action")
            connection.execute(
                """UPDATE automation_runs
                   SET state = ?, application_id = ?, event_at = ?, attempts = ?, result = ?, last_error = ?, updated_at = ?
                   WHERE id = ?""",
                (outcome.state, outcome.application_id, _event_time(outcome.event_at), attempt,
                 json.dumps(outcome.result), error, now, run_id),
            )
            connection.execute(
                "INSERT INTO automation_attempts (run_id, number, state, error, occurred_at) VALUES (?, ?, ?, ?, ?)",
                (run_id, attempt, outcome.state, error, now),
            )
            return _execution(connection.execute("SELECT * FROM automation_runs WHERE id = ?", (run_id,)).fetchone())

    def activity(self, limit: int) -> tuple[dict[RunState, int], list[Execution]]:
        with self._applications.database.connection(snapshot=True) as connection:
            counts = dict.fromkeys(RunState, 0)
            for row in connection.execute("SELECT state, COUNT(*) AS count FROM automation_runs GROUP BY state"):
                counts[RunState(row["state"])] = row["count"]
            rows = connection.execute("SELECT * FROM automation_runs ORDER BY updated_at DESC, id DESC LIMIT ?", (limit,))
            return counts, [_execution(row) for row in rows]

    def attempts(self, run_id: int) -> list[Attempt]:
        with self._applications.database.connection() as connection:
            rows = connection.execute("SELECT * FROM automation_attempts WHERE run_id = ? ORDER BY number", (run_id,))
            result = [Attempt(row["number"], RunState(row["state"]), row["error"], datetime.fromisoformat(row["occurred_at"]))
                      for row in rows]
            if not result:
                raise RunNotFound(run_id)
            return result

    def due_dates(self, cutoff: date) -> list[tuple[int, str, date]]:
        candidates = []
        with self._applications.database.connection() as connection:
            rows = connection.execute(
                """SELECT id, deadline, follow_up_date FROM applications
                   WHERE status NOT IN (?, ?) AND (deadline <= ? OR follow_up_date <= ?) ORDER BY id""",
                (Status.REJECTED, Status.WITHDRAWN, cutoff.isoformat(), cutoff.isoformat()),
            )
            for row in rows:
                for kind in ("deadline", "follow_up_date"):
                    if row[kind] and (due := date.fromisoformat(row[kind])) <= cutoff:
                        candidates.append((row["id"], kind, due))
        return candidates


def latest_status_event(connection: Connection, application_id: int) -> datetime | None:
    row = connection.execute(
        """SELECT MAX(event_at) AS latest FROM automation_runs
           WHERE workflow = ? AND application_id = ? AND state = ?""",
        (Workflow.STATUS, application_id, RunState.SUCCEEDED),
    ).fetchone()
    return datetime.fromisoformat(row["latest"]) if row["latest"] else None


def update_application_status(connection: Connection, application_id: int, status: Status) -> None:
    connection.execute(
        "UPDATE applications SET status = ?, has_been_submitted = CASE WHEN ? = 1 THEN 1 ELSE has_been_submitted END WHERE id = ?",
        (status, int(status != Status.SAVED), application_id),
    )


def weekly_performance(connection: Connection, start: date, end: date) -> dict[str, JsonValue]:
    statuses = dict.fromkeys(Status, 0)
    for row in connection.execute(
        """
        SELECT status, COUNT(*) AS count FROM applications
        WHERE has_been_submitted = 1 AND application_date >= ? AND application_date < ?
        GROUP BY status
        """,
        (start.isoformat(), end.isoformat()),
    ):
        statuses[row["status"]] = row["count"]
    changes = {"interviews": 0, "rejections": 0}
    rows = connection.execute(
        """SELECT result FROM automation_runs WHERE workflow = ? AND state = ? AND event_at >= ? AND event_at < ?""",
        (Workflow.STATUS, RunState.SUCCEEDED, start.isoformat(), end.isoformat()),
    )
    for row in rows:
        result = json.loads(row["result"])
        if result.get("action") == "status_changed":
            name = "interviews" if result["status"] == Status.INTERVIEWING else "rejections"
            changes[name] += 1
    return {"submitted": sum(statuses.values()), "current_status_counts": statuses, "status_updates": changes}


def _event_time(value: datetime | None) -> str | None:
    return value.astimezone(timezone.utc).isoformat(timespec="microseconds") if value else None


def _execution(row: Row) -> Execution:
    return Execution(
        id=row["id"], workflow=Workflow(row["workflow"]), event_key=row["event_key"], state=RunState(row["state"]),
        application_id=row["application_id"], attempts=row["attempts"], replays=row["replays"], result=json.loads(row["result"]),
        last_error=row["last_error"], created_at=datetime.fromisoformat(row["created_at"]),
        updated_at=datetime.fromisoformat(row["updated_at"]),
    )
