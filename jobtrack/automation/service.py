"""Workflow entry points for authenticated intake, reminders and reporting."""

import sqlite3
from dataclasses import asdict
from datetime import date, datetime, timedelta, timezone

from pydantic import JsonValue

from jobtrack.automation.models import (
    Attempt, Execution, NotificationSink, Outcome, RetriesExhausted, RetryableFailure, RunState, StatusEvent, Workflow,
)
from jobtrack.automation.repository import AutomationRepository, latest_status_event, update_application_status, weekly_performance
from jobtrack.models import ApplicationDetails, Status, ValidationError
from jobtrack.repository import ApplicationNotFound, DuplicateApplication, insert_application, read_application


CLOSED = {Status.REJECTED, Status.WITHDRAWN}
PROTECTED = CLOSED | {Status.OFFER}
STATUS_TARGETS = {StatusEvent.INTERVIEW: Status.INTERVIEWING, StatusEvent.REJECTION: Status.REJECTED}


class AutomationService:
    def __init__(self, repository: AutomationRepository, notifications: NotificationSink) -> None:
        self._repository = repository
        self._notifications = notifications

    def ingest(self, source: str, event_id: str, details: ApplicationDetails) -> Execution:
        details = details.validated()

        def action(connection: sqlite3.Connection) -> Outcome:
            try:
                application_id = insert_application(connection, details)
            except DuplicateApplication:
                return Outcome(RunState.DUPLICATE, {"action": "existing_application"})
            return Outcome(RunState.SUCCEEDED, {"action": "application_created"}, application_id)

        return self._repository.execute(Workflow.INGESTION, f"{source}:{event_id}", asdict(details), action)

    def update_status(
        self, source: str, event_id: str, application_id: int, event: StatusEvent, occurred_at: datetime,
    ) -> Execution:
        if occurred_at.utcoffset() is None:
            raise ValidationError("Supply an event timestamp that includes a timezone.")
        try:
            occurred_at = occurred_at.astimezone(timezone.utc)
        except OverflowError:
            raise ValidationError("Supply an event timestamp within the supported date range.") from None
        if occurred_at > datetime.now(timezone.utc) + timedelta(minutes=5):
            raise ValidationError("Supply a status event timestamp that is not in the future.")
        target = STATUS_TARGETS[event]

        def action(connection: sqlite3.Connection) -> Outcome:
            try:
                item = read_application(connection, application_id)
            except ApplicationNotFound:
                raise RetryableFailure("The application is not available yet.") from None
            previous = latest_status_event(connection, application_id)
            if previous is not None and occurred_at <= previous:
                return Outcome(RunState.SKIPPED, {"action": "stale_status_event"}, application_id)
            current = item.details.status
            if current == target:
                return Outcome(RunState.SUCCEEDED, {"action": "status_unchanged", "status": current}, application_id, occurred_at)
            if current in PROTECTED:
                return Outcome(RunState.SKIPPED, {"action": "protected_status", "status": current}, application_id)
            update_application_status(connection, application_id, target)
            return Outcome(RunState.SUCCEEDED, {
                "action": "status_changed", "from_status": current, "status": target,
            }, application_id, occurred_at)

        payload = {"application_id": application_id, "event": event, "occurred_at": occurred_at.isoformat()}
        output = self._repository.execute(Workflow.STATUS, f"{source}:{event_id}", payload, action)
        self._check_run_state(output)
        return output

    def reminders(self, as_of: date | None = None) -> tuple[date, list[Execution]]:
        today = as_of or datetime.now(timezone.utc).date()
        cutoff = today if today == date.max else today + timedelta(days=1)
        runs = [self._reminder(application_id, kind, due) for application_id, kind, due in self._repository.due_dates(cutoff)]
        if any(run.state == RunState.RETRYABLE for run in runs):
            raise RetryableFailure("Retry the reminder scan to resume unfinished reminders. Check automation activity for details.")
        return cutoff, runs

    def _reminder(self, application_id: int, kind: str, due: date) -> Execution:
        payload = {"application_id": application_id, "kind": kind, "due_on": due.isoformat()}

        def action(connection: sqlite3.Connection) -> Outcome:
            try:
                item = read_application(connection, application_id)
            except ApplicationNotFound:
                return Outcome(RunState.SKIPPED, {"action": "application_removed"}, application_id)
            current_date = item.details.deadline if kind == "deadline" else item.details.follow_up_date
            if item.details.status in CLOSED or current_date != due:
                return Outcome(RunState.SKIPPED, {"action": "reminder_no_longer_due"}, application_id)
            receipt = self._record_notification({**payload, "company": item.details.company, "title": item.details.title})
            return Outcome(RunState.SUCCEEDED, {"action": "reminder_recorded", "notification": receipt}, application_id)

        return self._repository.execute(Workflow.REMINDER, f"{application_id}:{kind}:{due.isoformat()}", payload, action)

    def weekly_report(self, week_start: date | None = None) -> Execution:
        today = datetime.now(timezone.utc).date()
        current_week = today - timedelta(days=today.weekday())
        start = week_start or current_week - timedelta(weeks=1)
        if start.weekday() != 0 or start >= current_week:
            raise ValidationError("Choose a Monday in a completed reporting week.")
        end = start + timedelta(weeks=1)
        payload = {"week_start": start.isoformat()}

        def action(connection: sqlite3.Connection) -> Outcome:
            report = {
                **payload, "week_end": (end - timedelta(days=1)).isoformat(),
                **weekly_performance(connection, start, end),
            }
            receipt = self._record_notification(report)
            return Outcome(RunState.SUCCEEDED, {"action": "weekly_report_recorded", "notification": receipt})

        # Older receipts keep their original result. A rerun can record one corrected report per week.
        output = self._repository.execute(Workflow.REPORT, f"{start.isoformat()}:v2", payload, action)
        self._check_run_state(output)
        return output

    def activity(self, limit: int) -> tuple[dict[RunState, int], list[Execution]]:
        return self._repository.activity(limit)

    def attempts(self, run_id: int) -> list[Attempt]:
        return self._repository.attempts(run_id)

    def _record_notification(self, message: dict[str, JsonValue]) -> dict[str, JsonValue]:
        try:
            return self._notifications.record(message)
        except RetryableFailure:
            raise RetryableFailure("The mock notification is temporarily unavailable.") from None

    @staticmethod
    def _check_run_state(run: Execution) -> None:
        if run.state == RunState.RETRYABLE:
            raise RetryableFailure("Retry the same request to resume the unfinished workflow. Check automation activity for details.")
        if run.state == RunState.FAILED:
            raise RetriesExhausted("This workflow reached its attempt limit. Check automation activity for details.")
