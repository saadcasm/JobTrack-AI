"""Streamlit entry point for the local job application tracker."""

import logging
import os
import sqlite3
from datetime import date
from pathlib import Path
from typing import Literal

import streamlit as st

from jobtrack.models import Application, ApplicationDetails, Status, ValidationError
from jobtrack.repository import ApplicationNotFound, ApplicationRepository


LOGGER = logging.getLogger(__name__)
DEFAULT_DATABASE = Path(__file__).resolve().parent / "data" / "jobtrack.sqlite3"


def show_dashboard(counts: dict[Status, int]) -> None:
    st.header("Overview")
    total, active, offers, closed = st.columns(4)
    total.metric("Total tracked", sum(counts.values()), border=True)
    active.metric(
        "In progress", counts[Status.APPLIED] + counts[Status.INTERVIEWING],
        help="Applied and interviewing", border=True,
    )
    offers.metric("Offers", counts[Status.OFFER], border=True)
    closed.metric(
        "Closed", counts[Status.REJECTED] + counts[Status.WITHDRAWN],
        help="Rejected and withdrawn", border=True,
    )


def application_form(
    key: str, submit_label: str, details: ApplicationDetails
) -> ApplicationDetails | None:
    version = st.session_state.get("form_version", 0)
    with st.form(f"{key}_{version}"):
        left, right = st.columns(2)
        company = left.text_input("Company", value=details.company)
        title = right.text_input("Job title", value=details.title)
        location = left.text_input("Location", value=details.location)
        salary = right.text_input("Salary", value=details.salary, placeholder="e.g. $90,000–$110,000")
        application_date = left.date_input(
            "Application date", value=details.application_date, min_value=date.min, max_value=date.max,
        )
        statuses = list(Status)
        status = right.selectbox("Status", statuses, index=statuses.index(details.status))
        url = st.text_input("Application URL", value=details.url, placeholder="https://")
        st.caption("Company and job title are required.")
        submitted = st.form_submit_button(submit_label, type="primary")

    if not submitted:
        return None
    return ApplicationDetails(company, title, location, salary, url, application_date, status)


def show_table(applications: list[Application]) -> None:
    rows = [
        {
            "Company": details.company,
            "Job title": details.title,
            "Status": details.status.value,
            "Location": details.location,
            "Salary": details.salary,
            "Application date": details.application_date.isoformat() if details.application_date else "",
            "Application URL": details.url or None,
        }
        for details in (application.details for application in applications)
    ]
    st.dataframe(
        rows,
        hide_index=True,
        width="stretch",
        column_config={"Application URL": st.column_config.LinkColumn(display_text="Open listing")},
    )


def show_editor(repository: ApplicationRepository, applications: list[Application]) -> None:
    by_id = {application.id: application for application in applications}
    labels = {
        application.id: f"{application.details.company} · {application.details.title} (#{application.id})"
        for application in applications
    }
    selected_id = st.selectbox(
        "Manage an application", list(by_id), index=None, format_func=labels.__getitem__,
        placeholder="Select an application to edit or delete", key="manage_application",
    )
    if selected_id is None or selected_id not in by_id:
        return

    application = by_id[selected_id]
    details = application_form(f"edit_{application.id}", "Save changes", application.details)
    if details is not None:
        try:
            repository.update(application.id, details)
        except ValidationError as exc:
            st.error(str(exc))
        except ApplicationNotFound:
            refresh_with_message("This application has already been deleted.", "warning")
        except sqlite3.Error:
            LOGGER.exception("Could not update application %s", application.id)
            st.error("Could not save your changes. Try again.")
        else:
            refresh_with_message("Application updated.")

    with st.expander("Delete application"):
        with st.form(f"delete_{application.id}"):
            confirmed = st.checkbox("Permanently delete this application")
            delete_requested = st.form_submit_button("Delete application")
        if delete_requested:
            if not confirmed:
                st.warning("Check the confirmation box to delete this application.")
                return
            try:
                repository.delete(application.id)
            except ApplicationNotFound:
                refresh_with_message("This application has already been deleted.", "warning")
            except sqlite3.Error:
                LOGGER.exception("Could not delete application %s", application.id)
                st.error("Could not delete the application. Try again.")
            else:
                refresh_with_message("Application deleted.")


def refresh_with_message(message: str, level: Literal["success", "warning"] = "success") -> None:
    st.session_state["notice"] = (level, message)
    st.session_state["form_version"] = st.session_state.get("form_version", 0) + 1
    st.rerun()


def main() -> None:
    st.set_page_config(page_title="JobTrack AI", page_icon="📋", layout="wide")
    st.title("JobTrack AI")
    st.caption("Track your job search from saved roles to offers.")

    notice = st.session_state.pop("notice", None)
    if notice:
        level, message = notice
        if level == "success":
            st.success(message)
        else:
            st.warning(message)

    database_path = Path(os.environ.get("JOBTRACK_DB_PATH") or DEFAULT_DATABASE).expanduser()
    repository = ApplicationRepository(database_path)
    try:
        repository.initialize()
        counts = repository.status_counts()
    except (OSError, sqlite3.Error):
        LOGGER.exception("Could not open the application database")
        st.error("Could not open the database. Check that the database folder is writable and try again.")
        return

    show_dashboard(counts)
    st.header("Applications")
    with st.expander("Add application"):
        blank = ApplicationDetails("", "", "", "", "", None, Status.APPLIED)
        details = application_form("add", "Add application", blank)
        if details is not None:
            try:
                repository.add(details)
            except ValidationError as exc:
                st.error(str(exc))
            except sqlite3.Error:
                LOGGER.exception("Could not add application")
                st.error("Could not add the application. Try again.")
            else:
                refresh_with_message("Application added.")

    search_column, status_column = st.columns([3, 1])
    query = search_column.text_input("Search applications", placeholder="Company, job title, or location")
    status = status_column.selectbox(
        "Filter by status", [None, *Status], format_func=lambda value: value.value if value else "All statuses",
    )
    try:
        applications = repository.list(query, status)
    except sqlite3.Error:
        LOGGER.exception("Could not list applications")
        st.error("Could not load applications. Try again.")
        return

    if applications:
        show_table(applications)
        show_editor(repository, applications)
    elif query.strip() or status:
        st.info("No applications match your search and status filter.")
    else:
        st.info("No applications yet. Add a role to start tracking it.")


if __name__ == "__main__":
    main()
