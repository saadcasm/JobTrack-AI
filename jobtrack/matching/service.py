"""Consent checks, source verification, and deterministic compatibility scoring."""

import re

from jobtrack.matching.evidence import assess_evidence, build_contexts, build_job_contexts
from jobtrack.matching.pdf import CVPage
from jobtrack.matching.providers import MatchProvider, ProviderError
from jobtrack.matching.schemas import MatchResult, SkillFinding, SkillStatus
from jobtrack.models import validate_job_description


WEIGHTS = {"required": 2, "preferred": 1}
CREDIT = {SkillStatus.DEMONSTRATED: 1, SkillStatus.PARTIAL: 0.5, SkillStatus.MISSING: 0, SkillStatus.UNCERTAIN: 0}
SCORING_VERSION = 3


class ConsentRequired(ValueError):
    """An external request needs the user's consent for this run."""


def match_cv(
    provider: MatchProvider, pages: tuple[CVPage, ...], job_description: str, *, external_consent: bool = False,
) -> MatchResult:
    if provider.external_destination and not external_consent:
        raise ConsentRequired("Confirm that you want to send both texts to the external provider.")
    description = validate_job_description(job_description)
    if not pages or not any(page.text.strip() for page in pages):
        raise ProviderError("Upload a CV with readable text before analyzing.")

    assessment = provider.assess(pages, description)
    source = _normalized(description)
    cv_by_page = {page.number: _normalized(page.text) for page in pages}
    contexts = build_contexts(pages)
    job_contexts = build_job_contexts(description)
    findings: list[SkillFinding] = []
    seen: set[str] = set()
    for requirement in assessment.requirements:
        skill = _normalized(requirement.skill).casefold()
        job_quote = _normalized(requirement.job_quote)
        skill_pattern = r"(?<!\w)" + re.escape(skill) + r"(?!\w)"
        if skill in seen or job_quote not in source or not re.search(skill_pattern, job_quote.casefold()):
            raise ProviderError("The assessment contained duplicate or unverifiable requirements. Try again.")
        seen.add(skill)
        evidence = requirement.cv_evidence
        if evidence and _normalized(evidence.quote) not in cv_by_page.get(evidence.page, ""):
            raise ProviderError("The assessment cited CV text that could not be verified. Try again.")
        findings.append(assess_evidence(requirement, contexts, job_contexts))

    earned_points = sum(WEIGHTS[item.requirement.priority] * CREDIT[item.status] for item in findings)
    total_weight = sum(WEIGHTS[item.requirement.priority] for item in findings)
    return MatchResult(tuple(findings), earned_points, total_weight)


def _normalized(value: str) -> str:
    return " ".join(value.split())
