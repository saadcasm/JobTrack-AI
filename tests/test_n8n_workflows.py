import json
from collections.abc import Callable
from pathlib import Path

import pytest
from fastapi.testclient import TestClient


FOLDER = Path(__file__).resolve().parents[1] / "n8n" / "workflows"
WORKFLOWS = {
    "application-ingestion": ("/webhooks/applications", "webhook", "jobtrack-applications"),
    "interview-invitation": ("/webhooks/status", "webhook", "jobtrack-interview"),
    "application-rejection": ("/webhooks/status", "webhook", "jobtrack-rejection"),
    "application-reminders": ("/reminders/run", "scheduleTrigger", "0 9 * * *"),
    "weekly-performance-report": ("/reports/weekly", "scheduleTrigger", "0 9 * * 1"),
}


@pytest.mark.parametrize("name", WORKFLOWS)
def test_importable_workflow_has_authenticated_nodes_and_existing_route(
    name: str, tmp_path: Path, api_client: Callable[..., TestClient],
) -> None:
    raw = (FOLDER / f"{name}.json").read_text()
    workflow = json.loads(raw)
    path, kind, trigger_setting = WORKFLOWS[name]
    nodes = workflow["nodes"]
    request, = [node for node in nodes if node["type"] == "n8n-nodes-base.httpRequest"]
    trigger, = [node for node in nodes if node["type"] == f"n8n-nodes-base.{kind}"]
    params = request["parameters"]
    assert not workflow["active"] and workflow["settings"]["timezone"] == "UTC"
    assert params["method"] == "POST" and params["url"] == f"http://127.0.0.1:8000/api/v1/automation{path}"
    with api_client(tmp_path / "contract.sqlite3") as api:
        assert "post" in api.get("/openapi.json").json()["paths"][f"/api/v1/automation{path}"]
    assert params["genericAuthType"] == "httpHeaderAuth" and request["retryOnFail"] and request["maxTries"] == 3
    assert params["options"]["redirect"]["redirect"]["followRedirects"] is False
    assert all("credentials" not in node for node in nodes)
    for source, links in workflow["connections"].items():
        assert source in {node["name"] for node in nodes}
        assert links["main"][0][0]["node"] == request["name"]
    assert workflow["settings"]["saveDataSuccessExecution"] == workflow["settings"]["saveDataErrorExecution"] == "none"
    if kind == "webhook":
        assert trigger["parameters"]["authentication"] == "headerAuth"
        assert trigger["parameters"]["path"] == trigger_setting
        assert "$json.body" in params["jsonBody"]
    else:
        assert trigger["parameters"]["rule"]["interval"][0]["expression"] == trigger_setting
        assert json.loads(params["jsonBody"]) == {}
    if name in {"interview-invitation", "application-rejection"}:
        assert ('"interview_invitation"' if name == "interview-invitation" else '"rejection"') in params["jsonBody"]
