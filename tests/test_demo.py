import json
from collections.abc import Callable
from datetime import date
from pathlib import Path
from urllib.parse import urlsplit

import pytest
from fastapi.testclient import TestClient

from demo.prepare import COMPOSE_API, NATIVE_API, ROOT, SECRET_NAMES, prepare_secrets, prepare_workflows
from demo.seed import demo_applications
from jobtrack.api.security import APISecurity, KEY_PATTERN
from jobtrack.client import BackendClient, BackendError, configured_backend
from jobtrack.csv_io import export_csv
from jobtrack.models import Status
from jobtrack.secrets import SecretFileError


def test_demo_keys_are_distinct_and_persistent(tmp_path: Path) -> None:
    directory = tmp_path / "keys"
    prepare_secrets(directory)
    keys = [(directory / name).read_text() for name in SECRET_NAMES]
    assert len(set(keys)) == len(SECRET_NAMES)
    assert all(KEY_PATTERN.fullmatch(key) for key in keys)
    prepare_secrets(directory)
    assert [(directory / name).read_text() for name in SECRET_NAMES] == keys


def test_mounted_secrets_override_environment_and_missing_files_fail_closed(tmp_path: Path) -> None:
    directory = tmp_path / "keys"
    prepare_secrets(directory)
    variables = {
        "JOBTRACK_API_KEY": "unused" * 10,
        "JOBTRACK_API_KEY_FILE": str(directory / "api_key"),
        "JOBTRACK_AUTOMATION_API_KEY_FILE": str(directory / "automation_key"),
        "JOBTRACK_ALLOWED_HOSTS": "backend",
    }
    settings = APISecurity.from_environment(variables)
    settings.check_configuration()
    assert settings.api_key == (directory / "api_key").read_text()
    assert settings.automation_key == (directory / "automation_key").read_text()
    assert "backend" in settings.allowed_hosts
    variables["JOBTRACK_API_KEY_FILE"] = str(directory / "missing")
    with pytest.raises(SecretFileError, match="JOBTRACK_API_KEY_FILE"):
        APISecurity.from_environment(variables)


def test_frontend_accepts_only_the_explicit_internal_host(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    directory = tmp_path / "keys"
    prepare_secrets(directory)
    monkeypatch.setenv("JOBTRACK_API_KEY", "")
    monkeypatch.setenv("JOBTRACK_API_KEY_FILE", str(directory / "api_key"))
    monkeypatch.setenv("JOBTRACK_API_URL", "http://backend:8000")
    monkeypatch.setenv("JOBTRACK_API_INTERNAL_HOST", "backend")
    assert configured_backend().base_url == "http://backend:8000"
    monkeypatch.delenv("JOBTRACK_API_INTERNAL_HOST")
    with pytest.raises(BackendError, match="local API address"):
        configured_backend()
    monkeypatch.setenv("JOBTRACK_API_INTERNAL_HOST", "backend")
    monkeypatch.setenv("JOBTRACK_API_URL", "http://backend.example:8000")
    with pytest.raises(BackendError, match="local API address"):
        configured_backend()


def test_container_workflows_only_change_the_backend_destination(tmp_path: Path) -> None:
    source = ROOT / "n8n" / "workflows"
    prepare_workflows(source, tmp_path)
    assert {path.name for path in source.glob("*.json")} == {path.name for path in tmp_path.glob("*.json")}
    for path in source.glob("*.json"):
        expected = json.loads(path.read_text())
        actual = json.loads((tmp_path / path.name).read_text())
        request_nodes = [node for node in expected["nodes"] if node["type"] == "n8n-nodes-base.httpRequest"]
        assert request_nodes
        for node in request_nodes:
            url = node["parameters"]["url"]
            assert url.startswith(NATIVE_API)
            node["parameters"]["url"] = COMPOSE_API + url.removeprefix(NATIVE_API)
        assert actual == expected


def test_synthetic_seed_is_importable_and_repeatable(
    api_client: Callable[..., TestClient], api_security: APISecurity, tmp_path: Path,
) -> None:
    today = date(2026, 12, 30)
    records = demo_applications(today)
    assert {record.status for record in records} == set(Status)
    assert all(urlsplit(record.url).netloc.endswith(".example") for record in records)
    assert any(record.follow_up_date == today for record in records)
    assert any(record.status == Status.SAVED and record.application_date is None for record in records)

    with api_client(tmp_path / "demo.sqlite3") as client:
        backend = BackendClient(str(client.base_url), api_security.api_key, client)
        content = export_csv(records)
        assert backend.import_applications(content).added == len(records)
        repeated = backend.import_applications(content)
        assert (repeated.added, repeated.skipped_duplicates) == (0, len(records))
        assert len(backend.list_applications("", None)) == len(records)


def test_hosted_sandbox_uses_disposable_sessions_and_synthetic_cv() -> None:
    from streamlit.testing.v1 import AppTest

    sandbox = AppTest.from_file(str(ROOT / "portfolio.py"), default_timeout=20).run()
    assert not sandbox.exception and not sandbox.error
    assert sandbox.metric[0].value == "6"
    assert not sandbox.file_uploader
    next(button for button in sandbox.button if button.label == "Analyze match").click().run()
    assert not sandbox.exception and not sandbox.error
    assert any(metric.label == "Compatibility score" for metric in sandbox.metric)
    assert AppTest.from_file(str(ROOT / "portfolio.py")).run().metric[0].value == "6"
