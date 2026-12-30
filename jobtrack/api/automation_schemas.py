"""Pydantic contracts for n8n events, scheduled actions and execution logs."""

from datetime import date, datetime
from typing import Annotated

from pydantic import AwareDatetime, BaseModel, Field, JsonValue, StringConstraints

from jobtrack.api.schemas import ApplicationInput, InputModel, ResponseModel
from jobtrack.automation.models import RunState, StatusEvent, Workflow


EventToken = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]{0,95}$")]


class WebhookEvent(InputModel):
    source: EventToken
    event_id: EventToken


class IngestionEvent(WebhookEvent):
    application: ApplicationInput


class StatusUpdateEvent(WebhookEvent):
    application_id: Annotated[int, Field(strict=True, ge=1, le=2**63 - 1)]
    event: StatusEvent
    occurred_at: AwareDatetime


class ReminderRequest(InputModel):
    as_of: date | None = None


class ReportRequest(InputModel):
    week_start: date | None = None


class ExecutionResponse(ResponseModel):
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
    replayed: bool


class AttemptResponse(ResponseModel):
    number: int
    state: RunState
    error: str | None
    occurred_at: datetime


class ReminderResponse(BaseModel):
    due_through: date
    outcomes: dict[RunState, int]
    replayed: int


class ActivityResponse(BaseModel):
    counts: dict[RunState, int]
    recent: list[ExecutionResponse]
