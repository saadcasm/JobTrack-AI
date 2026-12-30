from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import date
from pathlib import Path

import pytest

from jobtrack.models import Application, ApplicationDetails, Status, ValidationError
from jobtrack.repository import ApplicationNotFound, ApplicationRepository, DuplicateApplication, ImportResult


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
    beta = repository.add(replace(details, company="Beta", location="Montréal", status=Status.OFFER, url=""))
    saved = repository.add(replace(details, company="100% Labs", status=Status.SAVED, application_date=None, url=""))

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
        ("deadline", "tomorrow", "valid deadline"),
        ("follow_up_date", "next week", "valid follow-up date"),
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


def test_duplicate_checks_on_add_and_edit(repository: ApplicationRepository, details: ApplicationDetails) -> None:
    first = repository.add(details)
    with pytest.raises(DuplicateApplication):
        repository.add(replace(details, company="Other", url="https://EXAMPLE.com/jobs/123"))
    with pytest.raises(DuplicateApplication):
        repository.add(replace(details, company="ACME", title="software  engineer", location="TORONTO", url=""))

    distinct_listing = replace(details, url="https://example.com/jobs/456")
    second = repository.add(distinct_listing)
    with pytest.raises(DuplicateApplication):
        repository.update(second, details)
    assert repository.list()[0] == Application(second, distinct_listing)

    no_url = replace(details, company="Beta", url="")
    repository.add(no_url)
    with pytest.raises(DuplicateApplication):
        repository.add(replace(no_url, url="https://example.com/jobs/789"))
    repository.update(first, replace(details, notes="Ask about remote work."))
    assert len(repository.list()) == 3


def test_concurrent_adds_do_not_create_duplicates(
    repository: ApplicationRepository, details: ApplicationDetails
) -> None:
    def try_add() -> bool:
        try:
            repository.add(details)
        except DuplicateApplication:
            return False
        return True

    with ThreadPoolExecutor(max_workers=2) as executor:
        attempts = [executor.submit(try_add) for _ in range(2)]
        assert sorted(attempt.result() for attempt in attempts) == [False, True]
    assert len(repository.list()) == 1


def test_duplicate_urls_ignore_tracking_and_keep_job_identifiers(
    repository: ApplicationRepository, details: ApplicationDetails
) -> None:
    tracked_url = "https://example.com/job?jobId=1&UTM_Source=feed&%66bclid=click&ref=a%2Bb"
    first = repository.add(replace(details, url=tracked_url))
    with pytest.raises(DuplicateApplication):
        repository.add(replace(details, url="https://EXAMPLE.com/job?jobId=1&ref=a%2Bb&gclid=search"))
    repository.add(replace(details, url="https://example.com/job?jobId=2&ref=a%2Bb"))
    repository.add(replace(details, url="https://example.com/job?jobId=1&ref=a%2Bb#/other"))
    assert next(item.details.url for item in repository.list() if item.id == first) == tracked_url


def test_import_skips_duplicates_and_rolls_back_invalid_batch(
    repository: ApplicationRepository, details: ApplicationDetails
) -> None:
    repository.add(details)
    new_listing = replace(details, company="Beta", url="", notes="First version")
    result = repository.import_applications([details, new_listing, replace(new_listing, notes="Duplicate")])
    assert result == ImportResult(added=1, skipped_duplicates=2)
    assert [app.details for app in repository.list()] == [new_listing, details]

    with pytest.raises(ValidationError):
        repository.import_applications([replace(new_listing, company="Gamma"), replace(new_listing, title="")])
    assert [app.details for app in repository.list()] == [new_listing, details]


def test_weekly_counts_include_zero_weeks_and_respect_date_boundaries(
    repository: ApplicationRepository, details: ApplicationDetails
) -> None:
    applied_dates = (
        date(2025, 11, 16), date(2025, 11, 17), date(2026, 1, 4), date(2026, 1, 5),
        date(2026, 1, 7), date(2026, 1, 8), None,
    )
    for index, applied_on in enumerate(applied_dates):
        repository.add(replace(details, company=f"Company {index}", url="", application_date=applied_on))

    assert repository.weekly_counts(date(2026, 1, 7)) == {
        date(2025, 11, 17): 1,
        date(2025, 11, 24): 0,
        date(2025, 12, 1): 0,
        date(2025, 12, 8): 0,
        date(2025, 12, 15): 0,
        date(2025, 12, 22): 0,
        date(2025, 12, 29): 1,
        date(2026, 1, 5): 2,
    }
