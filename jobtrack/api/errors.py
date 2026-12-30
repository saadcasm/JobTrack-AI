"""Translate domain, storage, and HTTP failures into one error contract."""

import logging
import sqlite3

import psycopg
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException

from jobtrack.api.schemas import ErrorDetail, ErrorField, ErrorResponse
from jobtrack.automation.models import EventConflict, RetriesExhausted, RetryableFailure, RunNotFound
from jobtrack.csv_io import CSVImportError
from jobtrack.matching.pdf import CVReadError
from jobtrack.matching.providers import ProviderError
from jobtrack.matching.service import ConsentRequired
from jobtrack.migrations import UnsupportedSchema
from jobtrack.models import ValidationError
from jobtrack.repository import ApplicationNotFound, DuplicateApplication, JobDescriptionNotFound
from jobtrack.services import DatabaseUnavailable, ProviderUnavailable


LOGGER = logging.getLogger(__name__)


class UploadTooLarge(ValueError):
    """A multipart upload exceeds the processing limit."""


class InvalidAPIKey(PermissionError):
    """The request did not present a valid key."""


class InsufficientAccess(PermissionError):
    """The supplied key is valid for a different scope."""


class AuthenticationUnavailable(RuntimeError):
    """The server's API key is missing or invalid."""


DOMAIN_ERRORS = {
    EventConflict: (409, "event_conflict", None),
    RetriesExhausted: (409, "retries_exhausted", None),
    RetryableFailure: (503, "workflow_retryable", None),
    RunNotFound: (404, "run_not_found", "This workflow execution does not exist."),
    InvalidAPIKey: (401, "invalid_api_key", "Send a valid JobTrack API key in the X-API-Key header."),
    InsufficientAccess: (403, "insufficient_access", "This API key is scoped to automation operations."),
    AuthenticationUnavailable: (503, "authentication_unavailable", "Check that the backend API keys are configured and distinct."),
    ApplicationNotFound: (404, "application_not_found", "This application no longer exists."),
    JobDescriptionNotFound: (404, "description_not_found", "This job description no longer exists."),
    DuplicateApplication: (409, "duplicate_application", None),
    ValidationError: (422, "validation_error", None),
    CSVImportError: (422, "invalid_csv", None),
    CVReadError: (422, "invalid_cv", None),
    UploadTooLarge: (413, "upload_too_large", None),
    ConsentRequired: (403, "consent_required", None),
    ProviderError: (502, "provider_error", None),
    ProviderUnavailable: (503, "provider_unavailable", None),
    UnsupportedSchema: (503, "unsupported_schema", "This database requires a newer release of JobTrack AI."),
}


def _error(status: int, code: str, message: str, fields: list[ErrorField] | None = None) -> JSONResponse:
    body = ErrorResponse(error=ErrorDetail(code=code, message=message, fields=fields or []))
    return JSONResponse(status_code=status, content=body.model_dump(mode="json"))


async def _domain_error(_: Request, exc: Exception) -> JSONResponse:
    status, code, message = DOMAIN_ERRORS[type(exc)]
    response = _error(status, code, message if message is not None else str(exc))
    if isinstance(exc, RetryableFailure):
        response.headers["Retry-After"] = "2"
    return response


def install_error_handlers(app: FastAPI) -> None:
    for kind in DOMAIN_ERRORS:
        app.add_exception_handler(kind, _domain_error)

    @app.exception_handler(RequestValidationError)
    async def invalid_request(_: Request, exc: RequestValidationError) -> JSONResponse:
        fields = [
            ErrorField(field=".".join(map(str, item["loc"])), message=item["msg"])
            for item in exc.errors()
        ]
        return _error(422, "validation_error", "Check the request fields and try again.", fields)

    @app.exception_handler(HTTPException)
    async def http_error(_: Request, exc: HTTPException) -> JSONResponse:
        code = {404: "route_not_found", 405: "method_not_allowed"}.get(exc.status_code, "http_error")
        message = exc.detail if isinstance(exc.detail, str) else "The request could not be completed."
        response = _error(exc.status_code, code, message)
        if exc.headers:
            response.headers.update(exc.headers)
        return response

    async def database_error(_: Request, exc: Exception) -> JSONResponse:
        LOGGER.error("Database operation failed (%s)", type(exc).__name__)
        return _error(
            503, "database_unavailable",
            "Could not open the database or complete the operation. Check the database configuration and try again.",
        )

    app.add_exception_handler(sqlite3.Error, database_error)
    app.add_exception_handler(psycopg.Error, database_error)
    app.add_exception_handler(DatabaseUnavailable, database_error)

    @app.exception_handler(Exception)
    async def unexpected_error(_: Request, exc: Exception) -> JSONResponse:
        LOGGER.error("Unhandled API error (%s)", type(exc).__name__)
        return _error(500, "internal_error", "The request could not be completed. Try again.")
