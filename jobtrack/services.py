"""Application use cases shared by API routes."""

from collections.abc import Callable
from datetime import date

from jobtrack.csv_io import export_csv, parse_csv
from jobtrack.matching.pdf import CVPage, extract_cv
from jobtrack.matching.providers import MatchProvider, ProviderError
from jobtrack.matching.schemas import MatchResult
from jobtrack.matching.service import ConsentRequired, match_cv
from jobtrack.models import Application, ApplicationDetails, JobDescription, Status
from jobtrack.repository import ApplicationRepository, ImportResult


class ProviderUnavailable(RuntimeError):
    """The server's configured matching provider could not be initialized."""


class DatabaseUnavailable(RuntimeError):
    """The database directory could not be accessed."""


class TrackingService:
    def __init__(self, repository: ApplicationRepository, provider_factory: Callable[[], MatchProvider]) -> None:
        self._repository = repository
        self._provider_factory = provider_factory

    def initialize(self) -> None:
        try:
            self._repository.initialize()
        except OSError:
            raise DatabaseUnavailable from None

    def check_health(self) -> None:
        self._repository.check_database()

    def list_applications(self, search: str, status: Status | None) -> list[Application]:
        return self._repository.list(search, status)

    def get_application(self, application_id: int) -> Application:
        return self._repository.get(application_id)

    def save_application(self, details: ApplicationDetails, application_id: int | None = None) -> Application:
        details = details.validated()
        if application_id is None:
            application_id = self._repository.add(details)
        else:
            self._repository.update(application_id, details)
        return Application(application_id, details)

    def delete_application(self, application_id: int) -> None:
        self._repository.delete(application_id)

    def dashboard_statistics(self) -> tuple[dict[Status, int], dict[date, int]]:
        return self._repository.dashboard_counts(date.today())

    def export_applications(self) -> bytes:
        return export_csv(item.details for item in self._repository.list())

    def import_applications(self, content: bytes) -> ImportResult:
        return self._repository.import_applications(parse_csv(content))

    def list_descriptions(self) -> list[JobDescription]:
        return self._repository.list_job_descriptions()

    def save_description(self, text: str, description_id: int | None = None) -> JobDescription:
        saved_id = self._repository.save_job_description(text, description_id)
        return JobDescription(saved_id, text.strip())

    def extract_cv(self, content: bytes) -> tuple[CVPage, ...]:
        return extract_cv(content)

    def matching_provider(self) -> MatchProvider:
        try:
            return self._provider_factory()
        except ProviderError as exc:
            raise ProviderUnavailable(str(exc)) from None

    def match_cv(
        self, pages: tuple[CVPage, ...], job_description: str, *, external_consent: bool, provider_destination: str | None,
    ) -> MatchResult:
        provider = self.matching_provider()
        if provider.external_destination and provider_destination != provider.external_destination:
            raise ConsentRequired("Confirm consent for the current AI provider before sending CV text.")
        return match_cv(provider, pages, job_description, external_consent=external_consent)
