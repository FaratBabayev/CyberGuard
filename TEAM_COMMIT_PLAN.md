# Team Commit Plan

How the work was split into small commits, per phase and owner. Each phase was built on its own branch and merged into `main` with a pull request after `python -m pytest` passed. The GitHub history is the actual record; some commit messages there differ slightly from this plan.

Rules used for every commit:

- One logical change per commit, made by the owner of that change.
- Message format `type(scope): what changed` — `feat`, `fix`, `test`, `docs`, `chore`.
- Before committing: the changed-file list matches the plan, the tests pass, `python scripts\security_check.py` is clean, and `.env` is never staged.

## Phase 1 — Analysis and architecture (all)

| # | Commit | Owner | Files |
|---|---|---|---|
| 1 | `chore: add .gitignore for Python, env files and local tooling` | Elgun | `.gitignore` |
| 2 | `docs: add implementation roadmap` | Elgun, Farid, Farat | `IMPLEMENTATION_ROADMAP.md` |

## Phase 2 — Project structure and PostgreSQL (Elgun, Farid)

| # | Commit | Owner | Files |
|---|---|---|---|
| 1 | `chore: add .env.example and Python requirements` | Elgun | `.env.example`, `requirements.txt`, `requirements-dev.txt`, `pytest.ini` |
| 2 | `feat(config): load settings from environment` | Elgun | `backend/app/config.py`, `backend/tests/test_config.py` |
| 3 | `feat(db): add PostgreSQL schema, init script and connection helper` | Elgun | `database/schema.sql`, `database/init_db.py`, `backend/app/db.py`, `backend/tests/conftest.py`, `backend/tests/test_db.py` |
| 4 | `feat(logging): configure console and file logging` | Elgun | `backend/app/logging_config.py` |
| 5 | `feat(app): add error and response helpers` | Elgun | `backend/app/errors.py`, `backend/app/responses.py` |
| 6 | `feat(health): add app factory and GET /health with database status` | Farid | `backend/app/main.py`, `backend/app/routes/health.py`, `backend/tests/test_health.py` |

## Phase 3 — Upload and validation (Elgun)

| # | Commit | Files |
|---|---|---|
| 1 | `feat(config): add upload size limit and upload folder settings` | `requirements.txt`, `backend/app/config.py`, `backend/tests/test_config.py` |
| 2 | `feat(upload): validate extension, 5 MB size limit and text content` | `backend/app/services/upload_validator.py` |
| 3 | `feat(upload): store uploads under random temp names and always delete them` | `backend/app/services/upload_service.py` |
| 4 | `feat(api): add POST /api/v1/analyses upload endpoint` | `backend/app/routes/analyses.py`, `backend/app/main.py` |
| 5 | `test(upload): cover file type, size limits and temp file cleanup` | `backend/tests/test_upload.py` |

## Phase 4 — Log parsing (Elgun)

| # | Commit | Files |
|---|---|---|
| 1 | `feat(db): add http_method and component columns to parsed events` | `database/schema.sql` |
| 2 | `feat(parser): parse auth, application error and web access log lines` | `backend/app/services/log_formats.py` |
| 3 | `feat(parser): read uploads line by line and count skipped lines` | `backend/app/services/parser.py` |
| 4 | `chore(samples): add sample log files for testing` | `samples/` |
| 5 | `test(parser): cover all formats, skipped and blank lines` | `backend/tests/test_parser.py` |
| 6 | `feat(db): add repositories for analyses and parsed events` | `backend/app/repositories/` |
| 7 | `feat(analysis): parse and save uploads in one transaction` | `backend/app/services/analysis_service.py` |
| 8 | `feat(api): return analysis ID and parsing counts from upload` | `backend/app/routes/analyses.py`, `backend/tests/test_upload.py` |
| 9 | `test(db): verify stored events and that raw lines are never saved` | `backend/tests/test_events_storage.py` |

## Phase 5 — Detection rules (Elgun)

| # | Commit | Files |
|---|---|---|
| 1 | `feat(db): add incident evidence links and detection columns` | `database/schema.sql`, `backend/tests/conftest.py`, `backend/tests/test_db.py` |
| 2 | `feat(detection): map occurrence counts to severity levels` | `backend/app/services/severity.py` |
| 3 | `feat(detection): find bursts with inclusive sliding time windows` | `backend/app/services/burst_windows.py` |
| 4 | `feat(detection): normalize error messages and endpoints` | `backend/app/services/normalizer.py` |
| 5 | `feat(detection): add the four detection rules` | `backend/app/services/detection_rules.py` |
| 6 | `test(detection): cover rules, window edges, severity and normalization` | `backend/tests/test_detection.py` |
| 7 | `feat(db): store incidents, evidence links and suspicious flags` | `backend/app/repositories/incidents_repo.py`, `events_repo.py` |
| 8 | `feat(analysis): run detection on upload and return incident counts` | `backend/app/services/analysis_service.py`, `backend/app/routes/analyses.py` |
| 9 | `test(db): verify detected incidents for each sample file` | `backend/tests/test_events_storage.py`, `samples/README.md` |

## Phase 6 — Incidents, statistics, history (Elgun)

| # | Commit | Files |
|---|---|---|
| 1 | `chore: add .gitignore for env files, venv and caches` | `.gitignore` |
| 2 | `feat(db): track when an incident status was last changed` | `database/schema.sql` |
| 3 | `feat(db): add queries for analysis history and incidents` | `backend/app/repositories/analyses_repo.py`, `incidents_repo.py` |
| 4 | `feat(db): add dashboard statistics queries` | `backend/app/repositories/stats_repo.py` |
| 5 | `feat(api): add filter validation and pagination for list queries` | `backend/app/services/query_service.py` |
| 6 | `feat(api): add GET /api/v1/dashboard/stats` | `backend/app/routes/stats.py` |
| 7 | `feat(api): add incident endpoints, status update and analysis history` | `backend/app/routes/incidents.py`, `backend/app/routes/analyses.py` |
| 8 | `test(api): cover filters, pagination, status updates and dashboard stats` | `backend/tests/test_api_queries.py` |

## Phase 7 — Frontend (Farat, Elgun)

| # | Commit | Owner | Files |
|---|---|---|---|
| 1 | `feat(frontend): add responsive base styles` | Farat | `frontend/css/styles.css` |
| 2 | `feat(frontend): add safe DOM and formatting helpers` | Farat | `frontend/js/utils.js` |
| 3 | `feat(frontend): add API client for the backend` | Farat | `frontend/js/api.js` |
| 4 | `feat(frontend): add dashboard statistics` | Farat | `frontend/index.html`, `frontend/js/dashboard.js` |
| 5 | `feat(frontend): add log upload with result summary` | Farat | `frontend/js/upload.js` |
| 6 | `feat(frontend): add incident list with filters and pagination` | Farat | `frontend/js/incidents.js` |
| 7 | `feat(frontend): add incident details, evidence and status change` | Farat | `frontend/incident.html`, `frontend/js/incident-detail.js` |
| 8 | `feat(frontend): add analysis history pages` | Farat | `frontend/analyses.html`, `frontend/js/analyses.js` |
| 9 | `feat(app): serve the frontend from FastAPI` | Elgun | `backend/app/main.py` |
| 10 | `test(frontend): check pages, assets and XSS-safe JavaScript` | Farat | `backend/tests/test_frontend.py` |

## Phase 8 — Integration (Farid, Farat)

| # | Commit | Owner | Files |
|---|---|---|---|
| 1 | `test(samples): add XSS sample log for dashboard safety checks` | Farid | `samples/xss_test.log`, `samples/README.md` |
| 2 | `test(integration): cover upload-to-dashboard flows and API contract` | Farid | `backend/tests/test_integration_api.py` |
| 3 | `docs(frontend): add manual browser test checklist` | Farat | `frontend/MANUAL_TEST_CHECKLIST.md` |

## Phase 9 — Gemini AI (Farid, Elgun, Farat)

| # | Commit | Owner | Files |
|---|---|---|---|
| 1 | `feat(db): store AI outputs and count evidence for AI payloads` | Elgun | `backend/app/repositories/ai_repo.py` |
| 2 | `feat(api): add AI explanation and summary endpoints` | Elgun | `backend/app/routes/incidents.py`, `routes/analyses.py`, `backend/app/main.py` |
| 3 | `feat(ai): add Gemini settings and httpx dependency` | Farid | `requirements.txt`, `requirements-dev.txt`, `.env.example`, `backend/app/config.py` |
| 4 | `feat(ai): add Gemini REST client with timeout and error handling` | Farid | `backend/app/ai/__init__.py`, `backend/app/ai/gemini_client.py` |
| 5 | `feat(ai): build sanitized AI payloads without usernames or raw lines` | Farid | `backend/app/ai/sanitizer.py` |
| 6 | `feat(ai): add incident explanations and analysis summaries` | Farid | `backend/app/ai/runner.py`, `explanations.py`, `summaries.py` |
| 7 | `test(ai): prove AI payloads contain no private data` | Farid | `backend/tests/ai_fakes.py`, `backend/tests/test_sanitizer.py` |
| 8 | `test(ai): cover explanations, summaries and AI failure handling` | Farid | `test_ai_explanations.py`, `test_ai_fallback.py`, `test_ai_live.py` |
| 9 | `feat(frontend): add AI API calls and AI panel helper` | Farat | `frontend/js/api.js`, `frontend/js/utils.js` |
| 10 | `feat(frontend): add AI explanation and summary panels` | Farat | `incident.html`, `incident-detail.js`, `analyses.html`, `analyses.js`, `styles.css` |

## Phase 10 — Telegram alerts and monitoring (Farid, Elgun)

| # | Commit | Owner | Files |
|---|---|---|---|
| 1 | `feat(db): record sent alerts, one Critical alert per incident` | Elgun | `backend/app/repositories/alerts_repo.py` |
| 2 | `feat(api): trigger alerts for Critical incidents, 500 errors and AI failures` | Elgun | `backend/app/errors.py`, `main.py`, `routes/analyses.py`, `routes/incidents.py` |
| 3 | `feat(alerts): add Telegram and health checker settings` | Farid | `.env.example`, `backend/app/config.py` |
| 4 | `feat(alerts): add Telegram sender that never logs the token` | Farid | `backend/app/alerts/__init__.py`, `telegram.py` |
| 5 | `feat(alerts): add 10-minute cooldown for operational alerts` | Farid | `backend/app/alerts/cooldown.py`, `backend/tests/test_cooldown.py` |
| 6 | `feat(alerts): add alert rules for Critical incidents, 500 bursts and AI failures` | Farid | `backend/app/alerts/rules.py`, `backend/app/ai/runner.py`, `explanations.py`, `summaries.py` |
| 7 | `feat(monitoring): add separate health checker with Telegram alerts` | Farid | `monitoring/__init__.py`, `monitoring/health_checker.py` |
| 8 | `test(alerts): cover alert rules, cooldowns and the health checker` | Farid | `backend/tests/test_alerts.py`, `test_health_checker.py` |

## Phase 11 — Integration testing and security (Elgun, Farid)

| # | Commit | Owner | Files |
|---|---|---|---|
| 1 | `feat(security): add browser hardening headers to responses` | Elgun | `backend/app/main.py` |
| 2 | `feat(security): add secret scanner and mark fake test credentials` | Elgun | `scripts/security_check.py`, `backend/tests/test_config.py` |
| 3 | `fix(tests): run alert jobs immediately in tests to avoid deadlocks` | Farid | `backend/app/alerts/rules.py`, `backend/tests/conftest.py` |
| 4 | `test(security): cover secrets, traversal, injection, uploads and error responses` | Farid | `backend/tests/test_security.py` |
| 5 | `test(e2e): cover the full flow from upload to dashboard, with AI up and down` | Farid | `backend/tests/test_e2e.py` |
| 6 | `docs: add test report with security checklist and open items` | Farid | `TEST_REPORT.md` |

## Phase 12 — Documentation and final package (all)

| # | Commit | Owner | Files |
|---|---|---|---|
| 1 | `docs: add supported log formats reference` | Elgun | `LOG_FORMATS.md`, `samples/README.md` |
| 2 | `docs: add requirements traceability for FR-01 to FR-29` | Elgun | `REQUIREMENTS_TRACEABILITY.md` |
| 3 | `docs: add README with setup, run, test and demo instructions` | Farat | `README.md` |
| 4 | `docs: add final development plan and team commit plan` | Farat | `DEVELOPMENT_PLAN.md`, `TEAM_COMMIT_PLAN.md` |
| 5 | `test(security): check that unhandled errors are logged with endpoint and type` | Farid | `backend/tests/test_security.py` |
| 6 | `docs: finalize test report` | Farid | `TEST_REPORT.md` |
