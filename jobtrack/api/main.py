"""FastAPI entry point for the local JobTrack backend."""

import os
from collections.abc import Callable
from pathlib import Path

from fastapi import FastAPI

from jobtrack.api.automation_routes import router as automation_router
from jobtrack.api.errors import install_error_handlers
from jobtrack.api.routes import router
from jobtrack.api.security import APISecurity, install_request_boundary
from jobtrack.automation.models import MockNotifications, NotificationSink
from jobtrack.automation.repository import AutomationRepository
from jobtrack.automation.service import AutomationService
from jobtrack.matching.providers import MatchProvider, configured_provider
from jobtrack.repository import ApplicationRepository
from jobtrack.secrets import read_secret
from jobtrack.services import TrackingService


DEFAULT_DATABASE = Path(__file__).resolve().parents[2] / "data" / "jobtrack.sqlite3"


def create_app(
    database_path: Path | None = None, provider_factory: Callable[[], MatchProvider] = configured_provider,
    *, postgres_dsn: str | None = None, security: APISecurity | None = None, notifications: NotificationSink | None = None,
) -> FastAPI:
    path = database_path or Path(os.environ.get("JOBTRACK_DB_PATH") or DEFAULT_DATABASE).expanduser()
    app = FastAPI(title="JobTrack AI API", version="0.5.0", description="Local application tracking and CV matching.")
    dsn = postgres_dsn if postgres_dsn is not None else (os.environ.get("JOBTRACK_POSTGRES_DSN", "") if database_path is None else "")
    applications = ApplicationRepository(
        path, postgres_dsn=dsn, postgres_password=read_secret("JOBTRACK_POSTGRES_PASSWORD") if dsn else "",
    )
    app.state.tracking_service = TrackingService(applications, provider_factory)
    app.state.automation_service = AutomationService(AutomationRepository(applications), notifications or MockNotifications())
    app.state.security = security or APISecurity.from_environment()
    install_error_handlers(app)
    install_request_boundary(app)
    app.include_router(router)
    app.include_router(automation_router)
    return app


app = create_app()
