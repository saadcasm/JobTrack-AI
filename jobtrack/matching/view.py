"""Streamlit workspace for saved descriptions, CV previews, and matching."""

import sqlite3
from hashlib import sha256

import streamlit as st

from jobtrack.matching.pdf import MAX_PDF_MB, CVReadError, extract_cv
from jobtrack.matching.providers import ProviderError, configured_provider
from jobtrack.matching.schemas import MatchResult, SkillFinding, SkillStatus
from jobtrack.matching.service import SCORING_VERSION, ConsentRequired, match_cv
from jobtrack.models import MAX_JOB_DESCRIPTION_CHARS, JobDescription, ValidationError
from jobtrack.repository import ApplicationRepository, JobDescriptionNotFound


def _edit_description(repository: ApplicationRepository) -> JobDescription | None:
    descriptions = {item.id: item for item in repository.list_job_descriptions()}
    labels: dict[int | None, str] = {
        item.id: f"{item.text.splitlines()[0][:72]} (#{item.id})" for item in descriptions.values()
    }
    labels[None] = "New job description"
    if next_id := st.session_state.pop("match_select_next", None):
        st.session_state["match_description"] = next_id
    selected_id = st.selectbox(
        "Saved job descriptions", [None, *descriptions], format_func=labels.__getitem__, key="match_description",
    )
    description = descriptions.get(selected_id) if selected_id is not None else None
    with st.form(f"description_{selected_id}"):
        draft = st.text_area(
            "Job description", value=description.text if description else "",
            height=225, max_chars=MAX_JOB_DESCRIPTION_CHARS, placeholder="Paste the role and its requirements",
        )
        save = st.form_submit_button("Save job description")
    if save:
        try:
            saved_id = repository.save_job_description(draft, selected_id)
        except ValidationError as exc:
            st.error(str(exc))
        else:
            st.session_state["match_select_next"] = saved_id
            st.session_state["match_description_saved"] = True
            st.rerun()
    if st.session_state.pop("match_description_saved", False):
        st.success("Job description saved locally.")
    return description


def show_matcher(repository: ApplicationRepository) -> None:
    description_column, cv_column = st.columns(2)
    with description_column.container(border=True):
        st.subheader("Job description")
        st.caption("Save a description locally before analyzing it.")
        try:
            description = _edit_description(repository)
        except JobDescriptionNotFound:
            st.error("This job description is no longer available. Select another one or save a new one.")
            return
        except sqlite3.Error:
            st.error("Could not load or save job descriptions. Check the database and try again.")
            return

    with cv_column.container(border=True):
        st.subheader("CV")
        st.caption("Upload a PDF with selectable text. JobTrack keeps the CV and results in this session.")
        upload = st.file_uploader("Upload CV PDF", type="pdf", max_upload_size=MAX_PDF_MB, key="matcher_cv")
        if upload is None:
            _clear_result()
            return
        content = upload.getvalue()
        try:
            pages = extract_cv(content)
        except CVReadError as exc:
            _clear_result()
            st.error(str(exc))
            return
        with st.expander("Preview extracted CV text"):
            for page in pages:
                st.caption(f"Page {page.number}")
                st.text(page.text)

    if description is None:
        _clear_result()
        st.info("Save or select a job description to compare with this CV.")
        return
    try:
        provider = configured_provider()
    except ProviderError as exc:
        _clear_result()
        st.error(str(exc))
        return

    destination = provider.external_destination
    fingerprint = (
        SCORING_VERSION, sha256(content).hexdigest(), sha256(description.text.encode()).hexdigest(),
        provider.label, destination,
    )
    if st.session_state.get("match_input") != fingerprint:
        _clear_result()
        st.session_state["match_input"] = fingerprint
        _advance_form()

    revision = st.session_state.get("match_form_revision", 0)
    with st.form(f"analyze_cv_{revision}"):
        st.caption(provider.label)
        consent = False
        if destination:
            st.write("The provider receives the extracted CV text and the saved job description for this analysis.")
            consent = st.checkbox(f"I consent to send both texts to {destination} for this run.")
        analyze = st.form_submit_button("Analyze match", type="primary")
    if analyze:
        _clear_result()
        try:
            with st.spinner("Checking requirements and CV evidence…"):
                result = match_cv(provider, pages, description.text, external_consent=consent)
        except (ConsentRequired, ProviderError, ValidationError) as exc:
            st.session_state["match_error"] = str(exc)
        else:
            st.session_state["match_result"] = result
        _advance_form()
        st.rerun()

    if error := st.session_state.get("match_error"):
        st.error(error)
    if result := st.session_state.get("match_result"):
        _show_result(result)


def _clear_result() -> None:
    st.session_state.pop("match_result", None)
    st.session_state.pop("match_error", None)


def _advance_form() -> None:
    st.session_state["match_form_revision"] = st.session_state.get("match_form_revision", 0) + 1


def _show_result(result: MatchResult) -> None:
    if result.score is None:
        st.info("No specific requirements were identified. Try a description that includes qualifications.")
        return
    st.metric("Compatibility score", f"{result.score}%", border=True)
    st.caption(
        f"Earned {result.earned_points:g} of {result.total_weight} points. Required qualifications are worth 2 points "
        "and preferred qualifications are worth 1. Demonstrated earns full credit, partial earns half, "
        "and missing or uncertain earns zero."
    )
    st.caption(
        "The score measures evidence found in this CV for the extracted requirements. Wording, PDF extraction, "
        "and which requirements the provider identifies can affect it. Review the quotes and uncertain findings "
        "before using the score to guide CV edits. Hiring outcomes depend on factors outside this score."
    )
    for pair in ((SkillStatus.DEMONSTRATED, SkillStatus.PARTIAL), (SkillStatus.MISSING, SkillStatus.UNCERTAIN)):
        for column, status in zip(st.columns(2), pair):
            with column.container(border=True):
                findings = result.for_status(status)
                st.subheader(f"{status.value.capitalize()} ({len(findings)})")
                if not findings:
                    st.caption("No requirements in this category.")
                for finding in findings:
                    _show_finding(finding)

    st.subheader("Recommended improvements")
    for finding in result.for_status(SkillStatus.DEMONSTRATED)[:2]:
        if evidence := finding.evidence:
            st.text(f"Bring your existing {finding.requirement.skill} evidence from page {evidence.page} closer to the top of your CV.")
    gaps = sorted(
        (finding for finding in result.findings if finding.status != SkillStatus.DEMONSTRATED),
        key=lambda finding: finding.requirement.priority != "required",
    )
    for item in gaps[:3]:
        st.text(f"For {item.requirement.skill}, add a specific example if you have one. Otherwise, make it a learning goal.")


def _show_finding(finding: SkillFinding) -> None:
    requirement = finding.requirement
    st.text(f"{requirement.skill} · {requirement.priority.capitalize()}")
    st.caption(finding.explanation)
    st.caption("Job description evidence")
    st.text(requirement.job_quote)
    if evidence := finding.evidence:
        st.caption(f"CV context · page {evidence.page}")
        st.text(evidence.quote)
    if evidence := finding.conflicting_evidence:
        st.caption(f"Conflicting CV context · page {evidence.page}")
        st.text(evidence.quote)
