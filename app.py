"""Streamlit entry point for the local job application tracker."""

import logging
import os
import sqlite3
from datetime import date
from pathlib import Path
from typing import Literal

import streamlit as st

from jobtrack.csv_io import CSVImportError, export_csv, parse_csv
from jobtrack.dashboard import show_dashboard
from jobtrack.matching.view import show_matcher
from jobtrack.migrations import UnsupportedSchema
from jobtrack.models import Application, ApplicationDetails, Status, ValidationError
from jobtrack.repository import ApplicationNotFound, ApplicationRepository, DuplicateApplication


LOGGER = logging.getLogger(__name__)
DEFAULT_DATABASE = Path(__file__).resolve().parent / "data" / "jobtrack.sqlite3"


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
        statuses = list(Status)
        status = left.selectbox("Status", statuses, index=statuses.index(details.status))
        date_column, deadline_column, follow_up_column = st.columns(3)
        application_date = date_column.date_input(
            "Application date", value=details.application_date, min_value=date.min, max_value=date.max,
        )
        deadline = deadline_column.date_input(
            "Deadline", value=details.deadline, min_value=date.min, max_value=date.max,
        )
        follow_up = follow_up_column.date_input(
            "Follow-up date", value=details.follow_up_date, min_value=date.min, max_value=date.max,
        )
        url = st.text_input("Application URL", value=details.url, placeholder="https://")
        notes = st.text_area("Personal notes", value=details.notes, placeholder="Contacts, next steps, or interview notes")
        st.caption("Company and job title are required.")
        submitted = st.form_submit_button(submit_label, type="primary")

    if not submitted:
        return None
    return ApplicationDetails(
        company, title, location, salary, url, application_date, status,
        deadline=deadline, notes=notes, follow_up_date=follow_up,
    )


def show_table(applications: list[Application]) -> None:
    rows = [
        {
            "Company": details.company,
            "Job title": details.title,
            "Status": details.status.value,
            "Location": details.location,
            "Salary": details.salary,
            "Application date": details.application_date,
            "Deadline": details.deadline,
            "Follow-up date": details.follow_up_date,
            "Application URL": details.url or None,
        }
        for details in (application.details for application in applications)
    ]
    st.dataframe(
        rows,
        hide_index=True,
        width="stretch",
        column_config={
            "Application date": st.column_config.DateColumn(format="MMM D, YYYY"),
            "Deadline": st.column_config.DateColumn(format="MMM D, YYYY"),
            "Follow-up date": st.column_config.DateColumn(format="MMM D, YYYY"),
            "Application URL": st.column_config.LinkColumn(display_text="Open listing"),
        },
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
        except DuplicateApplication as exc:
            st.warning(str(exc))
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


def show_csv_tools(repository: ApplicationRepository) -> None:
    with st.expander("Import and export CSV", icon=":material/swap_vert:"):
        st.caption("Import UTF-8 CSV files with company and title columns, or download all tracked applications.")
        st.download_button(
            "Export all applications", data=lambda: export_csv(item.details for item in repository.list()),
            file_name="jobtrack-applications.csv", mime="text/csv", on_click="ignore", icon=":material/download:",
        )
        upload_version = st.session_state.get("csv_upload_version", 0)
        upload = st.file_uploader("Upload applications CSV", type="csv", key=f"csv_upload_{upload_version}")
        if not st.button("Import applications", disabled=upload is None) or upload is None:
            return
        try:
            records = parse_csv(upload.getvalue())
            if not records:
                st.info("This CSV has no application rows.")
                return
            result = repository.import_applications(records)
        except CSVImportError as exc:
            st.error(str(exc))
        except sqlite3.Error:
            LOGGER.exception("Could not import applications")
            st.error("Could not import applications. Try again.")
        else:
            st.session_state["csv_upload_version"] = upload_version + 1
            applications = "application" if result.added == 1 else "applications"
            duplicates = "duplicate" if result.skipped_duplicates == 1 else "duplicates"
            refresh_with_message(f"Imported {result.added} {applications}. Skipped {result.skipped_duplicates} {duplicates}.")


def show_applications(repository: ApplicationRepository) -> None:
    with st.expander("Add application", icon=":material/add_circle:"):
        blank = ApplicationDetails("", "", "", "", "", None, Status.APPLIED)
        details = application_form("add", "Add application", blank)
        if details is not None:
            try:
                repository.add(details)
            except ValidationError as exc:
                st.error(str(exc))
            except DuplicateApplication as exc:
                st.warning(str(exc))
            except sqlite3.Error:
                LOGGER.exception("Could not add application")
                st.error("Could not add the application. Try again.")
            else:
                refresh_with_message("Application added.")

    show_csv_tools(repository)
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
        weekly = repository.weekly_counts(date.today())
    except UnsupportedSchema:
        st.error("This database requires a newer release of JobTrack AI.")
        return
    except (OSError, sqlite3.Error):
        LOGGER.exception("Could not open the application database")
        st.error("Could not open the database. Check that the database folder is writable and try again.")
        return

    dashboard, applications, matcher = st.tabs(["Dashboard", "Applications", "CV match"], key="workspace_tab")
    with dashboard:
        show_dashboard(counts, weekly)
    with applications:
        show_applications(repository)
    with matcher:
        show_matcher(repository)


if __name__ == "__main__":
    main()
