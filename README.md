# JobTrack AI

JobTrack AI 0.4 is a local job application tracker with a Streamlit frontend, a FastAPI backend, and SQLite. Use the dashboard to see your pipeline and weekly activity, the applications workspace to manage roles, and **CV match** to compare a PDF CV with a saved job description.

## Set up and run

Use Python 3.11 or newer. From the project folder, run the following commands on macOS or Linux.

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m uvicorn jobtrack.api.main:app --host 127.0.0.1 --port 8000
```

In a second terminal, activate the same environment and start Streamlit.

```bash
source .venv/bin/activate
python -m streamlit run app.py
```

On Windows PowerShell, create the environment with `py -3 -m venv .venv` and activate it in both terminals with `.\.venv\Scripts\Activate.ps1`. Use the same install and launch commands.

Open the [Streamlit dashboard](http://127.0.0.1:8501), [Swagger API docs](http://127.0.0.1:8000/docs), or [backend health check](http://127.0.0.1:8000/health). The backend creates `data/jobtrack.sqlite3` on the first API request. Set `JOBTRACK_DB_PATH` in the backend terminal to use a different database. If you change the API's port, set `JOBTRACK_API_URL` in the Streamlit terminal to the matching loopback address. Both processes are intended for local use.

## Upgrade an existing database

To make a backup before upgrading, stop the app and copy the SQLite file. Keep the existing file in place, reinstall dependencies with `python -m pip install -r requirements.txt`, and start the 0.4 backend with the same database path. The backend applies pending migrations in a transaction on its first request and preserves existing IDs, records, and saved job descriptions. Version 0.4 uses schema 3, which was introduced in 0.3. Earlier databases upgrade through the same migration history.

## Architecture

```mermaid
flowchart LR
    Browser[Browser] <--> UI[Streamlit frontend]
    UI -->|HTTP via loopback| API[FastAPI routes and Pydantic contracts]
    API --> Service[Tracking service]
    Service --> Repo[SQLite repository and migrations]
    Repo <--> DB[(Local SQLite database)]
    Service --> Match[PDF extraction and CV evidence scoring]
    Match --> Mock[Local mock provider]
    Match -->|Explicit consent for current provider| External[Optional external AI provider]
```

Only the backend opens SQLite or the external provider connection. Uploaded CV files are processed by the local backend and the extracted text and reports remain available in the Streamlit session. The backend stores application records and saved job descriptions in SQLite.

## API

The [OpenAPI document](http://127.0.0.1:8000/openapi.json) describes the request bodies, response schemas, and status codes. All paths in the table use the `/api/v1` prefix except `/health`.

| Method and path | Purpose |
| --- | --- |
| `GET /health` | Check API and SQLite readiness. |
| `GET /applications` | List applications with optional `search` and `status` filters. |
| `POST /applications` | Create an application. |
| `GET`, `PUT`, `DELETE /applications/{id}` | Read, replace, or delete an application. |
| `GET /dashboard` | Get status counts and eight weekly counts. |
| `POST /applications/import`, `GET /applications/export` | Upload a CSV as multipart `file` or download a CSV. |
| `GET`, `POST /job-descriptions` | List or save job descriptions. |
| `PUT /job-descriptions/{id}` | Replace a saved job description. |
| `GET /cv/provider` | Get the current provider and its consent destination. |
| `POST /cv/extract` | Upload a PDF as multipart `file` and get page-numbered text. |
| `POST /cv/match` | Send extracted `pages` and `job_description` as JSON to get findings and a score. |

External matching requests also include `external_consent: true` and the `provider_destination` returned by `/cv/provider`. Errors use an `error` object containing a machine-readable `code`, a `message`, and a `fields` array for field validation details.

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

## Match a CV to a job description

1. In **CV match**, paste the job description and click **Save job description**. Use **Saved job descriptions** to reopen and edit it later. The matcher uses the saved text.
2. Upload a PDF CV with selectable text and review **Preview extracted CV text**. PDFs can be up to 10 MB, 25 pages, and 50,000 extracted characters. If your CV is a scan, run OCR before uploading. Job descriptions can contain up to 20,000 characters.
3. Click **Analyze match**. The report lists each identified requirement, its job description quote, and any relevant CV context with its page number. It also explains why the evidence earned its rating.

| Rating | Meaning | Credit |
| --- | --- | --- |
| Demonstrated | The CV describes relevant use or explicit experience and supports the requirement’s qualifiers. | Full |
| Partial | The CV shows related practice, training, or experience with incomplete scope, context, or duration. | Half |
| Missing | The CV has no relevant evidence, or its mentions are limited to interest, explicit denial, or someone else’s work. | Zero |
| Uncertain | Wording, ownership, or conflicting statements leave the evidence unclear. | Zero |

Required qualifications are worth two points and preferred qualifications are worth one. The score is earned points divided by the available points for the extracted requirements. Both provider modes use the same local checks for relevance, experience, attribution, and negation. The optional external model proposes requirements and quotes. The backend checks those quotes against the source documents and evaluates the surrounding CV text before awarding credit. Work attributed to a manager or supervisor earns no credit for the applicant.

Use the score to review how clearly your CV documents the stated requirements. PDF extraction, provider choices, and wording can change it. The rules are tuned for English and may miss uncommon synonyms, implicit experience, or complex language. Review uncertain items and quotes in context. Ratings concern what the CV documents, and hiring outcomes depend on factors outside the score. Recommendations point to existing evidence or suggest adding real examples if you have them.

### Enable an external AI provider

Set these variables in the backend terminal before launching Uvicorn. The provider must support HTTPS and the OpenAI-compatible Chat Completions API with JSON mode. [Chat Completions reference](https://developers.openai.com/api/reference/resources/chat/subresources/completions/methods/create)

| Environment variable | Value |
| --- | --- |
| `JOBTRACK_LLM_PROVIDER` | `mock` by default, or `openai-compatible` for external AI. |
| `JOBTRACK_LLM_MODEL` | A JSON-mode model available from the configured provider. Required for external AI. |
| `JOBTRACK_LLM_API_KEY` | The key for that provider. Supply it with your shell or a secret manager. |
| `JOBTRACK_LLM_BASE_URL` | Optional HTTPS API base URL, such as `https://api.openai.com/v1`, which is the default. |

Example for macOS or Linux. Enter the key at the hidden prompt to keep it out of your command history.

```bash
export JOBTRACK_LLM_PROVIDER=openai-compatible
export JOBTRACK_LLM_MODEL=your-json-mode-model
printf 'Provider API key: '
read -rs JOBTRACK_LLM_API_KEY
printf '\n'
export JOBTRACK_LLM_API_KEY
python -m uvicorn jobtrack.api.main:app --host 127.0.0.1 --port 8000
```

External analysis requires a fresh consent checkbox for every run. When you consent, the backend sends the extracted CV text and saved job description to the displayed provider. The PDF file and its filename stay local. The provider handles submitted text according to its own data-retention terms. API keys stay in the backend process environment and authenticate requests through the Authorization header.

## Project structure

| Component | Purpose |
| --- | --- |
| `app.py` | Streamlit entry point. Provides navigation, application forms, the searchable workspace, and CSV controls. |
| `jobtrack/client.py` | Connects Streamlit to the local API and translates API errors for the interface. |
| `jobtrack/api/` | Routes, Pydantic contracts, error handlers, OpenAPI documentation, and health check. |
| `jobtrack/services.py` | Tracks applications, handles CSV transfers, manages descriptions, and enforces provider consent. |
| `jobtrack/dashboard.py` | Displays KPI cards, the status distribution, and the weekly application chart. |
| `jobtrack/models.py` | Defines typed application records, statuses, and shared input validation. |
| `jobtrack/repository.py` | Reads and writes records, runs searches and statistics queries, and applies duplicate checks during writes. |
| `jobtrack/migrations.py` | Upgrades the SQLite schema in version order inside a transaction. |
| `jobtrack/duplicates.py` | Defines how listing URLs and role details are compared for duplicates. |
| `jobtrack/csv_io.py` | Reads, validates, and writes the application CSV format. |
| `jobtrack/matching/` | Extracts PDF text, validates structured provider output, checks source context, scores evidence, and displays consent and results. |
| `evaluation/` | Labeled synthetic CV examples and a local accuracy and confusion-matrix runner. |
| `.streamlit/config.toml` | Sets the visual theme, binds the server to localhost, and disables Streamlit usage statistics. |
| `tests/` | Uses temporary databases, synthetic PDFs, and mocked provider responses to verify tracking, migrations, CSV safety, matching, and consent. |
| `.github/workflows/test.yml` | Configures pytest on Python 3.11 and 3.13 for pushes and pull requests. |

## Run tests

With the virtual environment activated, run `python -m pytest` from the project folder.

## Matching evaluation

Run `python -m evaluation.evaluate_matching` to reproduce the results. The local mock extracts requirements from synthetic descriptions. Citation replay exercises the same evidence checks with fixed, sometimes misleading provider quotes. Both paths run locally, and the evaluation measures behavior on the provided examples.

| Synthetic set | Local mock exact rating | Citation replay exact rating | Unsupported full-credit ratings per path |
| --- | --- | --- | --- |
| Core regression cases | 38/38 | 38/38 | 0/29 |
| Challenge cases | 10/12 | 10/12 | 0/7 |

Before the fix, full-credit versus other accuracy on the 38 core cases was 17/38 for the mock and 9/38 for citation replay. They awarded unsupported full credit on 15/29 and 29/29 cases, respectively. The two remaining challenge misses are conservative false negatives for **Dockerized** and a PostgreSQL administrator description expressed as a role noun. Treat these results as measurements on the synthetic examples. Accuracy on real CVs and live provider extraction remains unmeasured.
