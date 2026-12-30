from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from jobtrack.api.main import create_app
from jobtrack.api.security import API_KEY_HEADER, APISecurity
from jobtrack.client import BackendClient, BackendError


@pytest.fixture
def client(tmp_path: Path, api_security: APISecurity) -> TestClient:
    return TestClient(create_app(tmp_path / "security.sqlite3", security=api_security), base_url="http://localhost:8000")


def test_key_is_required_for_tracker_and_documented_in_openapi(client: TestClient, api_security: APISecurity) -> None:
    path = "/api/v1/applications"
    assert client.get("/health").status_code == 200
    response = client.post(path, json={"company": "Acme", "title": "Engineer"})
    assert response.status_code == 401 and response.json()["error"]["code"] == "invalid_api_key"
    assert client.get(path, headers={API_KEY_HEADER: "bad" * 32}).status_code == 401
    assert client.get(path, params={"api_key": api_security.api_key}).status_code == 401
    assert client.get(path, headers=[(API_KEY_HEADER, api_security.api_key)] * 2).status_code == 401
    assert client.get(path, headers={API_KEY_HEADER: api_security.automation_key}).status_code == 403
    assert client.get(path, headers={API_KEY_HEADER: api_security.api_key}).json() == []
    doc = client.get("/openapi.json").json()
    assert doc["paths"][path]["get"]["security"] == [{"JobTrackKey": []}]
    assert doc["components"]["securitySchemes"]["JobTrackKey"]["name"] == API_KEY_HEADER
    assert api_security.api_key not in repr(api_security)


@pytest.mark.parametrize("host", ["attacker.test", "localhost.attacker.test", "localhost:abc", "[::1]fake", "localhost@127.0.0.1"])
def test_untrusted_or_invalid_hosts_are_rejected(client: TestClient, api_security: APISecurity, host: str) -> None:
    response = client.get("/api/v1/applications", headers={"Host": host, API_KEY_HEADER: api_security.api_key})
    assert response.status_code == 400 and response.json()["error"]["code"] == "invalid_host"


@pytest.mark.parametrize("origin", ["https://localhost:8000", "http://localhost:8001", "https://attacker.test", "null", "http://localhost:8000/"])
def test_cross_origin_requests_are_rejected_even_with_key(client: TestClient, api_security: APISecurity, origin: str) -> None:
    response = client.get("/api/v1/dashboard", headers={"Origin": origin, API_KEY_HEADER: api_security.api_key})
    assert response.status_code == 403 and response.json()["error"]["code"] == "invalid_origin"


def test_same_origin_and_configured_hostname(tmp_path: Path, api_security: APISecurity) -> None:
    config = APISecurity(api_security.api_key, api_security.automation_key, frozenset({"host.docker.internal", "::1"}))
    with TestClient(create_app(tmp_path / "data.db", security=config), base_url="http://host.docker.internal:8000") as docker:
        assert docker.get("/api/v1/dashboard", headers={
            API_KEY_HEADER: api_security.api_key, "Origin": "http://host.docker.internal:8000",
        }).status_code == 200
        assert docker.get("/health", headers={"Host": "[::1]:8000"}).status_code == 200


def test_missing_server_key_fails_closed(tmp_path: Path) -> None:
    with TestClient(create_app(tmp_path / "data.db", security=APISecurity("")), base_url="http://127.0.0.1") as client:
        for path in ("/health", "/api/v1/applications"):
            response = client.get(path)
            assert response.status_code == 503 and response.json()["error"]["code"] == "authentication_unavailable"


def test_duplicated_keys_are_rejected_at_configuration(tmp_path: Path, api_security: APISecurity) -> None:
    settings = APISecurity(api_security.api_key, api_security.api_key)
    with TestClient(create_app(tmp_path / "data.db", security=settings), base_url="http://localhost") as client:
        response = client.get("/api/v1/applications", headers={API_KEY_HEADER: api_security.api_key})
        assert response.status_code == 503
        assert api_security.api_key not in response.text


def test_backend_client_never_follows_a_redirect_with_an_api_key(api_security: APISecurity) -> None:
    seen = []

    def redirect(request: httpx.Request) -> httpx.Response:
        seen.append((request.url.host, request.headers[API_KEY_HEADER]))
        return httpx.Response(307, headers={"Location": "https://example.test/elsewhere"})

    with httpx.Client(transport=httpx.MockTransport(redirect), follow_redirects=True) as http:
        backend = BackendClient("http://localhost:8000", api_security.api_key, http)
        with pytest.raises(BackendError, match="HTTP 307"):
            backend.dashboard()
    assert seen == [("localhost", api_security.api_key)]
