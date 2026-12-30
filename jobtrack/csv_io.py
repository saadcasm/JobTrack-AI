"""Read and write the JobTrack application CSV format."""

import csv
import io
import unicodedata
from collections.abc import Iterable
from datetime import date

from jobtrack.models import ApplicationDetails, Status, ValidationError


COLUMNS = (
    "company", "title", "location", "salary", "url", "application_date", "status",
    "deadline", "notes", "follow_up_date",
)
STATUS_BY_NAME = {status.value.casefold(): status for status in Status}
ESCAPE_COLUMN = "jobtrack_csv_escape"
ESCAPE_VERSION = "apostrophe-v1"


class CSVImportError(ValueError):
    """The upload cannot be imported as an application CSV."""


def export_csv(records: Iterable[ApplicationDetails]) -> bytes:
    output = io.StringIO(newline="")
    writer = csv.writer(output, quoting=csv.QUOTE_ALL)
    writer.writerow((*COLUMNS, ESCAPE_COLUMN))
    for details in records:
        cells = [_safe_cell(getattr(details, name)) for name in COLUMNS]
        writer.writerow((*cells, ESCAPE_VERSION))
    return output.getvalue().encode("utf-8-sig")


def parse_csv(content: bytes) -> list[ApplicationDetails]:
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise CSVImportError("Save the CSV as UTF-8 and try again.") from exc

    reader = csv.DictReader(io.StringIO(text, newline=""), strict=True)
    records: list[ApplicationDetails] = []
    try:
        headers = [header.strip().casefold() for header in (reader.fieldnames or [])]
        if not {"company", "title"}.issubset(headers):
            raise CSVImportError("The CSV needs company and title columns.")
        if "" in headers or len(headers) != len(set(headers)):
            raise CSVImportError("Give every CSV column a unique, nonempty name.")
        reader.fieldnames = headers

        for row in reader:
            if None in row or None in row.values():
                raise CSVImportError(f"Line {reader.line_num} has a different number of values than the header.")
            if not any(value.strip() for value in row.values()):
                continue
            if row.get(ESCAPE_COLUMN) == ESCAPE_VERSION:
                row = {name: value.removeprefix("'") if name in COLUMNS else value for name, value in row.items()}
            try:
                records.append(_record(row).validated())
            except ValidationError as exc:
                raise CSVImportError(f"Line {reader.line_num}: {exc}") from exc
    except csv.Error as exc:
        raise CSVImportError(f"The CSV is malformed near line {max(1, reader.line_num)}.") from exc
    return records


def _safe_cell(value: object) -> str:
    if value is None:
        return ""
    cell = str(value)
    if cell.startswith("'"):
        return "'" + cell
    # Spreadsheets can skip leading whitespace or format characters before looking for a formula.
    for char in unicodedata.normalize("NFKC", cell):
        if char in "=+-@\t\r\n":
            return "'" + cell
        if not char.isspace() and unicodedata.category(char) not in {"Cc", "Cf"}:
            break
    return cell


def _record(row: dict[str, str]) -> ApplicationDetails:
    status_text = row.get("status", "").strip()
    status = STATUS_BY_NAME.get(status_text.casefold()) if status_text else Status.APPLIED
    if status is None:
        raise ValidationError(f"Choose a status from {', '.join(STATUS_BY_NAME.values())}.")
    return ApplicationDetails(
        company=row["company"],
        title=row["title"],
        location=row.get("location", ""),
        salary=row.get("salary", ""),
        url=row.get("url", ""),
        application_date=_parse_date(row, "application_date"),
        status=status,
        deadline=_parse_date(row, "deadline"),
        notes=row.get("notes", ""),
        follow_up_date=_parse_date(row, "follow_up_date"),
    )


def _parse_date(row: dict[str, str], field: str) -> date | None:
    value = row.get(field, "").strip()
    if not value:
        return None
    try:
        parsed = date.fromisoformat(value)
        if parsed.isoformat() == value:
            return parsed
    except ValueError:
        pass
    raise ValidationError(f"Use YYYY-MM-DD for {field}.")
