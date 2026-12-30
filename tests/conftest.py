from collections.abc import Callable, Iterator
from contextlib import ExitStack
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from jobtrack.api.main import create_app
from jobtrack.api.security import API_KEY_HEADER, APISecurity
from jobtrack.automation.models import NotificationSink
from jobtrack.client import BackendClient
from jobtrack.matching.providers import MatchProvider, MockProvider


@pytest.fixture
def api_security() -> APISecurity:
    return APISecurity(api_key="test-user-key-" + "1" * 32, automation_key="test-automation-key-" + "2" * 32)


@pytest.fixture
def api_client(api_security: APISecurity) -> Callable[..., TestClient]:
    def create(
        path: Path, provider_factory: Callable[[], MatchProvider] = MockProvider, *, notifications: NotificationSink | None = None,
    ) -> TestClient:
        return TestClient(
            create_app(path, provider_factory, security=api_security, notifications=notifications), base_url="http://127.0.0.1:8000",
            headers={API_KEY_HEADER: api_security.api_key},
        )
    return create


@pytest.fixture
def bind_backend(
    monkeypatch: pytest.MonkeyPatch, api_client: Callable[..., TestClient], api_security: APISecurity,
) -> Iterator[Callable[..., TestClient]]:
    with ExitStack() as stack:
        def bind(path: Path, provider_factory: Callable[[], MatchProvider] = MockProvider) -> TestClient:
            http_client = stack.enter_context(api_client(path, provider_factory))
            backend = BackendClient(str(http_client.base_url), api_security.api_key, http_client)
            monkeypatch.setattr("jobtrack.client.configured_backend", lambda: backend)
            return http_client

        yield bind
