"""Pydantic contracts for the local API and Streamlit client."""

from datetime import date
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StringConstraints, model_validator

from jobtrack.matching.pdf import MAX_CV_CHARS, MAX_PDF_PAGES
from jobtrack.matching.schemas import CVEvidence, MatchResult, Priority, SkillStatus
from jobtrack.models import MAX_JOB_DESCRIPTION_CHARS, ApplicationDetails, Status


class InputModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ResponseModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class ApplicationInput(InputModel):
    model_config = ConfigDict(extra="forbid", from_attributes=True)

    company: str
    title: str
    location: str = ""
    salary: str = ""
    url: str = ""
    application_date: date | None = None
    status: Status = Status.APPLIED
    deadline: date | None = None
    notes: str = ""
    follow_up_date: date | None = None

    def to_details(self) -> ApplicationDetails:
        return ApplicationDetails(**self.model_dump())


class ApplicationResponse(ResponseModel):
    id: int
    details: ApplicationInput


class WeeklyCount(BaseModel):
    week_start: date
    count: int


class DashboardResponse(BaseModel):
    status_counts: dict[Status, int]
    weekly_counts: list[WeeklyCount]


class ImportResponse(ResponseModel):
    added: int
    skipped_duplicates: int


DescriptionText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_JOB_DESCRIPTION_CHARS)]


class DescriptionInput(InputModel):
    text: DescriptionText


class DescriptionResponse(ResponseModel):
    id: int
    text: str


class CVPageInput(InputModel):
    model_config = ConfigDict(extra="forbid", from_attributes=True)

    number: Annotated[int, Field(strict=True, ge=1, le=MAX_PDF_PAGES)]
    text: Annotated[str, StringConstraints(min_length=1, max_length=MAX_CV_CHARS)]


class CVTextResponse(BaseModel):
    pages: list[CVPageInput]


class ProviderResponse(BaseModel):
    label: str
    external_destination: str | None
    scoring_version: int


class MatchInput(InputModel):
    pages: list[CVPageInput] = Field(min_length=1, max_length=MAX_PDF_PAGES)
    job_description: DescriptionText
    external_consent: StrictBool = False
    provider_destination: str | None = None

    @model_validator(mode="after")
    def validate_pages(self) -> "MatchInput":
        if len({page.number for page in self.pages}) != len(self.pages):
            raise ValueError("CV page numbers must be unique.")
        if sum(len(page.text) for page in self.pages) > MAX_CV_CHARS:
            raise ValueError(f"Use a CV with {MAX_CV_CHARS:,} characters or fewer.")
        if not any(page.text.strip() for page in self.pages):
            raise ValueError("Upload a CV with readable text before analyzing.")
        return self


class FindingResponse(BaseModel):
    skill: str
    priority: Priority
    job_quote: str
    status: SkillStatus
    explanation: str
    evidence: CVEvidence | None
    conflicting_evidence: CVEvidence | None


class MatchResponse(BaseModel):
    score: int | None
    earned_points: float
    total_weight: int
    findings: list[FindingResponse]

    @classmethod
    def from_result(cls, result: MatchResult) -> "MatchResponse":
        return cls(
            score=result.score, earned_points=result.earned_points, total_weight=result.total_weight,
            findings=[FindingResponse(
                skill=item.requirement.skill, priority=item.requirement.priority, job_quote=item.requirement.job_quote,
                status=item.status, explanation=item.explanation, evidence=item.evidence,
                conflicting_evidence=item.conflicting_evidence,
            ) for item in result.findings],
        )


class HealthResponse(BaseModel):
    status: Literal["ok"] = "ok"


class ErrorField(BaseModel):
    field: str
    message: str


class ErrorDetail(BaseModel):
    code: str
    message: str
    fields: list[ErrorField] = Field(default_factory=list)


class ErrorResponse(BaseModel):
    error: ErrorDetail
