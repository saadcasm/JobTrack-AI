"""Local HTTP client for the Streamlit frontend."""

import os
import re
from typing import TypeVar
from urllib.parse import urlsplit

import httpx
from pydantic import TypeAdapter, ValidationError

from jobtrack.api import API_PREFIX
from jobtrack.api.automation_schemas import ActivityResponse
from jobtrack.api.schemas import (
    ApplicationInput, ApplicationResponse, CVTextResponse, DashboardResponse, DescriptionResponse,
    ErrorResponse, ImportResponse, MatchInput, MatchResponse, ProviderResponse,
)
from jobtrack.api.security import API_KEY_HEADER, KEY_PATTERN, LOCAL_HOSTS
from jobtrack.models import Application, ApplicationDetails, Status
from jobtrack.secrets import SecretFileError, read_secret


T = TypeVar("T")


class BackendError(RuntimeError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


class BackendClient:
    def __init__(
        self, base_url: str, api_key: str, http_client: httpx.Client | None = None, *, internal_host: str | None = None,
    ) -> None:
        try:
            parsed = urlsplit(base_url)
            port = parsed.port
        except ValueError:
            raise BackendError("invalid_backend_url", "Set JOBTRACK_API_URL to a valid local API address.") from None
        allowed_hosts = LOCAL_HOSTS
        if internal_host:
            if not re.fullmatch(r"[a-z][a-z0-9-]{0,62}", internal_host):
                raise BackendError("invalid_backend_url", "Set JOBTRACK_API_INTERNAL_HOST to an internal service name.")
            allowed_hosts = LOCAL_HOSTS | {internal_host}
        if (
            parsed.scheme not in {"http", "https"} or parsed.hostname not in allowed_hosts
            or parsed.username is not None or port == 0 or parsed.path not in {"", "/"}
            or any(char.isspace() or char in "\\?#" or ord(char) < 32 or ord(char) == 127 for char in base_url)
        ):
            raise BackendError("invalid_backend_url", "Set JOBTRACK_API_URL to a local API address such as http://127.0.0.1:8000.")
        self.base_url = base_url.rstrip("/")
        if not KEY_PATTERN.fullmatch(api_key):
            raise BackendError("missing_api_key", "Set JOBTRACK_API_KEY in the Streamlit terminal to the backend API key.")
        self._api_key = api_key
        self._http_client = http_client

    def _request(
        self, method: str, path: str, *, params: dict[str, str] | None = None,
        body: dict[str, object] | None = None, file: tuple[str, bytes, str] | None = None,
    ) -> httpx.Response:
        files = {"file": file} if file is not None else None
        url = f"{self.base_url}{API_PREFIX}{path}"
        headers = {API_KEY_HEADER: self._api_key}
        try:
            if self._http_client is not None:
                response = self._http_client.request(method, url, params=params, json=body, files=files, headers=headers,
                                                     follow_redirects=False)
            else:
                with httpx.Client(timeout=httpx.Timeout(65, connect=3), trust_env=False) as client:
                    response = client.request(method, url, params=params, json=body, files=files, headers=headers)
        except (httpx.RequestError, httpx.InvalidURL):
            raise BackendError("backend_unreachable", "Could not reach the JobTrack API. Check that the local backend is running.") from None
        if not response.is_success:
            try:
                error = ErrorResponse.model_validate_json(response.content).error
            except ValidationError:
                raise BackendError("backend_error", f"The JobTrack API returned HTTP {response.status_code}.") from None
            message = error.message
            if error.fields:
                message = f"{message} {error.fields[0].message}"
            raise BackendError(error.code, message)
        return response

    def _validated(self, model: type[T], response: httpx.Response) -> T:
        try:
            return TypeAdapter(model).validate_json(response.content)
        except ValidationError:
            raise BackendError("invalid_response", "The JobTrack API returned an incompatible response.") from None

    def list_applications(self, search: str, status: Status | None) -> list[Application]:
        params = {"search": search}
        if status:
            params["status"] = status.value
        response = self._request("GET", "/applications", params=params)
        return [Application(item.id, item.details.to_details())
                for item in self._validated(list[ApplicationResponse], response)]

    def save_application(self, details: ApplicationDetails, application_id: int | None = None) -> None:
        payload = ApplicationInput.model_validate(details).model_dump(mode="json")
        if application_id is None:
            self._request("POST", "/applications", body=payload)
        else:
            self._request("PUT", f"/applications/{application_id}", body=payload)

    def delete_application(self, application_id: int) -> None:
        self._request("DELETE", f"/applications/{application_id}")

    def dashboard(self) -> DashboardResponse:
        return self._validated(DashboardResponse, self._request("GET", "/dashboard"))

    def automation_activity(self) -> ActivityResponse:
        return self._validated(ActivityResponse, self._request("GET", "/automation/activity"))

    def export_applications(self) -> bytes:
        return self._request("GET", "/applications/export").content

    def import_applications(self, content: bytes) -> ImportResponse:
        response = self._request("POST", "/applications/import", file=("applications.csv", content, "text/csv"))
        return self._validated(ImportResponse, response)

    def list_descriptions(self) -> list[DescriptionResponse]:
        return self._validated(list[DescriptionResponse], self._request("GET", "/job-descriptions"))

    def save_description(self, text: str, description_id: int | None = None) -> DescriptionResponse:
        if description_id is None:
            response = self._request("POST", "/job-descriptions", body={"text": text})
        else:
            response = self._request("PUT", f"/job-descriptions/{description_id}", body={"text": text})
        return self._validated(DescriptionResponse, response)

    def extract_cv(self, content: bytes) -> CVTextResponse:
        response = self._request("POST", "/cv/extract", file=("cv.pdf", content, "application/pdf"))
        return self._validated(CVTextResponse, response)

    def provider(self) -> ProviderResponse:
        return self._validated(ProviderResponse, self._request("GET", "/cv/provider"))

    def match_cv(
        self, cv: CVTextResponse, description: str, *, external_consent: bool, provider_destination: str | None,
    ) -> MatchResponse:
        # The API validates the submitted snapshot. The user sees the same text in the local preview.
        payload = MatchInput(
            pages=cv.pages, job_description=description,
            external_consent=external_consent, provider_destination=provider_destination,
        )
        response = self._request("POST", "/cv/match", body=payload.model_dump(mode="json"))
        return self._validated(MatchResponse, response)


def configured_backend() -> BackendClient:
    try:
        api_key = read_secret("JOBTRACK_API_KEY")
    except SecretFileError as exc:
        raise BackendError("missing_api_key", str(exc)) from None
    return BackendClient(
        os.environ.get("JOBTRACK_API_URL") or "http://127.0.0.1:8000",
        api_key, internal_host=os.environ.get("JOBTRACK_API_INTERNAL_HOST"),
    )
