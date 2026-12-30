import io
import json
from collections.abc import Callable
from typing import NoReturn
from urllib.error import HTTPError
from urllib.request import Request

import pymupdf
import pytest

import jobtrack.matching.providers as providers
from jobtrack.matching.pdf import MAX_PDF_MB, CVPage, CVReadError, extract_cv
from jobtrack.matching.providers import MockProvider, ProviderError, configured_provider
from jobtrack.matching.schemas import Assessment, CVEvidence, Requirement, SkillStatus
from jobtrack.matching.service import ConsentRequired, match_cv


DESCRIPTION = "Required: Python and Docker\nPreferred: SQL"
PAGES = (
    CVPage(1, "Built Python services with SQL."),
    CVPage(3, "No experience with Docker."),
)
PROVIDER_ENV = {
    "JOBTRACK_LLM_PROVIDER": "openai-compatible",
    "JOBTRACK_LLM_API_KEY": "test-key",
    "JOBTRACK_LLM_MODEL": "test-model",
    "JOBTRACK_LLM_BASE_URL": "https://ai.example.test/v1/",
}


class ExternalStub:
    label = "External stub"
    external_destination = "ai.example.test"

    def __init__(self, assessment: Assessment) -> None:
        self.assessment = assessment
        self.calls = 0

    def assess(self, pages: tuple[CVPage, ...], job_description: str) -> Assessment:
        self.calls += 1
        return self.assessment


def test_extract_pdf_preserves_physical_page_numbers() -> None:
    with pymupdf.open() as pdf:
        pdf.new_page().insert_text((50, 50), PAGES[0].text)
        pdf.new_page()
        pdf.new_page().insert_text((50, 50), PAGES[1].text)
        assert extract_cv(pdf.tobytes()) == PAGES


def test_pdf_errors_for_unreadable_scanned_encrypted_and_oversized_content() -> None:
    with pytest.raises(CVReadError, match="Could not read the PDF"):
        extract_cv(b"This is not a PDF")
    with pytest.raises(CVReadError, match="MB or less"):
        extract_cv(b"X" * (MAX_PDF_MB * 1024 * 1024 + 1))
    with pymupdf.open() as pdf:
        pdf.new_page()
        with pytest.raises(CVReadError, match="No selectable text"):
            extract_cv(pdf.tobytes())
        encrypted = pdf.tobytes(encryption=pymupdf.PDF_ENCRYPT_AES_256, owner_pw="owner", user_pw="user")
        with pytest.raises(CVReadError, match="password-free"):
            extract_cv(encrypted)


def test_default_mock_scores_required_and_preferred_skills_without_network(monkeypatch: pytest.MonkeyPatch) -> None:
    def fail_if_called(*args: object) -> None:
        pytest.fail("Mock matching tried to open a network connection.")

    monkeypatch.setattr(providers, "build_opener", fail_if_called)
    result = match_cv(configured_provider({}), PAGES, DESCRIPTION)
    assert result.score == 60
    assert (result.earned_points, result.total_weight) == (3, 5)
    demonstrated = result.for_status(SkillStatus.DEMONSTRATED)
    assert [item.requirement.skill for item in demonstrated] == ["Python", "SQL"]
    assert [item.requirement.skill for item in result.for_status(SkillStatus.MISSING)] == ["Docker"]
    assert demonstrated[0].evidence == CVEvidence(page=1, quote=PAGES[0].text)
    assert match_cv(MockProvider(), (CVPage(1, "Built JavaScript apps."),), "Required: Java").score == 0


def test_external_provider_requires_consent_before_any_call() -> None:
    stub = ExternalStub(Assessment(requirements=[]))
    with pytest.raises(ConsentRequired):
        match_cv(stub, PAGES, DESCRIPTION)
    assert stub.calls == 0
    assert match_cv(stub, PAGES, DESCRIPTION, external_consent=True).score is None
    assert stub.calls == 1


@pytest.mark.parametrize(("skill", "job_quote", "evidence", "message"), [
    ("Python", "Python", CVEvidence(page=1, quote="Built a Python platform at NASA."), "CV text"),
    ("Python", "Python", CVEvidence(page=3, quote=PAGES[0].text), "CV text"),
    ("Rust", "Rust", None, "unverifiable requirements"),
    ("Rust", "Python", None, "unverifiable requirements"),
    ("Doc", "Docker", None, "unverifiable requirements"),
])
def test_fabricated_claims_or_page_references_are_rejected(
    skill: str, job_quote: str, evidence: CVEvidence | None, message: str,
) -> None:
    requirement = Requirement(skill=skill, job_quote=job_quote, priority="required", cv_evidence=evidence)
    stub = ExternalStub(Assessment(requirements=[requirement]))
    with pytest.raises(ProviderError, match=message):
        match_cv(stub, PAGES, DESCRIPTION, external_consent=True)


def test_duplicate_reported_requirements_cannot_inflate_the_score() -> None:
    item = Requirement(skill="Python", job_quote="Python", priority="required", cv_evidence=None)
    stub = ExternalStub(Assessment(requirements=[item, item]))
    with pytest.raises(ProviderError, match="duplicate"):
        match_cv(stub, PAGES, DESCRIPTION, external_consent=True)


@pytest.mark.parametrize(("job", "cv", "cite", "status", "score"), [
    ("Python", "Organized team schedules.", "Organized team schedules.", SkillStatus.MISSING, 0),
    ("Python", "Maintained Python documentation for the team.", "Maintained Python documentation", SkillStatus.UNCERTAIN, 0),
    ("Python", "I never used Python at work.", "used Python at work", SkillStatus.MISSING, 0),
    ("Python", "I would have used Python if time allowed.", "used Python", SkillStatus.MISSING, 0),
    ("Python", "Using Python would streamline the pipeline.", "Using Python", SkillStatus.MISSING, 0),
    ("Python", "I discussed Python and want to learn it.", "Python", SkillStatus.MISSING, 0),
    ("Python", "Python was not actively used on the project.", "Python", SkillStatus.MISSING, 0),
    ("Python", "I had training on Python, but I have not used it.", "training on Python", SkillStatus.UNCERTAIN, 0),
    ("Python", "My colleague used Python and I prepared the slides.", "used Python", SkillStatus.MISSING, 0),
    ("Python", "My engineering manager built Python forecasting pipelines.", "built Python forecasting pipelines", SkillStatus.MISSING, 0),
    ("Python", "Python tools were developed by my supervisor.", "Python tools were developed", SkillStatus.MISSING, 0),
    ("Python", "I assisted my supervisor in building Python tools.", "building Python tools", SkillStatus.UNCERTAIN, 0),
    ("Python", "As an engineering manager, I built Python tools.", "built Python tools", SkillStatus.DEMONSTRATED, 100),
    ("Python", "My manager built Python tools and I maintained Python services.", "maintained Python services", SkillStatus.DEMONSTRATED, 100),
    ("Python", "My supervisor has developed Python pipelines.", "developed Python pipelines", SkillStatus.MISSING, 0),
    ("Python", "My manager designed and implemented Python systems.", "implemented Python systems", SkillStatus.MISSING, 0),
    ("Python", "Python tools were developed and maintained by my manager.", "Python tools were developed", SkillStatus.MISSING, 0),
    ("Python", "Our team deployed Python jobs.", "deployed Python jobs", SkillStatus.UNCERTAIN, 0),
    ("Python", "Managed a team using Python.", "using Python", SkillStatus.UNCERTAIN, 0),
    ("building REST APIs with Python", "Built Python inventory reports.", "Built Python inventory reports", SkillStatus.PARTIAL, 50),
    ("building REST APIs with Python", "Built REST APIs using Python.", "Built REST APIs using Python", SkillStatus.DEMONSTRATED, 100),
    ("3 years of Python", "Used Python for up to 3 years.", "Used Python", SkillStatus.PARTIAL, 50),
    ("3 years of Python", "Used Python for 2–4 years.", "Used Python", SkillStatus.PARTIAL, 50),
    ("Python", "Practiced Python in a lab.", "Practiced Python", SkillStatus.PARTIAL, 50),
    ("Python", "Python is listed among my skills.", "Python", SkillStatus.UNCERTAIN, 0),
    ("Python", "Built Python services without downtime.", "Built Python services", SkillStatus.DEMONSTRATED, 100),
    ("Python", "Built Python dashboards and interested in learning Go.", "Built Python dashboards", SkillStatus.DEMONSTRATED, 100),
    ("Python", "Used Python on reports that could help the team.", "Used Python on reports", SkillStatus.DEMONSTRATED, 100),
])
def test_genuine_quotes_need_relevant_applicant_context(
    job: str, cv: str, cite: str, status: SkillStatus, score: int,
) -> None:
    item = Requirement(skill="Python", job_quote=job, priority="required", cv_evidence=CVEvidence(page=1, quote=cite))
    stub = ExternalStub(Assessment(requirements=[item]))
    result = match_cv(stub, (CVPage(1, cv),), job, external_consent=True)
    finding, = result.findings
    assert (finding.status, result.score) == (status, score)
    if finding.evidence:
        assert finding.evidence.quote in cv
    if cv == "Organized team schedules.":
        assert finding.evidence is None


def test_partial_preferred_credit_and_conflicting_evidence() -> None:
    description = "Required: Python\nPreferred: SQL"
    pages = (CVPage(1, "Built Python apps. I never used Python."), CVPage(2, "Familiar with SQL."))
    result = match_cv(MockProvider(), pages, description)
    conflicted, partial = result.findings
    assert conflicted.status == SkillStatus.UNCERTAIN
    assert conflicted.evidence == CVEvidence(page=1, quote="I never used Python.")
    assert conflicted.conflicting_evidence == CVEvidence(page=1, quote="Built Python apps.")
    assert partial.status == SkillStatus.PARTIAL
    assert (result.earned_points, result.total_weight, result.score) == (0.5, 3, 17)


def test_provider_cannot_improve_score_by_cropping_job_qualifiers() -> None:
    item = Requirement(skill="Python", job_quote="Python", priority="required", cv_evidence=None)
    result = match_cv(
        ExternalStub(Assessment(requirements=[item])), (CVPage(1, "Built Python tools."),),
        "Required: 3 years of Python and SQL", external_consent=True,
    )
    finding, = result.findings
    assert finding.status == SkillStatus.PARTIAL
    assert "duration" in finding.explanation


def fake_transport(monkeypatch: pytest.MonkeyPatch, handler: Callable[[Request], io.BytesIO]) -> list[Request]:
    calls: list[Request] = []

    class Opener:
        def open(self, request: Request, timeout: int) -> io.BytesIO:
            assert timeout > 0
            calls.append(request)
            return handler(request)

    def build_opener(redirect_handler: object) -> Opener:
        assert isinstance(redirect_handler, providers._NoRedirect)
        return Opener()

    monkeypatch.setattr(providers, "build_opener", build_opener)
    return calls


def test_external_request_only_contains_extracted_documents_and_validates_json(monkeypatch: pytest.MonkeyPatch) -> None:
    answer = Assessment(requirements=[
        Requirement(skill="Python", job_quote="Python", priority="required", cv_evidence=CVEvidence(
            page=1, quote=PAGES[0].text,
        )),
        Requirement(skill="Docker", job_quote="Docker", priority="required", cv_evidence=None),
    ])
    response = {"choices": [{"finish_reason": "stop", "message": {"content": answer.model_dump_json()}}]}
    calls = fake_transport(monkeypatch, lambda _: io.BytesIO(json.dumps(response).encode()))
    provider = configured_provider(PROVIDER_ENV)
    with pytest.raises(ConsentRequired):
        match_cv(provider, PAGES, DESCRIPTION)
    assert calls == []
    assert match_cv(provider, PAGES, DESCRIPTION, external_consent=True).score == 50
    request, = calls
    assert request.full_url == "https://ai.example.test/v1/chat/completions"
    assert request.get_header("Authorization") == "Bearer test-key"
    assert "test-key" not in repr(provider)
    assert request.data is not None
    payload = json.loads(request.data)
    assert payload["response_format"] == {"type": "json_object"}
    assert payload["model"] == "test-model"
    assert "test-key" not in request.data.decode()
    assert json.loads(payload["messages"][1]["content"]) == {
        "job_description": DESCRIPTION,
        "cv_pages": [{"number": page.number, "text": page.text} for page in PAGES],
    }


@pytest.mark.parametrize(("response", "message"), [
    ({"choices": []}, "invalid assessment"),
    ({"choices": [{"finish_reason": "length", "message": {}}]}, "did not complete"),
    ({"choices": [{"message": {"refusal": "refused"}}]}, "did not complete"),
    ({"choices": [{"message": {"content": '{"requirements": [], "score": 100}'}}]}, "invalid assessment"),
    ({"choices": [{"message": {"content": "sensitive raw data"}}]}, "invalid assessment"),
])
def test_provider_handles_unusable_responses_without_exposing_payloads(
    monkeypatch: pytest.MonkeyPatch, response: dict[str, object], message: str,
) -> None:
    fake_transport(monkeypatch, lambda _: io.BytesIO(json.dumps(response).encode()))
    with pytest.raises(ProviderError, match=message) as error:
        match_cv(configured_provider(PROVIDER_ENV), PAGES, DESCRIPTION, external_consent=True)
    assert "sensitive raw data" not in str(error.value)


@pytest.mark.parametrize(("code", "message"), [(301, "HTTP 301"), (401, "credentials"), (429, "quota")])
def test_provider_http_failures_are_safe(monkeypatch: pytest.MonkeyPatch, code: int, message: str) -> None:
    def fail(request: Request) -> NoReturn:
        raise HTTPError(request.full_url, code, "private upstream response", None, io.BytesIO(b"secret"))

    calls = fake_transport(monkeypatch, fail)
    with pytest.raises(ProviderError, match=message) as error:
        match_cv(configured_provider(PROVIDER_ENV), PAGES, DESCRIPTION, external_consent=True)
    assert "secret" not in str(error.value)
    assert len(calls) == 1


@pytest.mark.parametrize(("setting", "value"), [
    ("JOBTRACK_LLM_PROVIDER", "unknown"),
    ("JOBTRACK_LLM_API_KEY", ""),
    ("JOBTRACK_LLM_MODEL", ""),
    ("JOBTRACK_LLM_BASE_URL", "http://api.example.test/v1"),
    ("JOBTRACK_LLM_BASE_URL", "https://secret@api.example.test/v1"),
    ("JOBTRACK_LLM_BASE_URL", "https://api.example.test/v1?key=secret"),
])
def test_invalid_provider_configuration_is_reported_without_secrets(setting: str, value: str) -> None:
    with pytest.raises(ProviderError, match=setting) as error:
        configured_provider({**PROVIDER_ENV, setting: value})
    assert "secret" not in str(error.value)
