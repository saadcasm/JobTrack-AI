"""Load synthetic applications through the authenticated CSV import API."""

import json
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from jobtrack.client import BackendError, configured_backend
from jobtrack.csv_io import export_csv
from jobtrack.models import ApplicationDetails, Status


def demo_applications(today: date) -> list[ApplicationDetails]:
    rows = json.loads(Path(__file__).with_name("applications.json").read_text(encoding="utf-8"))
    return [
        ApplicationDetails(
            company=row["company"],
            title=row["title"],
            location=row["location"],
            salary=row.get("salary", ""),
            url=row["url"],
            status=Status(row["status"]),
            application_date=today - timedelta(days=row["application_days_ago"]) if "application_days_ago" in row else None,
            deadline=today + timedelta(days=row["deadline_days_from_today"]) if "deadline_days_from_today" in row else None,
            notes=row.get("notes", ""),
            follow_up_date=today + timedelta(days=row["follow_up_days_from_today"]) if "follow_up_days_from_today" in row else None,
        )
        for row in rows
    ]


def main() -> None:
    try:
        records = demo_applications(datetime.now(timezone.utc).date())
        result = configured_backend().import_applications(export_csv(records))
    except BackendError as exc:
        raise SystemExit(f"Could not load demo data. {exc}") from None
    print(f"Added {result.added} synthetic applications. Skipped {result.skipped_duplicates} duplicates.")


if __name__ == "__main__":
    main()
