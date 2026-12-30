from collections.abc import Callable
from datetime import date
from pathlib import Path

from fastapi.testclient import TestClient
from pyarrow import ipc
from streamlit.testing.v1 import AppTest
from streamlit.testing.v1.element_tree import Button, Selectbox, TextInput

from jobtrack.models import Status
from jobtrack.repository import ApplicationRepository


APP_PATH = Path(__file__).resolve().parents[1] / "app.py"


def button(app: AppTest, label: str) -> Button:
    return next(widget for widget in app.button if widget.label == label)


def text_input(app: AppTest, label: str, index: int = 0) -> TextInput:
    return [widget for widget in app.text_input if widget.label == label][index]


def selectbox(app: AppTest, label: str, index: int = 0) -> Selectbox:
    return [widget for widget in app.selectbox if widget.label == label][index]


def test_application_workflow(tmp_path: Path, bind_backend: Callable[..., TestClient]) -> None:
    database = tmp_path / "jobtrack.sqlite3"
    bind_backend(database)
    app = AppTest.from_file(str(APP_PATH), default_timeout=20).run()
    assert not app.exception
    assert app.metric[0].value == "0"
    assert [tab.label for tab in app.tabs] == ["Dashboard", "Applications", "CV match"]

    button(app, "Add application").click().run()
    assert "company and a job title" in app.error[0].value
    text_input(app, "Company").set_value("Northwind")
    text_input(app, "Job title").set_value("Data Analyst")
    text_input(app, "Application URL").set_value("https://example.com/job")
    app.date_input[0].set_value(date(2025, 5, 12))
    app.date_input[1].set_value(date(2025, 5, 20))
    app.date_input[2].set_value(date(2025, 5, 22))
    app.text_area[0].set_value("Contact the hiring manager.\nPrepare a portfolio link.")
    button(app, "Add application").click().run()
    assert not app.exception
    assert app.success[0].value == "Application added."
    assert app.metric[0].value == "1"
    assert len(app.dataframe) == 1
    assert text_input(app, "Company").value == ""
    application = ApplicationRepository(database).list()[0]
    assert application.details.application_date == date(2025, 5, 12)
    assert application.details.deadline == date(2025, 5, 20)
    assert application.details.follow_up_date == date(2025, 5, 22)
    assert application.details.notes == "Contact the hiring manager.\nPrepare a portfolio link."

    text_input(app, "Company").set_value("Northwind")
    text_input(app, "Job title").set_value("Data Analyst")
    button(app, "Add application").click().run()
    assert "already track" in app.warning[0].value
    assert app.metric[0].value == "1"

    selectbox(app, "Filter by status").set_value(Status.OFFER).run()
    assert "No applications match" in app.info[0].value
    assert app.metric[0].value == "1"
    selectbox(app, "Filter by status").set_value(None).run()
    text_input(app, "Search applications").set_value("northwind").run()
    selectbox(app, "Manage an application").set_value(application.id).run()
    selectbox(app, "Status", index=1).set_value(Status.OFFER)
    assert app.text_area[1].value == application.details.notes
    app.text_area[1].set_value("Review offer by Friday.")
    app.date_input[4].set_value(None)
    app.date_input[5].set_value(date(2025, 5, 23))
    button(app, "Save changes").click().run()
    assert not app.exception
    assert app.success[0].value == "Application updated."
    assert app.metric[2].value == "1"
    updated = ApplicationRepository(database).list()[0].details
    assert updated.deadline is None
    assert updated.follow_up_date == date(2025, 5, 23)
    assert updated.notes == "Review offer by Friday."

    button(app, "Delete application").click().run()
    assert "confirmation box" in app.warning[0].value
    assert app.metric[0].value == "1"
    app.checkbox[0].check()
    button(app, "Delete application").click().run()
    assert not app.exception
    assert app.success[0].value == "Application deleted."
    assert app.metric[0].value == "0"
    assert ApplicationRepository(database).list() == []


def test_unavailable_database_shows_error(tmp_path: Path, bind_backend: Callable[..., TestClient]) -> None:
    bind_backend(tmp_path)
    app = AppTest.from_file(str(APP_PATH)).run()
    assert not app.exception
    assert "Could not open the database" in app.error[0].value


def test_import_updates_charts_and_invalid_upload_keeps_data(tmp_path: Path, bind_backend: Callable[..., TestClient]) -> None:
    database = tmp_path / "jobtrack.sqlite3"
    bind_backend(database)
    app = AppTest.from_file(str(APP_PATH), default_timeout=20).run()
    assert app.download_button[0].proto.label == "Export all applications"
    today = date.today().isoformat()
    upload = (
        "company,title,application_date,status\n"
        f"Acme,Engineer,{today},Applied\n"
        f"Acme,Engineer,{today},Offer\n"
        "Northwind,Analyst,,Saved\n"
    ).encode()
    uploader = app.file_uploader(key="csv_upload_0")
    uploader.upload("applications.csv", upload, "text/csv").run()
    button(app, "Import applications").click().run()
    assert not app.exception
    assert app.success[0].value == "Imported 2 applications. Skipped 1 duplicate."
    assert app.metric[4].value == "1"
    assert app.file_uploader(key="csv_upload_1").value is None

    charts = app.get("vega_lite_chart")
    status_rows, weekly_rows = [ipc.open_stream(chart.proto.data.data).read_all().to_pylist() for chart in charts]
    assert {row["Status"] for row in status_rows} == set(Status)
    assert {row["Status"]: row["Applications"] for row in status_rows if row["Applications"]} == {
        "Saved": 1,
        "Applied": 1,
    }
    assert [row["Applications"] for row in weekly_rows] == [0] * 7 + [1]

    invalid = b"company,title,deadline\nBeta,Engineer,\nOther,Engineer,not-a-date\n"
    app.file_uploader(key="csv_upload_1").upload("invalid.csv", invalid, "text/csv").run()
    button(app, "Import applications").click().run()
    assert "Line 3" in app.error[0].value
    assert len(ApplicationRepository(database).list()) == 2


def test_dashboard_displays_workflow_history_from_the_api(tmp_path: Path, bind_backend: Callable[..., TestClient]) -> None:
    api = bind_backend(tmp_path / "automation.sqlite3")
    api.post("/api/v1/automation/webhooks/applications", json={
        "source": "mock-board", "event_id": "dashboard-test", "application": {"company": "Example", "title": "Engineer"},
    }).raise_for_status()
    app = AppTest.from_file(str(APP_PATH), default_timeout=20).run()
    assert not app.exception
    assert any(item.value == "Automation activity" for item in app.subheader)
    assert app.dataframe[0].value.iloc[0]["Event"] == "mock-board:dashboard-test"
    assert app.dataframe[0].value.iloc[0]["State"] == "Succeeded"
