"""Validated provider output and the resulting compatibility score."""

from dataclasses import dataclass
from enum import StrEnum
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints


MAX_REQUIREMENTS = 25
Priority = Literal["required", "preferred"]
EvidenceQuote = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]


class CVEvidence(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    page: int = Field(ge=1)
    quote: EvidenceQuote


class Requirement(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    skill: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=180)]
    priority: Priority
    job_quote: EvidenceQuote
    cv_evidence: CVEvidence | None


class Assessment(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    requirements: list[Requirement] = Field(max_length=MAX_REQUIREMENTS)


class SkillStatus(StrEnum):
    DEMONSTRATED = "demonstrated"
    PARTIAL = "partial"
    MISSING = "missing"
    UNCERTAIN = "uncertain"


@dataclass(frozen=True)
class SkillFinding:
    requirement: Requirement
    status: SkillStatus
    explanation: str
    evidence: CVEvidence | None = None
    conflicting_evidence: CVEvidence | None = None


@dataclass(frozen=True)
class MatchResult:
    findings: tuple[SkillFinding, ...]
    earned_points: float
    total_weight: int

    @property
    def score(self) -> int | None:
        if not self.total_weight:
            return None
        return round(100 * self.earned_points / self.total_weight)

    def for_status(self, status: SkillStatus) -> tuple[SkillFinding, ...]:
        return tuple(finding for finding in self.findings if finding.status == status)
