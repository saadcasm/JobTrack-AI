"""API key scopes and browser request boundaries for the local backend."""

import hmac
import os
import re
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field
from typing import Annotated
from urllib.parse import urlsplit

from fastapi import FastAPI, Request, Response, Security
from fastapi.security import APIKeyHeader

from jobtrack.api.errors import AuthenticationUnavailable, InsufficientAccess, InvalidAPIKey, _error
from jobtrack.secrets import read_secret


API_KEY_HEADER = "X-API-Key"
LOCAL_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})
KEY_PATTERN = re.compile(r"[!-~]{32,256}")
_api_key = APIKeyHeader(name=API_KEY_HEADER, scheme_name="JobTrackKey", auto_error=False)
SuppliedKey = Annotated[str | None, Security(_api_key)]


@dataclass(frozen=True)
class APISecurity:
    api_key: str = field(repr=False)
    automation_key: str = field(default="", repr=False)
    allowed_hosts: frozenset[str] = LOCAL_HOSTS

    @classmethod
    def from_environment(cls, environment: Mapping[str, str] = os.environ) -> "APISecurity":
        extra_hosts = (host.strip().lower() for host in environment.get("JOBTRACK_ALLOWED_HOSTS", "").split(","))
        return cls(
            api_key=read_secret("JOBTRACK_API_KEY", environment),
            automation_key=read_secret("JOBTRACK_AUTOMATION_API_KEY", environment),
            allowed_hosts=LOCAL_HOSTS.union(host for host in extra_hosts if host),
        )

    def check_configuration(self) -> None:
        if not KEY_PATTERN.fullmatch(self.api_key):
            raise AuthenticationUnavailable
        if self.automation_key and (
            not KEY_PATTERN.fullmatch(self.automation_key) or hmac.compare_digest(self.automation_key, self.api_key)
        ):
            raise AuthenticationUnavailable("Configure a distinct, valid JOBTRACK_AUTOMATION_API_KEY.")


def require_user_key(request: Request, supplied: SuppliedKey) -> None:
    _authorize(request, supplied, allow_automation=False)


def require_automation_key(request: Request, supplied: SuppliedKey) -> None:
    _authorize(request, supplied, allow_automation=True)


def _authorize(request: Request, supplied: str | None, *, allow_automation: bool) -> None:
    settings: APISecurity = request.app.state.security
    settings.check_configuration()
    if supplied is None or len(request.headers.getlist(API_KEY_HEADER)) != 1 or not KEY_PATTERN.fullmatch(supplied):
        raise InvalidAPIKey
    if hmac.compare_digest(supplied, settings.api_key):
        return
    if settings.automation_key and hmac.compare_digest(supplied, settings.automation_key):
        if not allow_automation:
            raise InsufficientAccess
        return
    raise InvalidAPIKey


def _origin_tuple(scheme: str, authority: str) -> tuple[str, str, int] | None:
    if (
        not authority or not authority.isascii() or any(ord(char) < 33 or ord(char) == 127 for char in authority)
        or any(char in authority for char in "\\/,?%#@") or scheme not in {"http", "https"}
    ):
        return None
    try:
        url = urlsplit(f"//{authority}")
        port = url.port
    except ValueError:
        return None
    if not url.hostname or port == 0:
        return None
    name = f"[{url.hostname}]" if ":" in url.hostname else url.hostname
    if authority.casefold() != (name if port is None else f"{name}:{port}"):
        return None
    effective_port = port if port is not None else (443 if scheme == "https" else 80)
    return scheme, url.hostname, effective_port


def install_request_boundary(app: FastAPI) -> None:
    @app.middleware("http")
    async def verify_host_and_origin(request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
        settings: APISecurity = request.app.state.security
        hosts = request.headers.getlist("host")
        expected = _origin_tuple(request.scope["scheme"], hosts[0]) if len(hosts) == 1 else None
        if expected is None or expected[1] not in settings.allowed_hosts:
            return _error(400, "invalid_host", "This Host is outside the configured JobTrack hosts.")

        origins = request.headers.getlist("origin")
        if origins:
            scheme, _, authority = origins[0].partition("://")
            if len(origins) != 1 or _origin_tuple(scheme, authority) != expected:
                return _error(403, "invalid_origin", "Browser requests must use the API's own origin.")
        return await call_next(request)
