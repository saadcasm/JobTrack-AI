import csv
import io
from datetime import date

import pytest

from jobtrack.csv_io import COLUMNS, ESCAPE_COLUMN, CSVImportError, export_csv, parse_csv
from jobtrack.models import ApplicationDetails, Status


def test_csv_round_trip_preserves_dates_unicode_and_multiline_notes() -> None:
    record = ApplicationDetails(
        company="Café Labs",
        title="Engineer, Infrastructure",
        location="Montréal",
        salary="CAD 95,000–110,000",
        url="https://example.com/jobs?id=1",
        application_date=date(2026, 1, 5),
        status=Status.INTERVIEWING,
        deadline=date(2026, 1, 10),
        notes='Bring a portfolio.\nAsk about the "platform" team.',
        follow_up_date=date(2026, 1, 12),
    )
    saved = ApplicationDetails("Acme", "Engineer", "", "", "", None, Status.SAVED)
    exported = export_csv([record, saved])
    assert next(csv.reader(io.StringIO(exported.decode("utf-8-sig")))) == [*COLUMNS, ESCAPE_COLUMN]
    assert parse_csv(exported) == [record, saved]
    assert parse_csv(export_csv([])) == []


@pytest.mark.parametrize("value", [
    "=SUM(1,2)", "+1+2", "-1+2", "@SUM(1,2)", "  =1", "\ttext", "\rtext", "\ntext",
    "\ufeff\u200b＝1", "'=1", 'safe text;="quoted"',
])
def test_export_neutralizes_formulas_and_restores_original_notes(value: str) -> None:
    record = ApplicationDetails("Acme", "Engineer", "", "", "", None, Status.APPLIED, notes=value)
    exported = export_csv([record])
    row = next(csv.DictReader(io.StringIO(exported.decode("utf-8-sig"), newline="")))
    expected = value if value.startswith("safe") else "'" + value
    assert row["notes"] == expected
    assert parse_csv(exported) == [record]


def test_plain_csv_keeps_leading_apostrophes() -> None:
    records = parse_csv(b"company,title,notes\nAcme,Engineer,'=literal\n")
    assert records[0].notes == "'=literal"


def test_minimal_csv_accepts_normalized_headers_and_default_status() -> None:
    assert parse_csv(b" Company ,TITLE\n Acme , Engineer  \n,\n") == [
        ApplicationDetails("Acme", "Engineer", "", "", "", None, Status.APPLIED),
    ]
    assert parse_csv(b"title,company,status\nEngineer,Acme, interviewing \n")[0].status == Status.INTERVIEWING


@pytest.mark.parametrize(("content", "message"), [
    (b"\xff", "UTF-8"),
    (b"company,name\nAcme,Engineer\n", "company and title"),
    (b"company,title, Company \nAcme,Engineer,Other\n", "unique"),
    (b"company,title\nAcme,Engineer,extra\n", "Line 2 has a different number"),
    (b"company,title\nAcme\n", "Line 2 has a different number"),
    (b'company,title\nAcme,"Engineer\n', "malformed"),
    (b"company,title\n,Engineer\n", "Line 2: Enter both"),
    (b"company,title,status\nAcme,Engineer,Unknown\n", "Line 2: Choose a status"),
    (b"company,title,deadline\nAcme,Engineer,2025-02-29\n", "YYYY-MM-DD for deadline"),
    (b"company,title,follow_up_date\nAcme,Engineer,20250103\n", "YYYY-MM-DD for follow_up_date"),
    (b"company,title,url\nAcme,Engineer,example.com/job\n", "complete application URL"),
])
def test_invalid_csv_reports_a_specific_error(content: bytes, message: str) -> None:
    with pytest.raises(CSVImportError, match=message):
        parse_csv(content)
