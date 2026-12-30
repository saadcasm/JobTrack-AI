from dataclasses import replace
from datetime import date
from pathlib import Path

import pytest

from jobtrack.models import Application, ApplicationDetails, Status, ValidationError
from jobtrack.repository import ApplicationNotFound, ApplicationRepository


@pytest.fixture
def repository(tmp_path: Path) -> ApplicationRepository:
    repository = ApplicationRepository(tmp_path / "data" / "applications.sqlite3")
    repository.initialize()
    return repository


@pytest.fixture
def details() -> ApplicationDetails:
    return ApplicationDetails(
        company="Acme",
        title="Software Engineer",
        location="Toronto",
        salary="CAD 95,000–110,000",
        url="https://example.com/jobs/123",
        application_date=date(2025, 5, 12),
        status=Status.APPLIED,
    )


def test_crud_persists_across_repository_instances(
    repository: ApplicationRepository, details: ApplicationDetails
) -> None:
    application_id = repository.add(replace(details, company=" Acme ", url=f" {details.url} "))
    reopened = ApplicationRepository(repository.path)
    reopened.initialize()
    assert reopened.list() == [Application(application_id, details)]

    updated = replace(
        details,
        company="Acme Canada",
        title="Platform Engineer",
        location="Remote",
        salary="Negotiable",
        url="",
        application_date=None,
        status=Status.INTERVIEWING,
    )
    reopened.update(application_id, updated)
    assert repository.list() == [Application(application_id, updated)]

    reopened.delete(application_id)
    assert repository.list() == []
    with pytest.raises(ApplicationNotFound):
        reopened.update(application_id, details)
    with pytest.raises(ApplicationNotFound):
        reopened.delete(application_id)


def test_search_filter_sort_and_counts(repository: ApplicationRepository, details: ApplicationDetails) -> None:
    acme = repository.add(details)
    beta = repository.add(replace(details, company="Beta", location="Montréal", status=Status.OFFER))
    saved = repository.add(replace(details, company="100% Labs", status=Status.SAVED, application_date=None))

    assert [item.id for item in repository.list()] == [beta, acme, saved]
    assert [item.id for item in repository.list("  MONTRÉAL ")] == [beta]
    assert [item.id for item in repository.list("engineer", Status.APPLIED)] == [acme]
    assert [item.id for item in repository.list("%", Status.SAVED)] == [saved]
    assert repository.list("toronto", Status.OFFER) == []
    assert repository.status_counts() == {
        Status.SAVED: 1,
        Status.APPLIED: 1,
        Status.INTERVIEWING: 0,
        Status.OFFER: 1,
        Status.REJECTED: 0,
        Status.WITHDRAWN: 0,
    }


@pytest.mark.parametrize(
    ("field", "value", "message"),
    [
        ("company", "   ", "company and a job title"),
        ("title", "", "company and a job title"),
        ("url", "example.com/jobs/123", "complete application URL"),
        ("url", "ftp://example.com/jobs", "complete application URL"),
        ("url", "https:///jobs/123", "complete application URL"),
        ("url", "https://example.com:bad/jobs", "complete application URL"),
        ("url", "https://example.com/a b", "complete application URL"),
        ("status", "Unknown", "valid application status"),
        ("application_date", "yesterday", "valid application date"),
    ],
)
def test_invalid_records_are_not_written(
    repository: ApplicationRepository, details: ApplicationDetails, field: str, value: str, message: str
) -> None:
    application_id = repository.add(details)
    invalid = replace(details, **{field: value})
    with pytest.raises(ValidationError, match=message):
        repository.add(invalid)
    with pytest.raises(ValidationError, match=message):
        repository.update(application_id, invalid)
    assert repository.list() == [Application(application_id, details)]
