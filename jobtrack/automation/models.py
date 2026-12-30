"""Automation records shared by the service and API."""

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Protocol

from pydantic import JsonValue


class Workflow(StrEnum):
    INGESTION = "application_ingestion"
    STATUS = "status_update"
    REMINDER = "reminder"
    REPORT = "weekly_report"


class RunState(StrEnum):
    SUCCEEDED = "succeeded"
    DUPLICATE = "duplicate"
    SKIPPED = "skipped"
    RETRYABLE = "retryable"
    FAILED = "failed"


class StatusEvent(StrEnum):
    INTERVIEW = "interview_invitation"
    REJECTION = "rejection"


class EventConflict(ValueError):
    """An event key was already used with a different payload."""


class RetryableFailure(RuntimeError):
    """An accepted action can be retried with the same event key."""


class RetriesExhausted(RuntimeError):
    """An accepted action reached its attempt limit."""


class RunNotFound(LookupError):
    """An execution does not exist."""


@dataclass(frozen=True)
class Outcome:
    state: RunState
    result: dict[str, JsonValue]
    application_id: int | None = None
    event_at: datetime | None = None


@dataclass(frozen=True)
class Execution:
    id: int
    workflow: Workflow
    event_key: str
    state: RunState
    application_id: int | None
    attempts: int
    replays: int
    result: dict[str, JsonValue]
    last_error: str | None
    created_at: datetime
    updated_at: datetime
    replayed: bool = False


@dataclass(frozen=True)
class Attempt:
    number: int
    state: RunState
    error: str | None
    occurred_at: datetime


class NotificationSink(Protocol):
    def record(self, message: dict[str, JsonValue]) -> dict[str, JsonValue]: ...


class MockNotifications:
    """Return a delivery receipt for the ledger, with no network or email output."""

    def record(self, message: dict[str, JsonValue]) -> dict[str, JsonValue]:
        return {"channel": "mock", "message": message}
