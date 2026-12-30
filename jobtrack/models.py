"""Application records and the validation shared by all write operations."""

from dataclasses import dataclass, replace
from datetime import date
from enum import StrEnum
from urllib.parse import urlsplit


MAX_JOB_DESCRIPTION_CHARS = 20_000


class Status(StrEnum):
    SAVED = "Saved"
    APPLIED = "Applied"
    INTERVIEWING = "Interviewing"
    OFFER = "Offer"
    REJECTED = "Rejected"
    WITHDRAWN = "Withdrawn"


class ValidationError(ValueError):
    """An application field needs correction."""


@dataclass(frozen=True)
class ApplicationDetails:
    company: str
    title: str
    location: str
    salary: str
    url: str
    application_date: date | None
    status: Status
    deadline: date | None = None
    notes: str = ""
    follow_up_date: date | None = None

    def validated(self) -> "ApplicationDetails":
        details = replace(
            self,
            company=self.company.strip(),
            title=self.title.strip(),
            location=self.location.strip(),
            salary=self.salary.strip(),
            url=self.url.strip(),
        )
        if not details.company or not details.title:
            raise ValidationError("Enter both a company and a job title.")
        if not isinstance(details.status, Status):
            raise ValidationError("Choose a valid application status.")
        if details.application_date is not None and type(details.application_date) is not date:
            raise ValidationError("Enter a valid application date.")
        if details.deadline is not None and type(details.deadline) is not date:
            raise ValidationError("Enter a valid deadline.")
        if details.follow_up_date is not None and type(details.follow_up_date) is not date:
            raise ValidationError("Enter a valid follow-up date.")
        if details.url:
            _validate_url(details.url)
        return details


@dataclass(frozen=True)
class Application:
    id: int
    details: ApplicationDetails


@dataclass(frozen=True)
class JobDescription:
    id: int
    text: str


def validate_job_description(text: str) -> str:
    text = text.strip()
    if not text:
        raise ValidationError("Paste a job description before saving.")
    if len(text) > MAX_JOB_DESCRIPTION_CHARS:
        raise ValidationError(f"Use a job description of {MAX_JOB_DESCRIPTION_CHARS:,} characters or fewer.")
    return text


def _validate_url(url: str) -> None:
    message = "Enter a complete application URL beginning with http:// or https://."
    if any(char.isspace() or ord(char) < 32 or ord(char) == 127 for char in url) or "\\" in url:
        raise ValidationError(message)
    try:
        parsed = urlsplit(url)
        port = parsed.port
    except ValueError as exc:
        raise ValidationError(message) from exc
    if (
        parsed.scheme not in {"http", "https"}
        or not parsed.hostname
        or parsed.username is not None
        or port == 0
    ):
        raise ValidationError(message)
