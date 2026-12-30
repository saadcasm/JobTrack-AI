from collections.abc import Callable, Iterator
from contextlib import ExitStack
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from jobtrack.api.main import create_app
from jobtrack.client import BackendClient
from jobtrack.matching.providers import MatchProvider, MockProvider


@pytest.fixture
def bind_backend(monkeypatch: pytest.MonkeyPatch) -> Iterator[Callable[..., TestClient]]:
    with ExitStack() as stack:
        def bind(path: Path, provider_factory: Callable[[], MatchProvider] = MockProvider) -> TestClient:
            address = "http://127.0.0.1:8000"
            http_client = stack.enter_context(TestClient(create_app(path, provider_factory), base_url=address))
            backend = BackendClient(address, http_client)
            monkeypatch.setattr("jobtrack.client.configured_backend", lambda: backend)
            return http_client

        yield bind
