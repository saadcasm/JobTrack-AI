"""Conservative, local assessment of relevant CV text and its context."""

import re
import unicodedata
from collections.abc import Iterator
from dataclasses import dataclass

from jobtrack.matching.pdf import CVPage
from jobtrack.matching.schemas import CVEvidence, Requirement, SkillFinding, SkillStatus


ALIASES = (
    ("kubernetes", "k8s"), ("postgresql", "postgres"), ("javascript", "js"),
    ("typescript", "ts"), ("amazon web services", "aws"),
    ("google cloud platform", "gcp"), ("continuous integration", "ci"),
    ("continuous delivery", "cd"), ("go", "golang"), ("microsoft excel", "excel"),
)
CASE_SENSITIVE_NAMES = {"go", "c", "r", "rust", "swift", "excel", "spark", "ruby", "react", "word", "teams"}
NUMBER_WORDS = {word: number for number, word in enumerate(
    ("zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten"),
)}
DURATION = re.compile(
    r"\b(?P<number>\d+(?:\.\d+)?|" + "|".join(NUMBER_WORDS)
    + r")\s*(?:[-–—]\s*\d+(?:\.\d+)?\s*|to\s+\d+(?:\.\d+)?\s*|\+?\s*)"
    r"(?P<unit>years?|yrs?|months?)\b",
)
SKILL_PREFIX = re.compile(
    r"^(?:(?:at least|minimum of|more than|over|at most|up to)\s+|"
    + DURATION.pattern + r"\s*(?:of\s+)?|"
    r"(?:production|professional|commercial|hands-on|practical|advanced|basic|prior)\s+|"
    r"(?:experience|proficiency|knowledge|familiarity|certification)\s+(?:with|in|of|using)\s+)+",
)
SKILL_SUFFIX = re.compile(r"\s+(?:experience|skills|proficiency|certification|in production)$")
TOOL_FOR_TASK = re.compile(r"^\b(?:build\w*|develop\w*|design\w*|deploy\w*|implement\w*|"
                           r"maintain\w*|automat\w*|operat\w*|writ\w*)\b.+\b(?:with|using|in)\s+(.+)$")
CLAUSE_BREAK = re.compile(
    r"[;•]|(?<=[.!?])\s+|\s+\b(?:however|whereas|while|although)\b\s+|"
    r"\s+\bbut\b(?!\s+also\b)\s+|"
    r"[ ,]+\b(?:and|then)\s+(?=(?:i\s+)?(?:built|used|wrote|developed|implemented|deployed|"
    r"maintained|managed|discussed|researched|learned|observed|planned|wanted|interested|eager|keen|"
    r"never|didn't|did not)\b)",
    re.IGNORECASE,
)
USE = re.compile(
    r"\b(?:applied|analyzed|administered|administering|automated|built|building|configured|configuring|"
    r"created|debugged|delivered|deployed|deploying|designed|developed|developing|facilitated|implemented|"
    r"implementing|integrated|maintained|maintaining|managed|managing|migrated|operated|operating|"
    r"optimized|performed|programmed|programming|ran|refactored|tested|trained|used|using|wrote|writing)\b",
)
NEGATED_BEFORE = re.compile(
    r"\b(?:no|lacks?|lacked|without)\s+(?:(?:any|prior|previous|hands-on|direct|professional|production)\s+)*"
    r"(?:(?:experience|knowledge|exposure|familiarity|skills?)\b|$)|"
    r"\b(?:never|not|haven't|hasn't|hadn't|didn't|don't|doesn't|couldn't|cannot|can't|unfamiliar with)\b"
    r"(?:\s+(?:ever|really|actually|personally|yet|been|had|have))*"
    r"(?:\s+(?:use[ds]?|using|work(?:ed)?|know[n]?|learn(?:ed)?|tried?|built|experience|familiar|"
    r"deploy(?:ed)?|implement(?:ed)?|program(?:med)?|written|trained))?\s*(?:with\s+|in\s+|of\s+)?$|"
    r"\b(?:never|not|haven't|hasn't|hadn't|didn't|don't|doesn't)\s+(?:ever\s+|actually\s+|personally\s+)*"
    r"(?:use[ds]?|work(?:ed)?|know|built|deploy(?:ed)?|implement(?:ed)?|program(?:med)?|tried|"
    r"have|had|written|trained|learned|studied)\b",
)
NEGATED_AFTER = re.compile(
    r"^\s*[:,–-]?\s*(?:(?:was|were|is|has been|had been|was ever|were ever)\s+)?"
    r"(?:(?:not|never)\s+(?:(?:actively|actually|personally|directly|ever)\s+)*"
    r"(?:used|deployed|implemented|applied|worked with)|none\b|"
    r"(?:wasn't|weren't|isn't|hasn't been|hadn't been)\s+(?:used|deployed|implemented|applied))",
)
INTENT = re.compile(
    r"\b(?:interest(?:ed)? in|keen on|aspir(?:e|ing) to|eager to|hope(?:d|s)? to|planning to|"
    r"plan(?:ned|s)? to|plans? (?:for|to)|want(?:ed|s)? to|would like to|intend(?:ed|s)? to|"
    r"will (?:learn|use|study)|yet to|goal (?:is )?to|proposal to|"
    r"(?:would|could|might) (?:have |like to )?(?:learn|use[ds]?|build|built|deploy\w*|implement\w*)|applied for|"
    r"consider(?:ed|ing) (?:using|learning))\b",
)
MANAGER = r"(?:direct |line |former |engineering |project |team |technical |senior )*(?:managers?|supervisors?)"
MANAGER_ACTION = re.compile(
    r"\b" + MANAGER + r"\s+(?:(?:who|that|has|had|was|were|been|personally|previously|also|first)\s+)*"
    + USE.pattern,
)
PASSIVE_MANAGER = re.compile(
    r"\b(?:used|built|written|developed|deployed|managed|maintained|implemented|configured|automated)"
    r"\s+(?:(?:largely|primarily|personally)\s+)?by\s+(?:(?:my|our|the|a|an)\s+)?" + MANAGER + r"\b",
)
OTHER_PERSON = re.compile(
    r"\b(?:teammates?|colleagues?|coworkers?|another developer|other developers|vendors?|"
    r"the instructor|a contractor|the team|staff|consultants?|other engineers|" + MANAGER + r")"
    r"\s+(?:who\s+|that\s+)?(?:personally\s+)?"
    r"(?:used|built|wrote|developed|deployed|managed|maintained|implemented|configured|automated)\b",
)
AMBIGUOUS_ACTOR = re.compile(r"\b(?:we|(?:our|a) team(?: that)?)\s+(?:used|built|developed|deployed|managed|implemented)\b")
ATTRIBUTED_ACTIVITY = re.compile(
    r"\b(?:team|developers?|engineers?|staff|colleagues?|" + MANAGER + r")"
    r"\s+(?:in\s+)?(?:using|building|developing|deploying|implementing|working with)\b",
)
HYPOTHETICAL = re.compile(r"\b(?:would|could|might)\s+(?:help|improve|enable|streamline|allow|be useful)\b")
LEARNING = re.compile(
    r"\b(?:practiced|familiar with|limited experience|course(?:work)?|bootcamp|tutorials?|"
    r"classroom|sandbox|training exercises?|trained (?:on|in|with)|introductory lab|worked through)\b",
)
PASSIVE = re.compile(
    r"\b(?:discussed|read about|researched|evaluated|observed|heard of|exposed to|"
    r"involved|looked into|presentation (?:about|on)|learning|overview of|watched|shadowed)\b",
)
REFERENCE_ONLY = re.compile(r"^\s+(?:documentation|proposals?|job postings?|vendors?|developers?|"
                            r"training materials?|newsletters?|(?:study|style) guides?)\b")
PRODUCTION = re.compile(r"\b(?:production|live customer|live service)\b")
PROFESSIONAL = re.compile(r"\b(?:professional(?:ly)?|commercial|client projects?|for (?:an |my |the )?employer)\b")
CERTIFICATION = re.compile(r"\b(?:certification|certified|credential)\b")
ADVANCED = re.compile(r"\b(?:advanced|expert(?:ise)?|deep expertise)\b")
BEFORE_TERM_DURATION = re.compile(r"^\s*(?:of\s+)?(?:(?:hands-on|professional)\s+)?(?:experience\s+)?(?:with\s+|in\s+|using\s+)?$")
AFTER_TERM_DURATION = re.compile(r"^\s*[:,–-]?\s*(?:experience\s+)?(?:(?:for|over|at least|more than)\s+)?$")
UPPER_BOUND = re.compile(r"\b(?:up to|less than|under|at most|almost|nearly)\s*$")
PRONOUN_DENIAL = re.compile(
    r"\b(?:never|not|haven't|hasn't|didn't|don't)\s+(?:actually\s+|ever\s+)?"
    r"(?:use[ds]?|worked with|deploy(?:ed)?|implement(?:ed)?)\s+(?:it|them|this (?:tool|language|framework))\b",
)
NON_SCOPE_WORDS = frozenset("""
    a about advanced an and applied are as at basic be building built by candidate can commercial
    competent configure configured comfortable concrete demonstrated design designed developing develop
    developed deploying deploy deployment deploying desired engineer essential example experience expertise
    familiarity familiar for from good had handling hands have having implementation implement implementing
    in include is it job knowledge least level looking maintain maintaining minimum more must necessary need of
    on or over plus practical preferred prior production professional proficiency proficient proven providing
    qualifications relevant require required requirement seeks skills solid strong support the than that
    this to up use used using we who will with work worked working writing write wrote certified credential
    certification nice years year yrs yr months month
""".split())


@dataclass(frozen=True)
class Context:
    page: int
    text: str
    normalized: str
    followup_denial: str | None = None
    attributed_to_manager: bool = False


def build_contexts(pages: tuple[CVPage, ...]) -> tuple[Context, ...]:
    contexts = []
    for page in pages:
        for line in _logical_lines(page.text):
            clauses = [clause.strip() for clause in CLAUSE_BREAK.split(line) if clause.strip()]
            boundaries = [separator.group().strip().lower() for separator in CLAUSE_BREAK.finditer(line)]
            # A coordinated verb without its own subject shares the previous actor.
            manager_actors = [bool(MANAGER_ACTION.search(_normalize(clause)) or PASSIVE_MANAGER.search(_normalize(clause)))
                              for clause in clauses]
            if len(boundaries) == len(clauses) - 1:
                for index, boundary in enumerate(boundaries):
                    following = _normalize(clauses[index + 1])
                    if boundary.strip(" ,") in {"and", "then"} and not re.match(r"^i\b", following):
                        if manager_actors[index]:
                            manager_actors[index + 1] = True
                        if PASSIVE_MANAGER.search(following):
                            manager_actors[index] = True
            for index, clause in enumerate(clauses):
                following = clauses[index + 1] if index + 1 < len(clauses) else ""
                denial = following if PRONOUN_DENIAL.search(_normalize(following)) else None
                contexts.append(Context(page.number, clause, _normalize(clause), denial, manager_actors[index]))
    return tuple(contexts)


def build_job_contexts(description: str) -> tuple[str, ...]:
    return tuple(
        _normalize(item)
        for line in _logical_lines(description)
        for clause in CLAUSE_BREAK.split(line)
        for item in re.split(r",(?!\d)|\s+\b(?:and|or)\b\s+", clause, flags=re.IGNORECASE)
        if item.strip()
    )


def assess_evidence(
    requirement: Requirement, contexts: tuple[Context, ...], job_contexts: tuple[str, ...],
) -> SkillFinding:
    skill = _normalize(requirement.skill)
    term = SKILL_SUFFIX.sub("", SKILL_PREFIX.sub("", skill)).strip() or skill
    if tool := TOOL_FOR_TASK.match(term):
        term = tool[1]
    else:
        term = re.split(r"\s+(?:for|to)\s+", term, maxsplit=1)[0]
    names = next((group for group in ALIASES if term in group), (term,))
    pattern = re.compile(r"(?<![\w+#])(?:" + "|".join(map(re.escape, names)) + r")(?![\w+#])")
    job = _normalize(requirement.job_quote)
    citation = re.compile(r"(?<!\w)" + re.escape(job) + r"(?!\w)")
    surrounding = {context for context in job_contexts if citation.search(context)}
    if len(surrounding) == 1:
        job = surrounding.pop()
    duration = _job_duration(job, skill, pattern)
    scope = _scope_terms(pattern.sub(" ", job))
    choices: dict[SkillStatus, SkillFinding] = {}
    explicitly_denied: SkillFinding | None = None
    for context in contexts:
        for mention in pattern.finditer(context.normalized):
            if mention[0] in CASE_SENSITIVE_NAMES:
                original_case = _normalized_case(context.text)[mention.start():mention.end()]
                if original_case.islower():
                    continue
            if context.attributed_to_manager:
                status, reason = SkillStatus.MISSING, "The activity is attributed to a manager or supervisor."
            else:
                status, reason = _classify(context.normalized, mention, job, duration, scope)
            finding = SkillFinding(requirement, status, reason, _context_quote(context, mention.start()))
            if context.followup_denial and status in {SkillStatus.DEMONSTRATED, SkillStatus.PARTIAL}:
                followup = _normalize(context.followup_denial)
                if not PRODUCTION.search(followup) or PRODUCTION.search(job):
                    following = CVEvidence(page=context.page, quote=context.followup_denial[:500])
                    finding = SkillFinding(
                        requirement, SkillStatus.UNCERTAIN, "A following clause appears to deny this experience.",
                        finding.evidence, following,
                    )
                    status = finding.status
            choices.setdefault(status, finding)
            if reason == DENIED:
                explicitly_denied = finding

    demonstrated = choices.get(SkillStatus.DEMONSTRATED)
    partial = choices.get(SkillStatus.PARTIAL)
    positive = demonstrated or partial
    if explicitly_denied and positive:
        return SkillFinding(
            requirement, SkillStatus.UNCERTAIN, "The CV contains both positive and negative statements about this skill.",
            explicitly_denied.evidence, positive.evidence,
        )
    return demonstrated or partial or choices.get(SkillStatus.UNCERTAIN) or choices.get(SkillStatus.MISSING) or SkillFinding(
        requirement, SkillStatus.MISSING, "No relevant CV text was found for this requirement.",
    )


DENIED = "This CV context explicitly denies use or experience."


def _classify(
    clause: str, mention: re.Match[str], job: str, required_months: float | None, scope: set[str],
) -> tuple[SkillStatus, str]:
    before, after = clause[:mention.start()], clause[mention.end():]
    if NEGATED_BEFORE.search(before.replace("not only", "")) or NEGATED_AFTER.match(after):
        if re.search(r"\b(?:trained|studied|production)\b", clause) and not re.search(r"\b(?:used|worked with)\b", clause):
            return SkillStatus.MISSING, "The CV denies a specific kind of experience in this context."
        return SkillStatus.MISSING, DENIED
    hypothetical = HYPOTHETICAL.search(clause)
    earlier_activity = USE.search(clause[:hypothetical.start()]) if hypothetical else None
    if INTENT.search(clause) or (hypothetical and (earlier_activity is None or earlier_activity[0] == "using")):
        return SkillStatus.MISSING, "This CV context describes an intention or interest."
    if OTHER_PERSON.search(clause):
        return SkillStatus.MISSING, "The activity is attributed to someone else."
    if AMBIGUOUS_ACTOR.search(clause) or ATTRIBUTED_ACTIVITY.search(clause):
        return SkillStatus.UNCERTAIN, "The CV describes team activity without identifying the applicant’s contribution."
    if REFERENCE_ONLY.match(after) or re.search(r"\b(?:about|regarding)\s*$", before):
        return SkillStatus.UNCERTAIN, "The CV references the skill without showing it in use."
    if LEARNING.search(clause):
        return SkillStatus.PARTIAL, "The CV describes training, practice, or familiarity."
    if PASSIVE.search(clause):
        return SkillStatus.UNCERTAIN, "The CV mentions the skill, but the applicant’s use is unclear."

    duration = _duration_near_term(clause, (mention.start(), mention.end()))
    credential = CERTIFICATION.search(clause) and re.search(r"\b(?:earned|held|holds|passed|certified)\b", clause)
    if not (USE.search(clause) or duration or credential):
        return SkillStatus.UNCERTAIN, "The CV mentions the skill without a clear example of use."
    if required_months is not None and (duration is None or duration < required_months):
        return SkillStatus.PARTIAL, "The CV shows relevant experience. The requested duration remains unverified."
    for qualifier, label in (
        (PRODUCTION, "production experience"), (PROFESSIONAL, "professional experience"),
        (CERTIFICATION, "a certification"), (ADVANCED, "the requested proficiency"),
    ):
        if qualifier.search(job) and not _supports_qualifier(qualifier, clause, credential is not None):
            return SkillStatus.PARTIAL, f"The CV shows related experience. This requirement also calls for {label}."
    if scope - _scope_terms(clause):
        return SkillStatus.PARTIAL, "The CV shows the core skill without enough context for the specific job requirement."
    return SkillStatus.DEMONSTRATED, "The CV provides a concrete example or an explicit experience claim."


def _supports_qualifier(qualifier: re.Pattern[str], clause: str, credential: bool) -> bool:
    if qualifier is CERTIFICATION:
        return credential and not re.search(r"\b(?:expired|lapsed|pending|in progress)\b", clause)
    marker = qualifier.search(clause)
    if marker is None:
        return False
    return not re.search(r"\b(?:no|not|never|without|outside)\s+(?:in\s+|any\s+)?$", clause[:marker.start()])


def _job_duration(job: str, skill: str, pattern: re.Pattern[str]) -> float | None:
    for mention in pattern.finditer(job):
        if (duration := _duration_near_term(job, (mention.start(), mention.end()))) is not None:
            return duration
    duration = DURATION.search(skill) or DURATION.search(job)
    return _months(duration) if duration else None


def _duration_near_term(text: str, span: tuple[int, int]) -> float | None:
    durations = []
    for duration in DURATION.finditer(text):
        if UPPER_BOUND.search(text[:duration.start()]):
            continue
        before = duration.end() <= span[0] and BEFORE_TERM_DURATION.fullmatch(text[duration.end():span[0]])
        after = duration.start() >= span[1] and AFTER_TERM_DURATION.fullmatch(text[span[1]:duration.start()])
        if before or after:
            durations.append(_months(duration))
    return max(durations, default=None)


def _months(duration: re.Match[str]) -> float:
    number = duration["number"]
    value = NUMBER_WORDS[number] if number in NUMBER_WORDS else float(number)
    return value * (12 if duration["unit"].startswith(("year", "yr")) else 1)


def _scope_terms(text: str) -> set[str]:
    words = re.findall(r"\b[^\W\d_]+\b", DURATION.sub(" ", text))
    return {word.removesuffix("s") if len(word) > 3 and not word.endswith("ss") else word
            for word in words if word not in NON_SCOPE_WORDS}


def _logical_lines(text: str) -> Iterator[str]:
    pending = ""
    for line in text.splitlines():
        line = line.strip()
        if pending and _continues(pending, line):
            pending += " " + line
        else:
            if pending:
                yield pending
            pending = line
    if pending:
        yield pending


def _continues(previous: str, line: str) -> bool:
    if not line or previous.endswith((".", "!", "?", ";", ":")) or re.match(r"^[-*•]|^\d+[.)]\s", line):
        return False
    return line[0].islower() or bool(re.search(r"\b(?:with|in|using|of|for|and|to|never|not|no)\s*$", previous, re.I))


def _normalize(text: str) -> str:
    return _normalized_case(text).casefold()


def _normalized_case(text: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", text).replace("’", "'").split())


def _context_quote(context: Context, mention_start: int) -> CVEvidence:
    text = " ".join(context.text.split())
    start = min(max(0, mention_start - 150), max(0, len(text) - 500))
    return CVEvidence(page=context.page, quote=text[start:start + 500].strip())
