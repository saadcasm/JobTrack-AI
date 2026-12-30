"""HTTP routing and serialization for JobTrack use cases."""

from typing import Annotated

from fastapi import APIRouter, Depends, File, Path, Request, Response, UploadFile

from jobtrack.api import API_PREFIX
from jobtrack.api.errors import UploadTooLarge
from jobtrack.api.schemas import (
    ApplicationInput, ApplicationResponse, CVPageInput, CVTextResponse, DashboardResponse, DescriptionInput,
    DescriptionResponse, ErrorResponse, HealthResponse, ImportResponse, MatchInput, MatchResponse,
    ProviderResponse, WeeklyCount,
)
from jobtrack.api.security import require_user_key
from jobtrack.matching.pdf import MAX_PDF_MB, CVPage
from jobtrack.matching.service import SCORING_VERSION
from jobtrack.models import Status
from jobtrack.services import TrackingService


def _service(request: Request) -> TrackingService:
    service: TrackingService = request.app.state.tracking_service
    service.initialize()
    return service


Service = Annotated[TrackingService, Depends(_service)]
RecordId = Annotated[int, Path(ge=1, le=2**63 - 1)]
UploadedFile = Annotated[UploadFile, File()]
router = APIRouter(responses={422: {"model": ErrorResponse}, 503: {"model": ErrorResponse}})
api = APIRouter(prefix=API_PREFIX, dependencies=[Depends(require_user_key)], responses={401: {"model": ErrorResponse}})


@router.get("/health", tags=["Health"])
def health(request: Request) -> HealthResponse:
    request.app.state.security.check_configuration()
    _service(request).check_health()
    return HealthResponse()


@api.get("/applications", tags=["Applications"])
def list_applications(service: Service, search: str = "", status: Status | None = None) -> list[ApplicationResponse]:
    return [ApplicationResponse.model_validate(item) for item in service.list_applications(search, status)]


@api.post("/applications", status_code=201, tags=["Applications"], responses={409: {"model": ErrorResponse}})
def create_application(payload: ApplicationInput, service: Service, response: Response) -> ApplicationResponse:
    item = service.save_application(payload.to_details())
    response.headers["Location"] = f"{API_PREFIX}/applications/{item.id}"
    return ApplicationResponse.model_validate(item)


@api.get("/applications/export", tags=["Applications"], response_class=Response,
         responses={200: {"content": {"text/csv": {"schema": {"type": "string"}}}}})
def export_applications(service: Service) -> Response:
    return Response(service.export_applications(), media_type="text/csv",
                    headers={"Content-Disposition": 'attachment; filename="jobtrack-applications.csv"'})


@api.post("/applications/import", tags=["Applications"], responses={413: {"model": ErrorResponse}})
def import_applications(file: UploadedFile, service: Service) -> ImportResponse:
    return ImportResponse.model_validate(service.import_applications(_read_upload(file, 200)))


@api.get("/applications/{application_id}", tags=["Applications"], responses={404: {"model": ErrorResponse}})
def get_application(application_id: RecordId, service: Service) -> ApplicationResponse:
    return ApplicationResponse.model_validate(service.get_application(application_id))


@api.put("/applications/{application_id}", tags=["Applications"],
         responses={404: {"model": ErrorResponse}, 409: {"model": ErrorResponse}})
def replace_application(application_id: RecordId, payload: ApplicationInput, service: Service) -> ApplicationResponse:
    return ApplicationResponse.model_validate(service.save_application(payload.to_details(), application_id))


@api.delete("/applications/{application_id}", status_code=204, tags=["Applications"],
            responses={404: {"model": ErrorResponse}})
def delete_application(application_id: RecordId, service: Service) -> Response:
    service.delete_application(application_id)
    return Response(status_code=204)


@api.get("/dashboard", tags=["Dashboard"])
def dashboard(service: Service) -> DashboardResponse:
    status, weekly = service.dashboard_statistics()
    return DashboardResponse(
        status_counts=status,
        weekly_counts=[WeeklyCount(week_start=start, count=count) for start, count in weekly.items()],
    )


@api.get("/job-descriptions", tags=["Job descriptions"])
def list_descriptions(service: Service) -> list[DescriptionResponse]:
    return [DescriptionResponse.model_validate(item) for item in service.list_descriptions()]


@api.post("/job-descriptions", status_code=201, tags=["Job descriptions"])
def create_description(payload: DescriptionInput, service: Service) -> DescriptionResponse:
    return DescriptionResponse.model_validate(service.save_description(payload.text))


@api.put("/job-descriptions/{description_id}", tags=["Job descriptions"], responses={404: {"model": ErrorResponse}})
def replace_description(description_id: RecordId, payload: DescriptionInput, service: Service) -> DescriptionResponse:
    return DescriptionResponse.model_validate(service.save_description(payload.text, description_id))


@api.get("/cv/provider", tags=["CV matching"])
def matching_provider(service: Service) -> ProviderResponse:
    provider = service.matching_provider()
    return ProviderResponse(
        label=provider.label, external_destination=provider.external_destination, scoring_version=SCORING_VERSION,
    )


@api.post("/cv/extract", tags=["CV matching"], responses={413: {"model": ErrorResponse}})
def extract_cv(file: UploadedFile, service: Service, response: Response) -> CVTextResponse:
    pages = service.extract_cv(_read_upload(file, MAX_PDF_MB))
    response.headers["Cache-Control"] = "no-store"
    return CVTextResponse(pages=[CVPageInput.model_validate(page) for page in pages])


@api.post("/cv/match", tags=["CV matching"], responses={403: {"model": ErrorResponse}, 502: {"model": ErrorResponse}})
def match_cv(payload: MatchInput, service: Service, response: Response) -> MatchResponse:
    result = service.match_cv(
        tuple(CVPage(page.number, page.text) for page in payload.pages), payload.job_description,
        external_consent=payload.external_consent, provider_destination=payload.provider_destination,
    )
    response.headers["Cache-Control"] = "no-store"
    return MatchResponse.from_result(result)


def _read_upload(upload: UploadFile, limit_mb: int) -> bytes:
    limit = limit_mb * 1024 * 1024
    if upload.size is not None and upload.size > limit:
        raise UploadTooLarge(f"Upload a file of {limit_mb} MB or less.")
    content = upload.file.read(limit + 1)
    if len(content) > limit:
        raise UploadTooLarge(f"Upload a file of {limit_mb} MB or less.")
    return content


router.include_router(api)
