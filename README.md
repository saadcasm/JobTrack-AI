# JobTrack AI

JobTrack AI 0.2 is a local job application tracker built with Streamlit and SQLite. Use the dashboard to see your pipeline and weekly activity, and the applications workspace to manage roles, deadlines, notes, and follow-ups.

## Set up and run

Use Python 3.11 or newer. From the project folder, run the following commands on macOS or Linux.

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m streamlit run app.py
```

On Windows PowerShell, create the environment with `py -3 -m venv .venv` and activate it with `.\.venv\Scripts\Activate.ps1`. Then run the same install and launch commands.

Open [JobTrack AI](http://127.0.0.1:8501) in your browser. The app creates `data/jobtrack.sqlite3` on first launch. To use a different file, set `JOBTRACK_DB_PATH` before starting Streamlit.

## Upgrade an MVP database

Keep the existing SQLite file and launch version 0.2 with the same database path. The app upgrades the schema automatically and keeps existing IDs and records. Deadlines, notes, and follow-up dates start blank on existing records. To make a backup before upgrading, stop the app and copy the SQLite file.

## Track applications

1. In **Applications**, open **Add application** and enter a company and job title. Location, salary, application URL, application date, deadline, personal notes, and follow-up date are optional.
2. Choose a status from Saved, Applied, Interviewing, Offer, Rejected, and Withdrawn. Salary accepts text such as `CAD 95,000–110,000`.
3. Use the search box to match company, job title, or location, and use the status filter to narrow the results.
4. Choose a record under **Manage an application** to edit it or confirm its deletion.

The dashboard shows every tracked role in its status counts. The weekly chart covers the current week and the previous seven weeks, starting each week on Monday. It counts application dates through today. Undated roles still appear in the status counts.

JobTrack matches duplicates by listing URL, ignoring known marketing parameters such as `utm_source`, `gclid`, and `fbclid`. Other query parameters, including job IDs, remain part of the match. If either record has no URL, JobTrack compares company, job title, and location, ignoring case and extra whitespace. Distinct listing URLs can coexist for the same role. Duplicates already in an MVP database are retained.

## Import and export CSV

Open **Import and export CSV** in the **Applications** tab. **Export all applications** downloads every record, including personal notes. JobTrack prefixes potential spreadsheet formulas with an apostrophe and adds a `jobtrack_csv_escape` column to restore the original text on reimport. Export an empty database to get a header template.

Import accepts UTF-8 CSV files with `company` and `title` columns. The optional columns are `location`, `salary`, `url`, `application_date`, `status`, `deadline`, `notes`, and `follow_up_date`. Use `YYYY-MM-DD` for dates. A blank status defaults to Applied.

```csv
company,title,location,status,application_date,deadline,follow_up_date,notes
Example Co,Software Engineer,Remote,Applied,2026-01-05,2026-01-30,2026-01-12,Ask about the platform team
```

The import checks the whole file before saving. Fix any reported row and retry. Duplicate rows are skipped, and existing records stay unchanged. The import summary reports how many rows were added and skipped.

## Project structure

| Component | Purpose |
| --- | --- |
| `app.py` | Streamlit entry point. Provides navigation, application forms, the searchable workspace, and CSV controls. |
| `jobtrack/dashboard.py` | Displays KPI cards, the status distribution, and the weekly application chart. |
| `jobtrack/models.py` | Defines typed application records, statuses, and shared input validation. |
| `jobtrack/repository.py` | Reads and writes records, runs searches and statistics queries, and applies duplicate checks during writes. |
| `jobtrack/migrations.py` | Upgrades the SQLite schema in version order inside a transaction. |
| `jobtrack/duplicates.py` | Defines how listing URLs and role details are compared for duplicates. |
| `jobtrack/csv_io.py` | Reads, validates, and writes the application CSV format. |
| `.streamlit/config.toml` | Sets the visual theme, binds the server to localhost, and disables Streamlit usage statistics. |
| `tests/` | Uses temporary databases to verify the Streamlit workflow, persistence, migrations, duplicate checks, charts, and CSV round trips. |

## Run tests

With the virtual environment activated, run `python -m pytest` from the project folder.
