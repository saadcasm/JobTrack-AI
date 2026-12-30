"""Single-process Streamlit sandbox for free hosting, isolated per browser session."""

from datetime import datetime, timezone
from pathlib import Path
from secrets import token_urlsafe
from tempfile import TemporaryDirectory

import pymupdf
import streamlit as st
from fastapi.testclient import TestClient

from app import main
from demo.seed import demo_applications
from jobtrack.api.main import create_app
from jobtrack.api.security import APISecurity
from jobtrack.client import BackendClient
from jobtrack.csv_io import export_csv
from jobtrack.matching.providers import MockProvider


class Sandbox:
    def __init__(self) -> None:
        self.directory = TemporaryDirectory(prefix="jobtrack-portfolio-")
        key = token_urlsafe(32)
        address = "http://127.0.0.1"
        api = create_app(
            Path(self.directory.name) / "sandbox.sqlite3",
            MockProvider,
            security=APISecurity(key),
        )
        self.backend = BackendClient(address, key, TestClient(api, base_url=address))
        self.backend.import_applications(export_csv(demo_applications(datetime.now(timezone.utc).date())))
        description = self.backend.save_description(
            "Software Engineer\nRequired: Python and PostgreSQL.\nPreferred: Docker."
        )
        st.session_state["match_select_next"] = description.id

        with pymupdf.open() as document:
            page = document.new_page()
            page.insert_text(
                (72, 72),
                "Sample CV | Fictional candidate\nBuilt internal reporting tools in Python.\n"
                "Used PostgreSQL to build a test reporting database.",
            )
            self.cv = document.tobytes()


if __name__ == "__main__":
    if "portfolio_sandbox" not in st.session_state:
        st.session_state["portfolio_sandbox"] = Sandbox()
    sandbox: Sandbox = st.session_state["portfolio_sandbox"]
    main(sandbox.backend, sample_cv=sandbox.cv)
