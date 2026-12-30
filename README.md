# JobTrack AI

JobTrack AI is a local job application tracker. The dashboard summarizes your pipeline, and a searchable application list lets you add, edit, and delete records. The MVP runs on your computer with Streamlit and SQLite.

## Set up and run

Use Python 3.11 or newer. From the project folder, run the following commands on macOS or Linux.

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m streamlit run app.py
```

On Windows PowerShell, create the environment with `py -3 -m venv .venv` and activate it with `.\.venv\Scripts\Activate.ps1`. Then run the same install and launch commands.

Open [JobTrack AI](http://127.0.0.1:8501) in your browser. The app creates `data/jobtrack.sqlite3` on first launch. To use a different file, set `JOBTRACK_DB_PATH` before starting Streamlit. To back up your data, stop the app and copy the SQLite file.

## Track applications

1. Open **Add application** and enter a company and job title. You can also enter a location, salary, application URL, and application date.
2. Choose a status from Saved, Applied, Interviewing, Offer, Rejected, and Withdrawn. Salary accepts text such as `CAD 95,000–110,000`.
3. Use the search box to match company, job title, or location, and use the status filter to narrow the results. The dashboard counts every application in the database.
4. Choose a record under **Manage an application** to edit it or confirm its deletion.

## Project structure

| Component | Purpose |
| --- | --- |
| `app.py` | Streamlit entry point. Displays dashboard metrics, collects form input, and handles feedback and navigation. |
| `jobtrack/models.py` | Defines typed application records, supported statuses, and shared input validation. |
| `jobtrack/repository.py` | Creates the SQLite database and runs application writes, searches, filters, and status counts. |
| `.streamlit/config.toml` | Sets the visual theme, binds the server to localhost, and disables Streamlit usage statistics. |
| `tests/` | Uses temporary databases to verify validation, persistence, search, statistics, and the Streamlit workflow. |

## Run tests

With the virtual environment activated, run `python -m pytest` from the project folder.
