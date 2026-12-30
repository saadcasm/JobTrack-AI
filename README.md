# JobTrack AI

Job searches spread across emails, spreadsheets, and job boards. JobTrack AI brings saved roles, applications, deadlines, and follow-ups into one workspace.

- **Track applications** with searchable records, status and weekly charts, duplicate checks, and CSV import and export.
- **Automate follow-ups** with n8n intake and status webhooks, deadline reminders, weekly reports, and a visible retry ledger.
- **Compare a CV with a role** using PDF extraction, an evidence-based score, and suggestions that refer to the supplied CV. The demo uses a **local mock matcher** and **mock notifications**. It calls no live AI model and sends no email.

**Stack:** Python, Streamlit, FastAPI, Pydantic, PostgreSQL, SQLite, n8n, Docker Compose, and pytest.

Start with the [local Docker demo](#run-the-local-portfolio-demo-with-docker) to try the full stack.

![JobTrack dashboard with synthetic applications and automation activity](docs/screenshots/dashboard.png)

[Run the Docker demo](#run-the-local-portfolio-demo-with-docker) · [See the applications screen](docs/screenshots/applications.png) · [Browser hosting](#browser-hosting)

## Run the local portfolio demo with Docker

Use Docker with Compose v2 and Python 3.11 or newer for the one-time setup script. Start Docker Desktop or the Docker Engine, then run these commands from the project folder. Copy the example only if you do not already have an `.env` file.

```bash
test -e .env || cp .env.example .env
python3 -m demo.prepare
docker compose up --build -d --wait
docker compose exec backend python -m demo.seed
```

Open the [Streamlit dashboard](http://127.0.0.1:8501), [Swagger API docs](http://127.0.0.1:8000/docs), or [n8n editor](http://localhost:5678). The dashboard starts with six fictional applications across all six statuses, including a deadline and a follow-up that the reminder workflow can pick up today. Dates are relative to the day of the first seed, and links use reserved `.example` domains. The seed uses the authenticated CSV import API. Running it again skips duplicates. Try filtering by status, editing a note, and exporting a CSV.

`demo.prepare` generates five distinct values in the Git-ignored `.secrets/` directory and keeps existing keys on repeat runs. Keep the directory private and retain it across restarts. The mounted secrets are readable by the containers' unprivileged users through their individual mounts. The n8n ingress key is assigned in the editor. Compose reads only port settings from the example `.env`. You can change those ports if they are occupied. Use [Swagger's Authorize dialog](http://127.0.0.1:8000/docs) with the value from `.secrets/api_key` to try protected endpoints.

### Networking and n8n

```mermaid
flowchart LR
    Browser[Local browser] -->|127.0.0.1:8501| UI[Streamlit]
    Browser -->|127.0.0.1:8000| API[FastAPI]
    Browser -->|localhost:5678| N8N[n8n]
    UI -->|backend:8000 and application key| API
    N8N -->|backend:8000 and scoped key| API
    API -->|Private Compose network| DB[(PostgreSQL / postgres_data)]
    N8N --> Workflows[(n8n_data)]
```

The three browser-facing ports bind to IPv4 loopback. The Compose network resolves `backend` and `postgres` by service name. PostgreSQL has no published host port and receives its password through a mounted secret. FastAPI accepts loopback Host values and the exact `backend` service name. Browser requests with an Origin header must match the API's own origin. Streamlit sends its API key server-side. Port overrides affect host URLs only. This setup uses local HTTP, the mock CV matching provider, and the mock notification sink.

1. Open n8n and set up its local owner account if prompted. Use a demo address such as `owner@example.test` and a unique password. The owner setup is local and does not send an email.
2. Import all five JSON files from `.demo-workflows/`. The preparation script copies the tracked workflows and changes their API URLs to `http://backend:8000`.
3. Create and assign two n8n **Header Auth** credentials.

   | Header | Value source | Assign to |
   | --- | --- | --- |
   | `X-API-Key` | `.secrets/automation_key` | HTTP Request nodes in all five workflows |
   | `X-JobTrack-Webhook-Key` | `.secrets/webhook_key` | Webhook trigger nodes in the intake, interview, and rejection workflows |

4. Run **Manual test** in the reminder and weekly report workflows, then check **Automation activity** in Streamlit. The report covers the previous Monday through Sunday. Publish the webhook workflows to use their production endpoints with the [synthetic example payloads](n8n/examples/). Publish the reminder and report workflows if you want their UTC schedules active.

Webhook testing requires a request from the same machine. Workflow import, credentials, and publishing are local setup steps. The first build requires internet access to pull images and Python packages. Swagger UI also loads static assets from a CDN. None of the included workflows sends email.

### Stop, back up, and reset

- `docker compose stop` pauses the demo. Resume it with `docker compose up -d --wait`.
- `docker compose down` removes the containers and project network. The `postgres_data` and `n8n_data` volumes retain the demo database, n8n workflows, and n8n credentials across restarts.
- To back up both services, stop the frontend, API, and n8n first. Leave PostgreSQL running so `pg_dump` can read it. The commands below create a new timestamped backup directory. Keep the archives and a secure copy of the `.secrets/` directory private. The n8n encryption key is needed to recover its stored credentials.

  ```bash
  docker compose stop frontend backend n8n
  umask 077
  backup_dir="backups/$(date -u +%Y%m%dT%H%M%SZ)"
  mkdir -p "$backup_dir"
  docker compose exec -T postgres pg_dump -U jobtrack -d jobtrack -Fc > "$backup_dir/jobtrack-postgres.dump"
  docker compose run --rm --no-deps -T --entrypoint tar n8n -C /home/node/.n8n -czf - . > "$backup_dir/n8n-data.tgz"
  docker compose exec -T postgres pg_restore --list < "$backup_dir/jobtrack-postgres.dump"
  tar -tzf "$backup_dir/n8n-data.tgz"
  docker compose up -d --wait
  ```

- To erase the demo, run `docker compose down --volumes` from the demo project. This deletes both demo volumes, including any applications, owner account, workflows, and credentials you added. Keep `.secrets/`, then repeat startup, seeding, and n8n setup for a fresh demo. The native installation's `data/` directory is outside this Compose project.

### SQLite and PostgreSQL data

Compose initializes a fresh PostgreSQL 17 demo database and uses the synthetic seed above. It does not import the native `data/jobtrack.sqlite3` or the previous Compose SQLite volume (`jobtrack-demo_jobtrack_data` by default). Keep those files or volumes if you need that history. The native SQLite setup below can still open existing SQLite data with the original migrations. CSV export/import can transfer application fields between installations, but it does not carry saved descriptions, submission history, or automation receipts. Use only synthetic records in demos intended for sharing.

## Browser hosting

The repository includes [portfolio.py](portfolio.py), a Streamlit Community Cloud entry point. It gives each browser session a temporary SQLite database seeded with synthetic applications, runs the existing FastAPI routes in process, and offers a built-in fictional CV. CSV export, tracker edits, filtering, and mock scoring run in the sandbox. CSV and PDF uploads, n8n, and PostgreSQL are part of the local setup. Browser session state is disposable. To try the entry point locally, install the requirements and run `python -m streamlit run portfolio.py`.

[Streamlit Community Cloud](https://docs.streamlit.io/deploy/streamlit-community-cloud) is free and requires the repository owner to [authorize access to the GitHub repository](https://docs.streamlit.io/deploy/streamlit-community-cloud/get-started/connect-your-github-account). For deployment, choose this repository, branch `main`, and entry point `portfolio.py`. Select Python 3.13 and leave deployment secrets empty. Apps [sleep after 12 idle hours and are subject to resource limits](https://docs.streamlit.io/deploy/streamlit-community-cloud/manage-your-app). Visitors can wake a sleeping app.

Azure Container Apps offers a [monthly free consumption grant](https://azure.microsoft.com/en-us/pricing/details/container-apps/), with metered charges above it. The [Azure free account](https://azure.microsoft.com/en-us/pricing/purchase-options/azure-account) requires a payment card and its credits expire after 30 days. The local demo uses no cloud resources.

## Set up and run without Docker

Use Python 3.11 or newer. From the project folder, install dependencies and generate your local keys once. The command creates a private, Git-ignored file and refuses to overwrite an existing one.

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
(umask 077; set -C; python - <<'PY' > .env.local
from secrets import token_urlsafe

for name in ("JOBTRACK_API_KEY", "JOBTRACK_AUTOMATION_API_KEY", "JOBTRACK_WEBHOOK_KEY"):
    print(f"{name}={token_urlsafe(32)}")
PY
)
```

In the backend terminal, load the keys and start FastAPI.

```bash
set -a
source .env.local
set +a
python -m uvicorn jobtrack.api.main:app --host 127.0.0.1 --port 8000 --no-proxy-headers
```

In a second terminal, activate the same environment and start Streamlit.

```bash
source .venv/bin/activate
export JOBTRACK_API_KEY="$(sed -n 's/^JOBTRACK_API_KEY=//p' .env.local)"
python -m streamlit run app.py
```

On Windows PowerShell, create the environment with `py -3 -m venv .venv` and activate it in both terminals with `.\.venv\Scripts\Activate.ps1`. Generate distinct keys with `python -c "from secrets import token_urlsafe; print(token_urlsafe(32))"` and load them through your shell or secret manager. Streamlit needs `JOBTRACK_API_KEY`. The backend needs the same key and also accepts the optional `JOBTRACK_AUTOMATION_API_KEY` for n8n.

Open the [Streamlit dashboard](http://127.0.0.1:8501), [Swagger API docs](http://127.0.0.1:8000/docs), or [backend health check](http://127.0.0.1:8000/health). In Swagger, use **Authorize** with the application key. The backend creates `data/jobtrack.sqlite3` on the first API request. Set `JOBTRACK_DB_PATH` in the backend terminal to use a different database. If you change the API's port, set `JOBTRACK_API_URL` in the Streamlit terminal to the matching loopback address.

Every versioned API path requires `X-API-Key`. The application key can access the tracker and automation log. The optional distinct automation key can only invoke workflow actions. Set both keys to independently generated values. The health endpoint and OpenAPI documentation are available without a key. The API accepts loopback Host names by default and enforces same-origin requests when a browser sends an `Origin` header. `JOBTRACK_ALLOWED_HOSTS` can add exact comma-separated host names when required for a local n8n layout.

## Upgrade an existing database

Stop both app processes and copy the SQLite file before upgrading. Keep the existing file in place, reinstall dependencies with `python -m pip install -r requirements.txt`, load the API keys, and start the backend with the same database path. The backend applies pending migrations transactionally on its first request. Schema 5 adds submission history for weekly counts. Existing application IDs, fields, job descriptions, and workflow receipts are preserved.

## Architecture

```mermaid
flowchart LR
    Browser[Browser] <--> UI[Streamlit frontend]
    UI -->|Application key on loopback| API[FastAPI authentication and routes]
    Intake[Synthetic intake and inbox events] -->|Webhook credential| N8N[n8n webhooks and schedules]
    N8N -->|Scoped automation key| API
    API --> Service[Tracking service]
    API --> Automation[Automation service]
    Service --> Repo[SQLite repository and migrations]
    Repo <--> DB[(Local SQLite database)]
    Automation -->|Atomic application changes and execution logs| DB
    Automation --> MockDelivery[Mock reminders and reports]
    Service --> Match[PDF extraction and CV evidence scoring]
    Match --> Mock[Local mock provider]
    Match -->|Explicit consent for current provider| External[Optional external AI provider]
```

Only the backend opens SQLite or the external provider connection. Uploaded CV files are processed by the local backend and the extracted text and reports remain available in the Streamlit session. The backend stores application records and saved job descriptions in SQLite.

## API

The [OpenAPI document](http://127.0.0.1:8000/openapi.json) describes the request bodies, response schemas, and status codes. All paths in the table use the `/api/v1` prefix except `/health`.

| Method and path | Purpose |
| --- | --- |
| `GET /health` | Check API and database readiness. |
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
| `POST /automation/webhooks/applications`, `POST /automation/webhooks/status` | Ingest an application or process an interview or rejection event. |
| `POST /automation/reminders/run`, `POST /automation/reports/weekly` | Run reminder scans and generate weekly reports in mock delivery mode. |
| `GET /automation/activity`, `GET /automation/runs/{id}/attempts` | Read workflow outcomes and retry history with the application key. |

External matching requests also include `external_consent: true` and the `provider_destination` returned by `/cv/provider`. Errors use an `error` object containing a machine-readable `code`, a `message`, and a `fields` array for field validation details.

## Set up the n8n workflows

1. Start the authenticated JobTrack backend. In another terminal, start a local n8n instance. The workflow files target n8n 2.50 and use `http://127.0.0.1:8000` as the backend URL. [Install n8n with npm](https://docs.n8n.io/hosting/installation/npm/)

   ```bash
   N8N_LISTEN_ADDRESS=127.0.0.1 N8N_DIAGNOSTICS_ENABLED=false \
     N8N_VERSION_NOTIFICATIONS_ENABLED=false N8N_TEMPLATES_ENABLED=false \
     GENERIC_TIMEZONE=UTC npx n8n@2.50.22 start
   ```

2. Open the [local n8n editor](http://localhost:5678), complete local owner setup if prompted, and import each JSON file from [`n8n/workflows`](n8n/workflows/). Create two **Header Auth** credentials in n8n. [Workflow import](https://docs.n8n.io/hosting/cli-commands/#import-workflows-and-credentials) [Header Auth credentials](https://docs.n8n.io/integrations/builtin/credentials/httprequest/#using-header-auth)

   | Credential | Header name | Value | Assign to |
   | --- | --- | --- | --- |
   | JobTrack backend | `X-API-Key` | `JOBTRACK_AUTOMATION_API_KEY` | HTTP Request nodes in all five workflows |
   | JobTrack ingress | `X-JobTrack-Webhook-Key` | `JOBTRACK_WEBHOOK_KEY` | Webhook trigger nodes |

3. Use **Manual test** for either schedule workflow. Publish the workflows when you want active schedules and production webhook URLs. Reminders run daily at 09:00 UTC. Reports run Mondays at 09:00 UTC for the prior Monday through Sunday. [Schedule Trigger](https://docs.n8n.io/integrations/builtin/core-nodes/n8n-nodes-base.scheduletrigger/)
4. Send the synthetic application and inbox events in [`n8n/examples`](n8n/examples/) to the webhook URLs shown in n8n. Use the matching ingress header and `Content-Type: application/json`. Replace `application_id` in the interview and rejection examples with the ID returned by intake. Use the test URL while n8n is listening for a test event, or the `/webhook/` URL after publishing. [Webhook node](https://docs.n8n.io/integrations/builtin/core-nodes/n8n-nodes-base.webhook/)

| Workflow file | What it does |
| --- | --- |
| `application-ingestion.json` | Receives `jobtrack-applications` events and creates unique applications. |
| `interview-invitation.json` | Receives `jobtrack-interview` events and moves eligible applications to Interviewing. |
| `application-rejection.json` | Receives `jobtrack-rejection` events and moves eligible applications to Rejected. |
| `application-reminders.json` | Records a mock notification for each active deadline or follow-up due by tomorrow, including overdue dates. |
| `weekly-performance-report.json` | Records a mock report with applications submitted, current status counts for that cohort, and automated interview and rejection changes in the reporting week. |

**What counts as submitted.** A role counts once in the Monday–Sunday week of its recorded application date if it has ever been recorded in a status other than **Saved**. A saved-only role contributes zero even if it has an application date. Moving a saved role to **Applied**, receiving an interview, or recording a rejection supplies submission evidence. Later status changes, including moving the role back to **Saved**, preserve that evidence. The report uses the current application date, so corrections can move a submission to another week. Roles without a date stay out of dated counts. The dashboard's weekly chart uses the same rule.

**Historical limits.** The upgrade infers submission history from the existing status and successful automated status events. Older manual changes are unavailable for roles back in **Saved**. Reports capture the cohort's current statuses at generation time, and later edits leave the existing receipt intact. Rerunning a week that has a report from before this fix records one corrected snapshot. Later replays of the corrected report reuse that snapshot.

Workflow imports start inactive. Assign the credentials before running them. The workflow nodes use local HTTP requests, and reminder and report content appears in **Dashboard → Automation activity → Mock reminders and weekly reports**. To reproduce the historical examples, use a test database and POST `reminders.json` or `weekly-report.json` directly to their API paths with the automation key. Run the reminder example before applying the rejection event, since closed applications are excluded from reminders.

For example, after loading `.env.local` in your test terminal, send the sample intake event to the published workflow.

```bash
curl --fail-with-body --config - --json @n8n/examples/application.json \
  http://localhost:5678/webhook/jobtrack-applications <<EOF
header = "X-JobTrack-Webhook-Key: ${JOBTRACK_WEBHOOK_KEY}"
EOF
```

### Duplicates, retries, and execution history

- Keep `source` and `event_id` stable when retrying an intake or status event. The backend returns the original result for the same payload and responds with `409` when the same key is used for different data. Listing-level deduplication also catches submissions with different event IDs.
- Status events need an ISO 8601 timestamp with a timezone. The backend skips stale events and protects Offer, Withdrawn, and Rejected from automated transitions. Existing applications can still be edited in the tracker.
- The ledger deduplicates reminders by application, date, and reminder type, and reports by week. Change a deadline or follow-up date to make that occurrence eligible for a new reminder.
- n8n HTTP nodes make up to three attempts with a two-second delay. The backend records up to three attempts per accepted workflow action. A retryable failure returns `503`, and a rerun resumes unfinished actions. A reminder scan reports exhausted items in its failed count. Status and weekly-report triggers return `409` when their action reaches its limit.
- Automation activity shows outcomes, attempt counts, and replays. The attempts endpoint provides individual retry records. n8n execution-data saving is disabled in the exported workflows, and JobTrack keeps the audit history in SQLite.

```mermaid
sequenceDiagram
    participant N as n8n
    participant A as JobTrack API
    participant D as SQLite ledger
    N->>A: Authenticated event or schedule trigger
    A->>D: Begin transaction and check event key
    alt New or retryable action
        A->>D: Commit action outcome and attempt together
        A-->>N: Result or retryable error
    else Completed event with matching payload
        A->>D: Increment replay count
        A-->>N: Previously recorded result
    end
```

## Track applications

1. In **Applications**, open **Add application** and enter a company and job title. Location, salary, application URL, application date, deadline, personal notes, and follow-up date are optional.
2. Choose a status from Saved, Applied, Interviewing, Offer, Rejected, and Withdrawn. Salary accepts text such as `CAD 95,000–110,000`.
3. Use the search box to match company, job title, or location, and use the status filter to narrow the results.
4. Choose a record under **Manage an application** to edit it or confirm its deletion.

The dashboard shows every tracked role in its status counts. The weekly submission chart covers the current week and the previous seven weeks, starting each week on Monday. It counts dated submissions through today. Saved-only and undated roles still appear in the status counts.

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
python -m uvicorn jobtrack.api.main:app --host 127.0.0.1 --port 8000 --no-proxy-headers
```

External analysis requires a fresh consent checkbox for every run. When you consent, the backend sends the extracted CV text and saved job description to the displayed provider. The PDF file and its filename stay local. The provider handles submitted text according to its own data-retention terms. API keys stay in the backend process environment and authenticate requests through the Authorization header.

## Project structure

| Component | Purpose |
| --- | --- |
| `app.py` | Streamlit entry point. Provides navigation, application forms, the searchable workspace, and CSV controls. |
| `jobtrack/client.py` | Connects Streamlit to the local API and translates API errors for the interface. |
| `jobtrack/api/` | Routes, Pydantic contracts, error handlers, OpenAPI documentation, and health check. |
| `jobtrack/services.py` | Tracks applications, handles CSV transfers, manages descriptions, and enforces provider consent. |
| `jobtrack/automation/` | Executes workflow actions, records mock notifications and attempts, and renders automation activity. |
| `n8n/` | Importable workflow JSON and example application, status, reminder, and report data. |
| `compose.yaml`, `Dockerfile` | Loopback-only demo services, health checks, mounted credentials, and named data volumes. |
| `demo/`, `portfolio.py` | Synthetic application records, workflow preparation, and the isolated browser sandbox. |
| `jobtrack/dashboard.py` | Displays KPI cards, the status distribution, and the weekly application chart. |
| `jobtrack/models.py` | Defines typed application records, statuses, and shared input validation. |
| `jobtrack/database.py`, `jobtrack/repository.py` | Connects to SQLite or PostgreSQL, reads and writes records, runs searches and statistics queries, and applies duplicate checks during writes. |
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

### Portfolio release verification

The suite passed **235 tests** in the Docker backend with a real PostgreSQL 17 test schema. The PostgreSQL test checks concurrent duplicate prevention, Unicode search, updates and deletion, CSV export, job descriptions, dashboard statistics, and the automation ledger. GitHub Actions also runs the test suite with PostgreSQL on Linux. For a native test run without a test database, the PostgreSQL case is skipped. Set `JOBTRACK_TEST_POSTGRES_DSN` to a disposable database where the test user can create a schema to include it.

On Docker Desktop for Apple Silicon, the four services reached healthy status from a clean start. Real n8n accepted authenticated intake, replayed duplicates, processed an interview and a rejection, and manually ran the reminders and weekly report. The live Streamlit dashboard displayed the resulting activity. A PostgreSQL archive restored into a separate test database. JobTrack records and n8n credentials persisted after container recreation. Cron timing and additional host platforms remain unverified.

### v0.5 review verification

**Real local n8n.** Tested n8n 2.50.22 on Node.js 24.24 with a fresh SQLite test database and a separate `N8N_USER_FOLDER`. All five supplied workflows were imported. The HTTP Request nodes used the scoped backend key and the three Webhook nodes used the separate ingress credential. For this test, only credential bindings and the local backend port were changed in the imported copies. After publishing the webhooks, allow a short time for n8n to register their production URLs. If using the n8n CLI to run a manual trigger while the editor server is running, give the CLI a separate `N8N_RUNNERS_BROKER_PORT`.

| Check | Observed result |
| --- | --- |
| Application intake and replay | The webhook rejected an unauthenticated request. Authorized intake created the role. Replaying the same event returned the same execution and application IDs, with one application write. |
| Interview and rejection webhooks | The submitted role moved from Applied to Interviewing to Rejected. |
| Deadline and follow-up | The imported reminder workflow's manual trigger recorded one deadline reminder and one follow-up. |
| Temporary failure | The first reminder request returned HTTP 503. n8n retried it. The deadline recorded a successful second attempt, and the already-recorded follow-up was replayed without duplication. |
| Weekly report | The imported report workflow's manual trigger recorded one submission, zero Saved-only roles in the cohort, one currently Rejected application, one interview, and one rejection. |
| Dashboard activity | Streamlit displayed seven successful execution rows. The dashboard test also verified the reminder attempt counts and weekly report row against the live API. |

**Mocked checks.** Notification delivery used the local mock sink. The retry test injected one transient deadline delivery failure through a test-only notifier, while the HTTP response, n8n retry, and SQLite attempt history were real. The scheduled workflows were exercised through their manual triggers. The full Python suite passed **228 tests**, including submission history, migration and old report replay coverage, and the existing automation regressions. All test writes went to disposable databases using synthetic records. No email was sent.

## Matching evaluation

Run `python -m evaluation.evaluate_matching` to reproduce the results. The local mock extracts requirements from synthetic descriptions. Citation replay exercises the same evidence checks with fixed, sometimes misleading provider quotes. Both paths run locally, and the evaluation measures behavior on the provided examples.

| Synthetic set | Local mock exact rating | Citation replay exact rating | Unsupported full-credit ratings per path |
| --- | --- | --- | --- |
| Core regression cases | 38/38 | 38/38 | 0/29 |
| Challenge cases | 10/12 | 10/12 | 0/7 |

Before the fix, full-credit versus other accuracy on the 38 core cases was 17/38 for the mock and 9/38 for citation replay. They awarded unsupported full credit on 15/29 and 29/29 cases, respectively. The two remaining challenge misses are conservative false negatives for **Dockerized** and a PostgreSQL administrator description expressed as a role noun. Treat these results as measurements on the synthetic examples. Accuracy on real CVs and live provider extraction remains unmeasured.
