"""FastAPI entry point for the local JobTrack backend."""

import os
from collections.abc import Callable
from pathlib import Path

from fastapi import FastAPI

from jobtrack.api.errors import install_error_handlers
from jobtrack.api.routes import router
from jobtrack.matching.providers import MatchProvider, configured_provider
from jobtrack.repository import ApplicationRepository
from jobtrack.services import TrackingService


DEFAULT_DATABASE = Path(__file__).resolve().parents[2] / "data" / "jobtrack.sqlite3"


def create_app(
    database_path: Path | None = None, provider_factory: Callable[[], MatchProvider] = configured_provider,
) -> FastAPI:
    path = database_path or Path(os.environ.get("JOBTRACK_DB_PATH") or DEFAULT_DATABASE).expanduser()
    app = FastAPI(title="JobTrack AI API", version="0.4.0", description="Local application tracking and CV matching.")
    app.state.tracking_service = TrackingService(ApplicationRepository(path), provider_factory)
    install_error_handlers(app)
    app.include_router(router)
    return app


app = create_app()
