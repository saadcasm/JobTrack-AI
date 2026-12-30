"""Authenticated workflow triggers and the private activity feed."""

from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request

from jobtrack.api import API_PREFIX
from jobtrack.api.automation_schemas import (
    ActivityResponse, AttemptResponse, ExecutionResponse, IngestionEvent, ReminderRequest, ReminderResponse,
    ReportRequest, StatusUpdateEvent,
)
from jobtrack.api.routes import RecordId, Service
from jobtrack.api.schemas import ErrorResponse
from jobtrack.api.security import require_automation_key, require_user_key
from jobtrack.automation.models import RunState
from jobtrack.automation.service import AutomationService


def _service(request: Request, _: Service) -> AutomationService:
    return request.app.state.automation_service


Automation = Annotated[AutomationService, Depends(_service)]
router = APIRouter(
    prefix=f"{API_PREFIX}/automation", tags=["Automation"],
    responses={401: {"model": ErrorResponse}, 403: {"model": ErrorResponse}, 422: {"model": ErrorResponse},
               503: {"model": ErrorResponse}},
)
triggers = APIRouter(dependencies=[Depends(require_automation_key)], responses={409: {"model": ErrorResponse}})
activity_routes = APIRouter(dependencies=[Depends(require_user_key)])


@triggers.post("/webhooks/applications")
def ingest(payload: IngestionEvent, service: Automation) -> ExecutionResponse:
    return ExecutionResponse.model_validate(service.ingest(payload.source.casefold(), payload.event_id, payload.application.to_details()))


@triggers.post("/webhooks/status")
def update_status(payload: StatusUpdateEvent, service: Automation) -> ExecutionResponse:
    return ExecutionResponse.model_validate(service.update_status(
        payload.source.casefold(), payload.event_id, payload.application_id, payload.event, payload.occurred_at,
    ))


@triggers.post("/reminders/run")
def reminders(payload: ReminderRequest, service: Automation) -> ReminderResponse:
    cutoff, runs = service.reminders(payload.as_of)
    outcomes = dict.fromkeys(RunState, 0)
    for run in runs:
        outcomes[run.state] += 1
    return ReminderResponse(due_through=cutoff, outcomes=outcomes, replayed=sum(run.replayed for run in runs))


@triggers.post("/reports/weekly")
def weekly_report(payload: ReportRequest, service: Automation) -> ExecutionResponse:
    return ExecutionResponse.model_validate(service.weekly_report(payload.week_start))


@activity_routes.get("/activity")
def activity(service: Automation, limit: Annotated[int, Query(ge=1, le=100)] = 20) -> ActivityResponse:
    counts, records = service.activity(limit)
    return ActivityResponse(counts=counts, recent=[ExecutionResponse.model_validate(record) for record in records])


@activity_routes.get("/runs/{run_id}/attempts", responses={404: {"model": ErrorResponse}})
def attempts(run_id: RecordId, service: Automation) -> list[AttemptResponse]:
    return [AttemptResponse.model_validate(item) for item in service.attempts(run_id)]


router.include_router(triggers)
router.include_router(activity_routes)
