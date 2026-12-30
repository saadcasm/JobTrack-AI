from pathlib import Path

import pymupdf
import pytest
from streamlit.testing.v1 import AppTest
from streamlit.testing.v1.element_tree import Button

from jobtrack.matching.pdf import CVPage
from jobtrack.matching.providers import MockProvider
from jobtrack.matching.schemas import Assessment
from jobtrack.repository import ApplicationRepository


APP_PATH = Path(__file__).resolve().parents[1] / "app.py"
DESCRIPTION = "Required: Python and Docker\nPreferred: SQL"


def _button(app: AppTest, label: str) -> Button:
    return next(widget for widget in app.button if widget.label == label)


def _cv_pdf(text: str = "Built Python services with SQL.") -> bytes:
    with pymupdf.open() as pdf:
        pdf.new_page().insert_text((50, 50), text)
        return pdf.tobytes()


def test_save_upload_match_and_reset_results(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    db_path = tmp_path / "app.sqlite3"
    monkeypatch.setenv("JOBTRACK_DB_PATH", str(db_path))
    monkeypatch.setenv("JOBTRACK_LLM_PROVIDER", "mock")
    app = AppTest.from_file(str(APP_PATH), default_timeout=20).run()
    _button(app, "Save job description").click().run()
    assert any("Paste a job description" in error.value for error in app.error)
    editor = next(widget for widget in app.text_area if widget.label == "Job description")
    editor.set_value(DESCRIPTION)
    _button(app, "Save job description").click().run()
    assert not app.exception
    repository = ApplicationRepository(db_path)
    description, = repository.list_job_descriptions()
    assert description.text == DESCRIPTION
    assert app.selectbox(key="match_description").value == description.id

    uploader = app.file_uploader(key="matcher_cv")
    uploader.upload("malformed.pdf", b"not a PDF", "application/pdf").run()
    assert any("Could not read the PDF" in error.value for error in app.error)
    app.file_uploader(key="matcher_cv").upload("sample.pdf", _cv_pdf(), "application/pdf").run()
    _button(app, "Analyze match").click().run()
    assert not app.exception
    assert next(item for item in app.metric if item.label == "Compatibility score").value == "60%"
    assert any("CV context · page 1" in caption.value for caption in app.caption)
    assert [item.value for item in app.subheader if " (" in item.value] == [
        "Demonstrated (2)", "Partial (0)", "Missing (1)", "Uncertain (0)",
    ]
    assert any("Hiring outcomes depend on factors outside this score" in caption.value for caption in app.caption)
    assert any("For Docker, add a specific example if you have one" in item.value for item in app.text)

    app.file_uploader(key="matcher_cv").clear().run()
    assert not any(item.label == "Compatibility score" for item in app.metric)
    assert repository.list_job_descriptions() == [description]


def test_external_consent_is_required_again_for_each_analysis(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    db_path = tmp_path / "app.sqlite3"
    monkeypatch.setenv("JOBTRACK_DB_PATH", str(db_path))
    repository = ApplicationRepository(db_path)
    repository.initialize()
    description_id = repository.save_job_description(DESCRIPTION)
    requests: list[tuple[tuple[CVPage, ...], str]] = []

    class ExternalMock:
        label = "External consent test"
        external_destination = "ai.example.test"

        def assess(self, pages: tuple[CVPage, ...], job_description: str) -> Assessment:
            requests.append((pages, job_description))
            return MockProvider().assess(pages, job_description)

    monkeypatch.setattr("jobtrack.matching.view.configured_provider", ExternalMock)
    app = AppTest.from_file(str(APP_PATH), default_timeout=20).run()
    app.selectbox(key="match_description").set_value(description_id).run()
    app.file_uploader(key="matcher_cv").upload("sample.pdf", _cv_pdf(), "application/pdf").run()
    assert "ai.example.test" in app.checkbox[0].label
    _button(app, "Analyze match").click().run()
    assert not requests
    assert any("Confirm that you want to send" in error.value for error in app.error)

    app.checkbox[0].check()
    _button(app, "Analyze match").click().run()
    assert requests == [((CVPage(1, "Built Python services with SQL."),), DESCRIPTION)]
    assert not app.checkbox[0].value
    assert next(item for item in app.metric if item.label == "Compatibility score").value == "60%"

    _button(app, "Analyze match").click().run()
    assert not app.exception
    assert len(requests) == 1
    assert any("Confirm that you want to send" in error.value for error in app.error)
