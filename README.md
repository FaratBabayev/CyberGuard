# CyberGuard — AI-Powered Security Log Analyzer

CyberGuard analyzes security log files. You upload a `.log` or `.txt` file; the backend parses it, finds suspicious patterns with fixed detection rules, stores events and incidents in PostgreSQL and shows them on a web dashboard. Google Gemini can explain an incident and summarize an analysis, using only sanitized facts. Telegram alerts tell the team about Critical incidents and system problems, and a separate health checker watches the backend.

CSCI 3509 Introduction to Software Engineering, ADA University — team Digital Defenders.

| Team member | Area |
|---|---|
| Farat Babayev | Frontend dashboard (HTML, CSS, JavaScript), frontend/backend integration |
| Elgun Atayev | Backend REST API (FastAPI), PostgreSQL, upload, parsing, detection, incidents |
| Farid Guliyev | Gemini AI, Telegram alerts, monitoring, health checker, integration testing |

## Contents

1. [Features](#features)
2. [Technology](#technology)
3. [Project structure](#project-structure)
4. [Setup](#setup)
5. [Configuration](#configuration)
6. [Run the integrated application](#run-the-integrated-application)
7. [Run and test each part](#run-and-test-each-part)
8. [API](#api)
9. [Security and privacy](#security-and-privacy)
10. [Demo script](#demo-script)
11. [Known limitations](#known-limitations)
12. [Documents](#documents)

## Features

- **Upload** `.log` / `.txt` files up to 5 MB, with clear reasons when a file is rejected.
- **Parsing** of three formats (authentication syslog, application errors, web access logs). Unreadable lines are skipped and counted. See [LOG_FORMATS.md](LOG_FORMATS.md).
- **Detection rules**: failed login bursts, a successful login after failures, repeated application errors, repeated HTTP 5xx errors. Severity Low / Medium / High / Critical.
- **Sign-in and roles**: every API call checks the user on the server. **Analysts** upload files, change statuses and ask the AI; **viewers** only read. Sessions use an HttpOnly cookie; passwords are stored as scrypt hashes.
- **Dashboard**: statistics, incident list with filters, incident details with evidence, status changes (Open / Investigating / Resolved), analysis history. Works from 360 px to 1920 px wide.
- **AI** (optional): incident explanations and analysis summaries from Gemini, checked against output rules. If the answer fails, a labelled rule-based text is shown instead (see [AI_DESIGN.md](AI_DESIGN.md)). Everything keeps working without AI.
- **Alerts and monitoring**: six metrics (API response time, error rate, failed health checks, Critical incidents per hour, AI latency, AI fallback rate) with thresholds and reasons, shown in the **System health** panel and sent to Telegram as `[ALERT]` / `[RESOLVED]` messages that name the runbook section. See [MONITORING.md](MONITORING.md) and [RUNBOOK.md](RUNBOOK.md).

## Technology

HTML, CSS, vanilla JavaScript · Python 3.12+ · FastAPI · PostgreSQL 16+ (psycopg 3, plain SQL) · Google Gemini API · Telegram Bot API · Python logging · pytest.

## Project structure

```
CyberGuard/
├── backend/
│   ├── app/
│   │   ├── main.py            FastAPI app: routes, error handling, serves the frontend
│   │   ├── config.py          settings from environment variables / .env
│   │   ├── routes/            HTTP endpoints (health, auth, analyses, incidents, stats)
│   │   ├── auth/              password hashing, sessions, role checks (D-16)
│   │   ├── services/          upload checks, parsing, detection rules, queries
│   │   ├── repositories/      SQL for each table
│   │   ├── ai/                Gemini client, sanitized payloads, explanations, summaries
│   │   └── alerts/            Telegram sender, alert rules, 10-minute cooldown
│   └── tests/                 automated tests (pytest)
├── database/                  schema.sql and init_db.py
├── frontend/                  index.html, analyses.html, incident.html, css/, js/
├── monitoring/                health_checker.py (separate process)
├── samples/                   sample log files and expected results
├── scripts/                   security_check.py (secret scan), manage_users.py (create users)
├── .env.example               all settings, secrets left empty
└── *.md                       documentation (see Documents)
```

## Setup

Commands are for Windows PowerShell. You need **Python 3.12+** and **PostgreSQL 16+** (pgAdmin is included in the PostgreSQL installer).

1. **Virtual environment** (from the project folder):
   ```powershell
   py -m venv .venv
   .venv\Scripts\Activate.ps1
   ```
   If PowerShell blocks the script: `Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass`, then activate again. Activate the environment in every new terminal.

2. **Packages** (`requirements-dev.txt` adds pytest):
   ```powershell
   python -m pip install -r requirements-dev.txt
   ```

3. **Settings file.** Copy the example, then put your PostgreSQL password into `DATABASE_URL` and `TEST_DATABASE_URL` (between `:` and `@`):
   ```powershell
   copy .env.example .env
   notepad .env
   ```
   `.env` is git-ignored. Never commit it. A password with `@ # / :` breaks the URL; use letters and digits.

4. **Databases.** In pgAdmin (Query Tool) or psql:
   ```sql
   CREATE DATABASE cyberguard;
   CREATE DATABASE cyberguard_test;
   ```

5. **Tables** (safe to run again; also upgrades older databases):
   ```powershell
   python database\init_db.py
   ```

6. **Create users** (D-16). There are no default accounts. Create at least one analyst and one viewer; each command asks for the password twice (at least 12 characters, hidden while typing):
   ```powershell
   python scripts\manage_users.py create --username analyst1 --role analyst
   python scripts\manage_users.py create --username viewer1 --role viewer
   python scripts\manage_users.py list
   ```
   Other commands: `set-role`, `reset-password`, `disable` (also signs the user out), `enable`. Never put passwords in files, slides or chat.

7. **Check:**
   ```powershell
   python -m pytest
   ```
   Expected: all tests pass, 1 skipped (the optional live Gemini test).

## Configuration

All settings come from environment variables or `.env` (FR-29). Secrets are never written in code, logs or the frontend.

| Variable | Required | Default / example | Purpose |
|---|---|---|---|
| `DATABASE_URL` | yes | `postgresql://postgres:PASSWORD@127.0.0.1:5432/cyberguard` | Main database |
| `TEST_DATABASE_URL` | for tests | `.../cyberguard_test` | Test database; its name must end with `_test` |
| `LOG_LEVEL` | no | `INFO` | `DEBUG`, `INFO`, `WARNING` or `ERROR` |
| `MAX_UPLOAD_MB` | no | `5` | Upload limit (FR-02b) |
| `GEMINI_API_KEY` | for AI | empty | From Google AI Studio. Empty = AI shows "not configured" |
| `GEMINI_MODEL` | for AI | `gemini-3.5-flash-lite` | Model code |
| `AI_TIMEOUT_SECONDS` | no | `20` | Wait for Gemini before giving up (FR-21) |
| `TELEGRAM_BOT_TOKEN` | for alerts | empty | From @BotFather. Empty = alerts are only logged |
| `TELEGRAM_CHAT_ID` | for alerts | empty | Team group ID (starts with `-`) |
| `SESSION_HOURS` | no | `8` | Hours until a session ends (D-16) |
| `COOKIE_SECURE` | no | `false` | `true` adds the cookie `Secure` flag; use it behind HTTPS |
| `HEALTH_CHECK_URL` | health checker | `http://127.0.0.1:8001/health` | Backend address to watch |
| `HEALTH_CHECK_INTERVAL_SECONDS` | health checker | `60` | Time between checks (FR-25) |

**Getting the Telegram values:** message @BotFather, send `/newbot` and copy the token. Add the bot to your team group, send `/start@YourBotName` there, open `https://api.telegram.org/bot<TOKEN>/getUpdates` in a browser and copy the number after `"chat":{"id":`.

## Run the integrated application

1. **Backend and dashboard** (one server serves both):
   ```powershell
   python -m uvicorn backend.app.main:create_app --factory --reload --port 8001
   ```
   Open **http://127.0.0.1:8001/** for the dashboard and http://127.0.0.1:8001/docs for the API.
   The project uses port **8001** everywhere (8000 is blocked on the demo laptop).

2. **Health checker** in a second terminal (ideally on a second computer, D-08):
   ```powershell
   python -m monitoring.health_checker
   python -m monitoring.health_checker --url http://192.168.1.20:8001/health --interval 10
   ```
   To reach the backend from another computer, start it with `--host 0.0.0.0` and allow the port in the firewall.

3. Logs are written to the console and to `logs/cyberguard.log`.

## Run and test each part

Run all tests with `python -m pytest`. Each part can also be run on its own:

**Frontend — Farat**
```powershell
python -m pytest backend/tests/test_frontend.py backend/tests/test_integration_api.py
```
Then follow [frontend/MANUAL_TEST_CHECKLIST.md](frontend/MANUAL_TEST_CHECKLIST.md) in the browser (uploads, filters, status, history, 360 px, XSS sample).

**Backend — Elgun**
```powershell
python -m pytest backend/tests/test_config.py backend/tests/test_db.py backend/tests/test_health.py backend/tests/test_upload.py backend/tests/test_parser.py backend/tests/test_events_storage.py backend/tests/test_detection.py backend/tests/test_api_queries.py
```
Manual check: upload each file from `samples/` in http://127.0.0.1:8001/docs and compare with the expected numbers in [samples/README.md](samples/README.md).

**AI, alerts and monitoring — Farid**
```powershell
python -m pytest backend/tests/test_sanitizer.py backend/tests/test_ai_explanations.py backend/tests/test_ai_fallback.py backend/tests/test_alerts.py backend/tests/test_cooldown.py backend/tests/test_health_checker.py
```
Live Gemini check (uses the key in `.env`, sends one made-up incident):
```powershell
$env:CYBERGUARD_LIVE_AI="1"; python -m pytest backend/tests/test_ai_live.py -v -s
```
Live Telegram check: upload `samples/auth_sample.log` → 2 Critical alerts arrive. Stop the backend while the health checker runs → `[ALERT]` after 3 failed checks, `[OK]` after restart.

**Whole system and security — all**
```powershell
python -m pytest backend/tests/test_e2e.py backend/tests/test_security.py
python scripts\security_check.py
```

## API

All responses use one envelope: `{"success": true, "message": ..., "data": ..., "meta"?: ...}` or `{"success": false, "error": {"code": ..., "message": ..., "details"?: [...]}}`. Field names are camelCase. Interactive documentation: `/docs`.

Every `/api/v1` route except sign-in requires a signed-in user (401 `UNAUTHENTICATED` otherwise). Routes marked **analyst** answer 403 `FORBIDDEN` to a viewer. `/health`, `/docs` and the pages themselves are public.

| Method | Path | Purpose | FR |
|---|---|---|---|
| GET | `/health` | Backend and database status (503 when the database is down); public | FR-24 |
| POST | `/api/v1/auth/login` | Body `{"username", "password"}`; sets the `cg_session` cookie; 401 `INVALID_CREDENTIALS`, 429 `TOO_MANY_ATTEMPTS` | SEC-01 |
| POST | `/api/v1/auth/logout` | Ends the session on the server | SEC-01 |
| GET | `/api/v1/auth/me` | Current user `{username, role}` | SEC-01 |
| POST | `/api/v1/analyses` | **analyst** · Upload a log file (form field `file`) | FR-01–FR-09b, FR-16 |
| GET | `/api/v1/analyses` | Previous analyses, newest first (`page`, `limit`) | FR-17 |
| GET | `/api/v1/analyses/{id}` | One analysis with its incidents | FR-17 |
| GET / POST | `/api/v1/analyses/{id}/summary` | Saved / new AI summary (POST: **analyst**) | FR-19 |
| GET | `/api/v1/incidents` | Incident list (`severity`, `status`, `analysisId`, `page`, `limit`) | FR-10, FR-13 |
| GET | `/api/v1/incidents/{id}` | Incident details and evidence (`evidencePage`) | FR-10 |
| PATCH | `/api/v1/incidents/{id}/status` | **analyst** · Body `{"status": "Open" \| "Investigating" \| "Resolved"}` | FR-11 |
| GET / POST | `/api/v1/incidents/{id}/explanation` | Saved / new AI explanation (POST: **analyst**) | FR-18 |
| GET | `/api/v1/dashboard/stats` | Dashboard numbers (`analysisId` optional) | FR-12 |

**Upload responses:** `201` with `analysisId`, `totalLines`, `parsedEvents`, `skippedLines`, `skippedLineNumbers` (first 10), `suspiciousEvents`, `incidentCount`, `incidentCounts`, `criticalIncidentIds`. Errors: 415 `UNSUPPORTED_FILE_TYPE`, 413 `FILE_TOO_LARGE`, 400 `EMPTY_FILE` / `NOT_TEXT_FILE`, 422 `NO_RECOGNIZABLE_EVENTS` (nothing saved), 503 `DATABASE_UNAVAILABLE`.

**Detection rules:**

| Rule | Incident type | Condition | Severity |
|---|---|---|---|
| FR-06a | `FAILED_LOGIN_BURST` | 5+ failed logins from one IP within 2 minutes | by count (below) |
| FR-06b | `REPEATED_APP_ERROR` | 5+ identical normalized application errors within 5 minutes | by count |
| FR-06c | `REPEATED_SERVER_ERROR` | 5+ HTTP 5xx for one endpoint within 5 minutes | by count |
| FR-06d | `LOGIN_SUCCESS_AFTER_FAILURES` | a successful login after 5+ failures from the same IP within 2 minutes | always Critical |

Severity by the largest number of events in one window (FR-09a): **5–9 Low, 10–19 Medium, 20–49 High, 50+ Critical**. `peakCount` is that number; `evidenceCount` is every event of the burst.

## Security and privacy

- **Sign-in (D-16):** the session token lives only in an HttpOnly, SameSite=Strict cookie (JavaScript cannot read it); the database stores its SHA-256 and scrypt password hashes, never the password. 5 failed sign-ins per username and IP in 15 minutes → 429. State-changing requests from another website's `Origin` are refused. Roles are checked on the server for every route (`test_authorization.py`).
- **Secrets** only in `.env` (git-ignored). `python scripts\security_check.py` scans the project for tokens, keys and passwords before a commit.
- **Gemini** receives only a sanitized payload: rule, counts, time window, severity, masked IP (`203.0.x.x`), normalized error message. Never the file, raw lines or usernames; a final check refuses to send if a username is still present (FR-20).
- **Uploads** are saved under a random name, checked while reading and deleted afterwards. Raw lines are never stored (FR-16).
- **Browser:** log content is always shown as text (no `innerHTML`), each page has a Content Security Policy, and responses carry `nosniff`, `X-Frame-Options: DENY` and `no-referrer`.
- **Errors:** users see a generic message; details and stack traces go to the log only.
- Full checklist with evidence: [TEST_REPORT.md](TEST_REPORT.md).

## Demo script

About 8 minutes. Before the demo: empty database (`TRUNCATE analyses RESTART IDENTITY CASCADE;`), backend running, health checker running on the second laptop, Telegram group open on a phone.

1. **Farat:** open the dashboard, show the empty state and the phone layout (developer tools, 360 px).
2. **Elgun:** upload a `.pdf` → rejected with a reason. Upload `samples/mixed_with_invalid_lines.log` → 6 parsed, 6 skipped with line numbers.
3. **Elgun:** upload `samples/auth_sample.log` → 3 incidents (2 Critical). Explain the rules and severity levels.
4. **Farid:** show the 2 Telegram Critical alerts that just arrived.
5. **Farat:** open the Critical "Failed login burst" incident: evidence, peak count, change status to Investigating; the dashboard updates.
6. **Farid:** click **Explain with AI**, then **Summarize with AI** on the analysis page. Explain what is (and is not) sent to Gemini.
7. **Farat:** upload `samples/xss_test.log` and open its incident: the `<script>` usernames are shown as text.
8. **Farid:** stop the backend → after 3 failed checks the health checker sends `[ALERT]`; restart → `[OK]`.
9. **All:** run `python -m pytest` and `python scripts\security_check.py`.

## Known limitations

- **Upload spooling.** The 5 MB limit is enforced while the file is read. If the `Content-Length` header is missing or wrong, the framework may write the whole request to a temporary file before the limit stops it; that file is still deleted.
- **Syslog year and timezone.** Syslog lines have no year or timezone: CyberGuard uses the upload year and reads times as UTC. Web access lines carry their own offset.
- **Three log formats only.** Other lines are skipped and counted. Lines over 4096 characters are skipped.
- **Stored data.** Extracted fields (including usernames and messages) are stored in the local database; raw lines are not.
- **Detection windows** are inclusive: events exactly 2 minutes (or 5 minutes) apart are in the same window. One burst is one incident.
- **Normalization** hides numbers, IPs, e-mails, UUIDs, hex IDs and every username seen in the same analysis. One-letter usernames are not hidden.
- **AI text can be wrong**; the dashboard says so. AI is optional and needs internet access and an API key.
- **Alert counters** for HTTP 500 errors and AI failures are kept in memory and restart with the backend. The once-per-incident rule for Critical alerts is stored in the database.
- **Sign-in limits.** The failed-attempt counter is kept in memory and resets when the backend restarts. There is no self-service password reset: an analyst with shell access uses `manage_users.py reset-password`. Use HTTPS (and `COOKIE_SECURE=true`) if CyberGuard is reached over a network you do not trust.
- **Security headers** are not added to unhandled 500 responses, which only contain a generic message.

## Documents

| File | Content |
|---|---|
| [DEVELOPMENT_PLAN.md](DEVELOPMENT_PLAN.md) | Phases, owners, decisions and what changed from the plan |
| [REQUIREMENTS_TRACEABILITY.md](REQUIREMENTS_TRACEABILITY.md) | FR-01 to FR-29: implementation, tests, status |
| [TEAM_COMMIT_PLAN.md](TEAM_COMMIT_PLAN.md) | Work split into small commits per phase and owner |
| [TEST_REPORT.md](TEST_REPORT.md) | Test results, security checklist, open items |
| [LOG_FORMATS.md](LOG_FORMATS.md) | The three supported log formats |
| [IMPLEMENTATION_ROADMAP.md](IMPLEMENTATION_ROADMAP.md) | The original roadmap written at the start |
| [frontend/MANUAL_TEST_CHECKLIST.md](frontend/MANUAL_TEST_CHECKLIST.md) | Browser test steps |
| [samples/README.md](samples/README.md) | What each sample file contains and should produce |
| [USE_CASES.md](USE_CASES.md) | Six use cases with the demo step that shows each |
| [AI_DESIGN.md](AI_DESIGN.md) | Why and how the AI is used: sanitizer, output rules, retry, fallback |
| [AI_EVALUATION.md](AI_EVALUATION.md) | Measured AI output quality on a 32-case test set |
| [AI_USE_DISCLOSURE.md](AI_USE_DISCLOSURE.md) | How AI tools were used to build the project (draft for the team to complete) |
| [MONITORING.md](MONITORING.md) | The six metrics, thresholds, reasons and alert flow |
| [RUNBOOK.md](RUNBOOK.md) | What to do for each alert (RB-01 to RB-09) and how to trigger it live |
| [PRESENTATION_OUTLINE.md](PRESENTATION_OUTLINE.md) | The 10-minute talk: who speaks when, and which demo proves each claim |
