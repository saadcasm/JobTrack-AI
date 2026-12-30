from collections.abc import Callable, Iterator
from datetime import date
from pathlib import Path

import pymupdf
import pytest
from fastapi.testclient import TestClient

from jobtrack.csv_io import parse_csv
from jobtrack.matching.pdf import MAX_PDF_MB, CVPage
from jobtrack.matching.providers import MockProvider, ProviderError
from jobtrack.matching.schemas import Assessment, CVEvidence, Requirement


PREFIX = "/api/v1"


@pytest.fixture
def api(tmp_path: Path, api_client: Callable[..., TestClient]) -> Iterator[TestClient]:
    with api_client(tmp_path / "jobtrack.sqlite3") as client:
        yield client


def test_health_and_swagger_contract(api: TestClient) -> None:
    assert api.get("/health").json() == {"status": "ok"}
    assert "Swagger UI" in api.get("/docs").text
    spec = api.get("/openapi.json").json()
    assert spec["info"]["version"] == "0.5.0"
    assert set(spec["paths"][f"{PREFIX}/applications/{{application_id}}"]) == {"get", "put", "delete"}
    assert "multipart/form-data" in spec["paths"][f"{PREFIX}/cv/extract"]["post"]["requestBody"]["content"]
    assert spec["paths"][f"{PREFIX}/cv/match"]["post"]["responses"]["422"]["content"]["application/json"]["schema"]["$ref"].endswith("/ErrorResponse")


def test_crud_filters_and_dashboard(api: TestClient) -> None:
    records = f"{PREFIX}/applications"
    body = {
        "company": " Café Labs  ", "title": "Engineer", "location": "Montréal", "status": "Interviewing",
        "application_date": date.today().isoformat(), "notes": "Interview prep", "deadline": "2027-01-15",
    }
    created = api.post(records, json=body)
    assert created.status_code == 201
    item = created.json()
    location = created.headers["location"]
    assert item["details"]["company"] == "Café Labs"
    assert api.get(location).json() == item
    assert api.get(records, params={"search": "montréal", "status": "Interviewing"}).json() == [item]
    assert api.get(records, params={"search": "montréal", "status": "Offer"}).json() == []
    api.post(records, json={
        "company": "Saved role", "title": "Engineer", "status": "Saved", "application_date": date.today().isoformat(),
    }).raise_for_status()
    duplicate = api.post(records, json=body)
    assert duplicate.status_code == 409 and duplicate.json()["error"]["code"] == "duplicate_application"

    updated = api.put(location, json={**body, "status": "Offer", "notes": "Review the offer"})
    assert updated.json()["details"]["notes"] == "Review the offer"
    stats = api.get(f"{PREFIX}/dashboard").json()
    assert stats["status_counts"]["Offer"] == 1
    assert stats["status_counts"]["Saved"] == 1
    assert [week["count"] for week in stats["weekly_counts"]] == [0] * 7 + [1]
    deleted = api.delete(location)
    assert deleted.status_code == 204 and deleted.content == b""
    for method in ("GET", "PUT", "DELETE"):
        gone = api.request(method, location, json=body if method == "PUT" else None)
        assert gone.status_code == 404
        assert gone.json()["error"]["code"] == "application_not_found"


def test_validation_and_framework_errors_use_the_same_envelope(api: TestClient) -> None:
    records = f"{PREFIX}/applications"
    cases = (
        (api.post(records, json={"company": " ", "title": "Analyst"}), 422, "validation_error"),
        (api.post(records, json={"company": "A", "title": "B", "deadline": "bad-date"}), 422, "validation_error"),
        (api.get(records, params={"status": "secret-invalid-value"}), 422, "validation_error"),
        (api.get(f"{records}/999999999999999999999"), 422, "validation_error"),
        (api.get(f"{PREFIX}/no-such-route"), 404, "route_not_found"),
        (api.patch(records), 405, "method_not_allowed"),
    )
    for response, status, code in cases:
        assert response.status_code == status
        assert response.json()["error"]["code"] == code
        assert response.json()["error"]["message"]
        assert "secret-invalid-value" not in response.text


def test_database_unavailable_reports_unhealthy(tmp_path: Path, api_client: Callable[..., TestClient]) -> None:
    with api_client(tmp_path) as client:
        response = client.get("/health")
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "database_unavailable"
    assert str(tmp_path) not in response.text


def test_csv_import_is_atomic_and_export_escapes_spreadsheet_formulas(api: TestClient) -> None:
    endpoint = f"{PREFIX}/applications/import"
    bad = b"company,title,deadline\nAcme,Engineer,\nOther,Engineer,invalid-date\n"
    response = api.post(endpoint, files={"file": ("bad.csv", bad, "text/csv")})
    assert response.status_code == 422 and response.json()["error"]["code"] == "invalid_csv"
    assert api.get(f"{PREFIX}/applications").json() == []
    content = b"company,title,notes\nAcme,Engineer,=1+2\nAcme,Engineer,repeat\n"
    assert api.post(endpoint, files={"file": ("items.csv", content, "text/csv")}).json() == {
        "added": 1, "skipped_duplicates": 1,
    }
    exported = api.get(f"{PREFIX}/applications/export")
    assert exported.headers["content-type"].startswith("text/csv")
    assert exported.headers["content-disposition"].endswith('"jobtrack-applications.csv"')
    assert "'=1+2" in exported.text
    assert parse_csv(exported.content)[0].notes == "=1+2"


def test_saved_descriptions_pdf_and_match_score(api: TestClient) -> None:
    descriptions = f"{PREFIX}/job-descriptions"
    draft = {"text": "Required: Python\nPreferred: PostgreSQL"}
    created = api.post(descriptions, json=draft)
    assert created.status_code == 201
    item = created.json()
    update = {"text": "Required: Python\nPreferred: SQL"}
    assert api.put(f"{descriptions}/{item['id']}", json=update).status_code == 200
    assert api.get(descriptions).json() == [{"id": item["id"], **update}]
    assert api.put(f"{descriptions}/999", json=update).json()["error"]["code"] == "description_not_found"

    with pymupdf.open() as pdf:
        pdf.new_page().insert_text((50, 50), "My supervisor built Python services.")
        pdf.new_page().insert_text((50, 50), "Wrote SQL queries for inventory.")
        content = pdf.tobytes()
    extract = api.post(f"{PREFIX}/cv/extract", files={"file": ("test.pdf", content, "application/pdf")})
    assert extract.status_code == 200 and extract.headers["cache-control"] == "no-store"
    payload = {**extract.json(), "job_description": update["text"]}
    match = api.post(f"{PREFIX}/cv/match", json=payload)
    assert match.status_code == 200 and match.headers["cache-control"] == "no-store"
    assert match.json()["score"] == 33
    python, sql = match.json()["findings"]
    assert python["status"] == "missing" and sql["status"] == "demonstrated"
    assert sql["evidence"]["page"] == 2
    assert "cv_evidence" not in sql


def test_invalid_cv_and_invalid_match_input(api: TestClient) -> None:
    extract = f"{PREFIX}/cv/extract"
    invalid = api.post(extract, files={"file": ("test.pdf", b"not a PDF", "application/pdf")})
    assert invalid.status_code == 422 and invalid.json()["error"]["code"] == "invalid_cv"
    oversized = api.post(extract, files={"file": ("test.pdf", b"X" * (MAX_PDF_MB * 1024**2 + 1), "application/pdf")})
    assert oversized.status_code == 413 and oversized.json()["error"]["code"] == "upload_too_large"
    payload = {"pages": [{"number": 1, "text": "Private test CV text."}] * 2, "job_description": "Required: Python"}
    duplicate = api.post(f"{PREFIX}/cv/match", json=payload)
    assert duplicate.status_code == 422 and "must be unique" in duplicate.text
    assert "Private test CV text" not in duplicate.text


def test_external_match_requires_boolean_consent_and_the_current_destination(
    tmp_path: Path, api_client: Callable[..., TestClient],
) -> None:
    calls: list[tuple[CVPage, ...]] = []

    class ExternalProvider:
        label = "External test"
        external_destination = "example.test"

        def assess(self, pages: tuple[CVPage, ...], job_description: str) -> Assessment:
            calls.append(pages)
            return Assessment(requirements=[Requirement(
                skill="Python", priority="required", job_quote="Python",
                cv_evidence=CVEvidence(page=1, quote=pages[0].text),
            )])

    with api_client(tmp_path / "jobtrack.sqlite3", ExternalProvider) as api:
        provider = api.get(f"{PREFIX}/cv/provider").json()
        assert provider["external_destination"] == "example.test"
        body = {"pages": [{"number": 1, "text": "Built Python tools."}], "job_description": "Required: Python"}
        match = f"{PREFIX}/cv/match"
        denied = api.post(match, json={**body, "provider_destination": "example.test"})
        assert denied.status_code == 403 and denied.json()["error"]["code"] == "consent_required"
        assert api.post(match, json={**body, "external_consent": True, "provider_destination": "old.test"}).status_code == 403
        assert api.post(match, json={**body, "external_consent": "true", "provider_destination": "example.test"}).status_code == 422
        assert calls == []
        consented = api.post(match, json={**body, "external_consent": True, "provider_destination": "example.test"})
        assert consented.json()["score"] == 100
        assert calls == [(CVPage(1, "Built Python tools."),)]


def test_provider_configuration_error_leaves_tracker_available(tmp_path: Path, api_client: Callable[..., TestClient]) -> None:
    def broken_provider() -> MockProvider:
        raise ProviderError("Set the external model first.")

    with api_client(tmp_path / "jobtrack.sqlite3", broken_provider) as client:
        assert client.get("/health").status_code == 200
        assert client.get(f"{PREFIX}/applications").json() == []
        unavailable = client.get(f"{PREFIX}/cv/provider")
        assert unavailable.status_code == 503
        assert unavailable.json()["error"]["code"] == "provider_unavailable"
