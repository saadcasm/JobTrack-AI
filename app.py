"""Streamlit entry point for the local job application tracker."""

from datetime import date
from typing import Literal

import streamlit as st

from jobtrack.automation.view import show_automation_activity
from jobtrack.client import BackendClient, BackendError, configured_backend
from jobtrack.dashboard import show_dashboard
from jobtrack.matching.view import show_matcher
from jobtrack.models import Application, ApplicationDetails, Status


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


def show_editor(backend: BackendClient, applications: list[Application]) -> None:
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
            backend.save_application(details, application.id)
        except BackendError as exc:
            if exc.code == "application_not_found":
                refresh_with_message("This application has already been deleted.", "warning")
            if exc.code == "duplicate_application":
                st.warning(str(exc))
            else:
                st.error(str(exc))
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
                backend.delete_application(application.id)
            except BackendError as exc:
                if exc.code == "application_not_found":
                    refresh_with_message("This application has already been deleted.", "warning")
                st.error(str(exc))
            else:
                refresh_with_message("Application deleted.")


def refresh_with_message(message: str, level: Literal["success", "warning"] = "success") -> None:
    st.session_state["notice"] = (level, message)
    st.session_state["form_version"] = st.session_state.get("form_version", 0) + 1
    st.rerun()


def show_csv_tools(backend: BackendClient, *, demo: bool = False) -> None:
    with st.expander("Export CSV" if demo else "Import and export CSV", icon=":material/swap_vert:"):
        if not demo:
            st.caption("Import UTF-8 CSV files with company and title columns, or download all tracked applications.")
        st.download_button(
            "Export all applications", data=backend.export_applications,
            file_name="jobtrack-applications.csv", mime="text/csv", on_click="ignore", icon=":material/download:",
        )
        if demo:
            return
        upload_version = st.session_state.get("csv_upload_version", 0)
        upload = st.file_uploader("Upload applications CSV", type="csv", key=f"csv_upload_{upload_version}")
        if not st.button("Import applications", disabled=upload is None) or upload is None:
            return
        try:
            result = backend.import_applications(upload.getvalue())
        except BackendError as exc:
            st.error(str(exc))
        else:
            if not (result.added or result.skipped_duplicates):
                st.info("This CSV has no application rows.")
                return
            st.session_state["csv_upload_version"] = upload_version + 1
            applications = "application" if result.added == 1 else "applications"
            duplicates = "duplicate" if result.skipped_duplicates == 1 else "duplicates"
            refresh_with_message(f"Imported {result.added} {applications}. Skipped {result.skipped_duplicates} {duplicates}.")


def show_applications(backend: BackendClient, *, demo: bool = False) -> None:
    with st.expander("Add application", icon=":material/add_circle:"):
        blank = ApplicationDetails("", "", "", "", "", None, Status.APPLIED)
        details = application_form("add", "Add application", blank)
        if details is not None:
            try:
                backend.save_application(details)
            except BackendError as exc:
                if exc.code == "duplicate_application":
                    st.warning(str(exc))
                else:
                    st.error(str(exc))
            else:
                refresh_with_message("Application added.")

    show_csv_tools(backend, demo=demo)
    search_column, status_column = st.columns([3, 1])
    query = search_column.text_input("Search applications", placeholder="Company, job title, or location")
    status = status_column.selectbox(
        "Filter by status", [None, *Status], format_func=lambda value: value.value if value else "All statuses",
    )
    try:
        applications = backend.list_applications(query, status)
    except BackendError as exc:
        st.error(str(exc))
        return

    if applications:
        show_table(applications)
        show_editor(backend, applications)
    elif query.strip() or status:
        st.info("No applications match your search and status filter.")
    else:
        st.info("No applications yet. Add a role to start tracking it.")


def main(backend: BackendClient | None = None, *, sample_cv: bytes | None = None) -> None:
    st.set_page_config(page_title="JobTrack AI", page_icon="📋", layout="wide")
    st.title("JobTrack AI")
    st.caption("Track your job search from saved roles to offers.")
    if sample_cv is not None:
        st.info("Portfolio sandbox. Use fictional details only. Changes stay in this browser session. CV matching uses a local mock, and notifications are simulated.")

    notice = st.session_state.pop("notice", None)
    if notice:
        level, message = notice
        if level == "success":
            st.success(message)
        else:
            st.warning(message)

    try:
        backend = backend or configured_backend()
        statistics = backend.dashboard()
    except BackendError as exc:
        st.error(str(exc))
        return

    dashboard, applications, matcher = st.tabs(["Dashboard", "Applications", "CV match"], key="workspace_tab")
    with dashboard:
        show_dashboard(statistics.status_counts, {week.week_start: week.count for week in statistics.weekly_counts})
        show_automation_activity(backend)
    with applications:
        show_applications(backend, demo=sample_cv is not None)
    with matcher:
        show_matcher(backend, sample_cv=sample_cv)


if __name__ == "__main__":
    main()
