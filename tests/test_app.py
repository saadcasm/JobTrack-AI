from datetime import date
from pathlib import Path

import pytest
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


def test_application_workflow(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    database = tmp_path / "jobtrack.sqlite3"
    monkeypatch.setenv("JOBTRACK_DB_PATH", str(database))
    app = AppTest.from_file(str(APP_PATH), default_timeout=20).run()
    assert not app.exception
    assert app.metric[0].value == "0"

    button(app, "Add application").click().run()
    assert "company and a job title" in app.error[0].value
    text_input(app, "Company").set_value("Northwind")
    text_input(app, "Job title").set_value("Data Analyst")
    text_input(app, "Application URL").set_value("https://example.com/job")
    app.date_input[0].set_value(date(2025, 5, 12))
    button(app, "Add application").click().run()
    assert not app.exception
    assert app.success[0].value == "Application added."
    assert app.metric[0].value == "1"
    assert len(app.dataframe) == 1
    assert text_input(app, "Company").value == ""
    application = ApplicationRepository(database).list()[0]
    assert application.details.application_date == date(2025, 5, 12)

    selectbox(app, "Filter by status").set_value(Status.OFFER).run()
    assert "No applications match" in app.info[0].value
    assert app.metric[0].value == "1"
    selectbox(app, "Filter by status").set_value(None).run()
    text_input(app, "Search applications").set_value("northwind").run()
    selectbox(app, "Manage an application").set_value(application.id).run()
    selectbox(app, "Status", index=1).set_value(Status.OFFER)
    button(app, "Save changes").click().run()
    assert not app.exception
    assert app.success[0].value == "Application updated."
    assert app.metric[2].value == "1"

    button(app, "Delete application").click().run()
    assert "confirmation box" in app.warning[0].value
    assert app.metric[0].value == "1"
    app.checkbox[0].check()
    button(app, "Delete application").click().run()
    assert not app.exception
    assert app.success[0].value == "Application deleted."
    assert app.metric[0].value == "0"
    assert ApplicationRepository(database).list() == []


def test_unavailable_database_shows_error(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("JOBTRACK_DB_PATH", str(tmp_path))
    app = AppTest.from_file(str(APP_PATH)).run()
    assert not app.exception
    assert "Could not open the database" in app.error[0].value
