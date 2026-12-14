# Requirements Traceability — FR-01 to FR-29

Each functional requirement from the project proposal, where it is implemented and how it is verified. Test files are in `backend/tests/`; manual steps refer to `frontend/MANUAL_TEST_CHECKLIST.md` (MTC).

**Status:** **Done** = implemented and verified by automated tests. **Done — live check** = implemented and verified with fakes; the final check with the real external service (Gemini or Telegram) is done by the team and recorded in `TEST_REPORT.md`.

## Summary

| Priority | Requirements | Done | Done — live check |
|---|---:|---:|---:|
| Must | 24 | 21 | 3 |
| Should | 7 | 6 | 1 |
| Could | 4 | 4 | 0 |
| **Total** | **35** | **31** | **4** |

## Upload and parsing

| ID | Requirement (short) | Priority | Implementation | Verification | Status |
|---|---|---|---|---|---|
| FR-01 | Upload a `.log` / `.txt` file through the web interface | Must | `routes/analyses.py` (POST `/api/v1/analyses`), `services/upload_service.py`, `frontend/js/upload.js` | `test_upload.py`, `test_integration_api.py`, MTC §2 | Done |
| FR-02a | Reject other extensions with a reason | Must | `services/upload_validator.py` (`check_extension`), browser pre-check in `upload.js` | `test_upload.py` (`.csv`, `.exe`, no extension, `.LOG`), `test_security.py` (`.log.exe`, `.txt.zip`) | Done |
| FR-02b | Reject files over 5 MB with a reason | Must | `upload_validator.py` (byte counting + early `Content-Length` check) | `test_upload.py` (exactly 5 MB accepted, 5 MB + 1 rejected, false header) | Done |
| FR-03 | Reject a file with no recognizable events | Must | `services/analysis_service.py` (422 `NO_RECOGNIZABLE_EVENTS`, nothing saved) | `test_parser.py`, `test_events_storage.py`, MTC §2.6 | Done |
| FR-04 | Skip unreadable lines and report how many | Should | `services/parser.py` (count + first 10 line numbers) | `test_parser.py` (malformed, blank, over-long lines), MTC §2.3 | Done |
| FR-05 | Extract timestamp, description, severity, username, IP, outcome | Must | `services/log_formats.py` (3 formats, see `LOG_FORMATS.md`) | `test_parser.py` (each format, missing fields stay empty) | Done |

## Detection and incidents

| ID | Requirement (short) | Priority | Implementation | Verification | Status |
|---|---|---|---|---|---|
| FR-06a | 5+ failed logins from one IP within 2 minutes | Must | `services/detection_rules.py`, `services/burst_windows.py` | `test_detection.py` (4 vs 5, 2:00 vs 2:01, one burst = one incident) | Done |
| FR-06b | 5+ identical normalized app errors within 5 minutes | Should | `detection_rules.py`, `services/normalizer.py` | `test_detection.py` (5:00 vs 5:01, IDs and usernames grouped) | Done |
| FR-06c | 5+ HTTP 5xx for one endpoint within 5 minutes | Could | `detection_rules.py`, endpoint normalization in `normalizer.py` | `test_detection.py`, `web_access_sample.log` | Done |
| FR-06d | Successful login after 5+ failures from the same IP within 2 minutes | Should | `detection_rules.py` | `test_detection.py` (4 vs 5 failures) | Done |
| FR-07 | Mark evidence events suspicious, others not | Must | `repositories/events_repo.py` (`is_suspicious`), `analysis_service.py` | `test_detection.py`, `test_events_storage.py` | Done |
| FR-08 | Create an incident with type, severity, time, evidence, status Open | Must | `repositories/incidents_repo.py`, `incident_events` table in `database/schema.sql` | `test_events_storage.py`, `test_integration_api.py` | Done |
| FR-09a | Severity 5–9 Low, 10–19 Medium, 20–49 High, 50+ Critical | Must | `services/severity.py` | `test_detection.py` (9/10, 19/20, 49/50) | Done |
| FR-09b | FR-06d incidents are always Critical | Should | `detection_rules.py` | `test_detection.py`, `auth_sample.log` | Done |

## Dashboard and storage

| ID | Requirement (short) | Priority | Implementation | Verification | Status |
|---|---|---|---|---|---|
| FR-10 | List incidents and open one with details and evidence | Must | `routes/incidents.py`, `services/query_service.py`, `frontend/index.html`, `incident.html`, `js/incidents.js`, `js/incident-detail.js` | `test_api_queries.py`, `test_integration_api.py`, MTC §4–5 | Done |
| FR-11 | Change status to Open / Investigating / Resolved and save it | Must | PATCH `/api/v1/incidents/{id}/status`, `incident-detail.js` | `test_api_queries.py`, `test_integration_api.py`, MTC §5 | Done |
| FR-12 | Dashboard: parsed events, suspicious events, incidents per severity, recent analyses | Must | `routes/stats.py`, `repositories/stats_repo.py`, `js/dashboard.js` | `test_api_queries.py`, `test_integration_api.py`, `test_e2e.py`, MTC §3 | Done |
| FR-13 | Filter incidents by severity and status | Could | `query_service.py`, filters in `index.html` / `incidents.js` | `test_api_queries.py`, `test_integration_api.py`, MTC §4 | Done |
| FR-14 | Layout works from 360 px to 1920 px without horizontal scrolling | Could | `frontend/css/styles.css` (mobile first, tables scroll in their own box) | Browser test at 360 px and 1280 px (no overflow), MTC §8 | Done |
| FR-15 | Store analyses, events, incidents and AI outputs in PostgreSQL | Must | `database/schema.sql`, `repositories/*` | `test_db.py`, `test_events_storage.py`, `test_ai_explanations.py` | Done |
| FR-16 | Delete the uploaded file; never store the complete file | Must | `upload_service.py` (random temp name, deleted in `finally`); only extracted fields stored | `test_upload.py` (temp folder empty after success and every failure), `test_events_storage.py` (raw lines not stored) | Done |
| FR-17 | List previous analyses and open any of them | Could | `routes/analyses.py`, `frontend/analyses.html`, `js/analyses.js` | `test_api_queries.py`, `test_integration_api.py`, MTC §6 | Done |

## AI (Gemini)

| ID | Requirement (short) | Priority | Implementation | Verification | Status |
|---|---|---|---|---|---|
| FR-18 | AI explanation: why suspicious, risks, 2+ investigation steps, evidence only | Must | `ai/explanations.py`, `ai/gemini_client.py`, output rules E1–E7 in `ai/validation.py`, POST `/api/v1/incidents/{id}/explanation`, AI panel in `incident.html` | `test_ai_explanations.py` (prompt and endpoint), `test_ai_validation.py` (each rule), `scripts/evaluate_ai.py` (test set); live: `test_ai_live.py` | Done — live check |
| FR-19 | AI summary of one analysis, about 150 words, incidents by severity | Should | `ai/summaries.py`, `ai/validation.py`: the first line must be `Incidents: Critical N, High N, Medium N, Low N.` with the **database** counts; ≤150 words, cut after the counts line (never cutting it); POST `/api/v1/analyses/{id}/summary` | `test_ai_explanations.py` (400-word answer cut to 150, counts line kept), `test_ai_validation.py` | Done — live check |
| FR-20 | Sanitized payload only: rule, counts, window, severity, masked IP, normalized message; no file, raw lines or usernames | Must | `ai/sanitizer.py` (`check_payload` refuses to send if a username or full IP remains) | `test_sanitizer.py` (every sample, including `xss_test.log`) | Done |
| FR-21 | On AI failure or 20 s timeout: show the incidents and a fallback text labelled "AI unavailable", keep the analysis, log the failure | Must | `ai/runner.py`: one retry only within the 20 s budget, then a rule-based text from `ai/fallback.py`, stored with status `fallback` and the failure reason, returned as HTTP 200 with `source: "fallback"` and the label "Fallback (AI unavailable)"; the failure is logged and counted for FR-27 | `test_ai_fallback.py` (timeout, HTTP errors, blocked, no key, retry rules, 20 s budget, saved fallback after reload), `test_ai_fallback_texts.py` (every fallback passes the output rules), `test_e2e.py` (everything works with AI down) | Done |

## Monitoring, alerts and secrets

| ID | Requirement (short) | Priority | Implementation | Verification | Status |
|---|---|---|---|---|---|
| FR-22 | Telegram alert for each Critical incident with incident ID, analysis ID, type, severity, time | Must | `alerts/rules.py` (`[ALERT][BUSINESS] FR-22 …` with runbook RB-07), `alerts/telegram.py`, called after upload in `routes/analyses.py` | `test_alerts.py`, `test_e2e.py` (fake Telegram); live: upload `auth_sample.log` | Done — live check |
| FR-23 | Log unhandled exceptions and AI failures with time, endpoint, error type | Must | `errors.py` (500 handler), `ai/runner.py`, `logging_config.py` (`logs/cyberguard.log`) | `test_security.py` (unhandled error logged with endpoint and type, not shown to the user), `test_ai_fallback.py` (AI failure in the log file) | Done |
| FR-24 | GET `/health` with backend and database status | Must | `routes/health.py` | `test_health.py` (200 ok / 503 degraded) | Done |
| FR-25 | Separate health checker: every 60 s, alert after 3 failed checks | Must | `monitoring/health_checker.py` | `test_health_checker.py`; ran as a real process (alert after exactly 3 failures); live: second computer | Done — live check |
| FR-26 | Alert on 5 unhandled HTTP 500 errors within 5 minutes | Must | `alerts/rules.py` (`record_server_error`, message `[ALERT][SYSTEM] FR-26 … = 5 in 5 min`, RB-08), `errors.py` | `test_alerts.py` (4 vs 5, older than 5 min not counted, 400/404 not counted); **tests only** (no live trigger, stated in RUNBOOK.md) | Done — tests only |
| FR-27 | Alert on 3 AI failures in a row | Must | `alerts/rules.py` (`record_ai_result`, message `[ALERT][AI] FR-27 …`, RB-09), `ai/runner.py` | `test_alerts.py` (2 vs 3, success resets, missing key not counted, wrong model counts), `test_e2e.py`; live: wrong `GEMINI_MODEL` | Done — live check |
| FR-28a | Suppress duplicate operational alerts for 10 minutes | Should | `alerts/cooldown.py`; health checker repeats at most every 10 min | `test_cooldown.py` (9:59 suppressed, 10:01 sent), `test_alerts.py`, `test_health_checker.py` | Done |
| FR-28b | Critical incident alert at most once per incident ID | Should | `repositories/alerts_repo.py` (unique index in `sent_alerts`, survives restarts) | `test_alerts.py` (same ID 3 times → 1 alert; other IDs not blocked) | Done |
| FR-21 (monitoring part) | Failed AI calls counted for alerts and metric M6 | Must | `ai/runner.py`, `monitoring/evaluator.py` (M5, M6) | `test_evaluator.py::test_m5_and_m6_use_stored_ai_rows`, `test_ai_fallback.py` | Done |
| MON-1 | Request response times and status codes, route template only | Must | `monitoring/request_metrics.py`, middleware in `main.py` | `test_metrics.py` (window, p95, exclusions, 503 counted, no raw IDs) | Done |
| MON-2 | Six metrics with thresholds, reasons and runbook sections (M1–M6) | Must | `monitoring/thresholds.py`, `monitoring/evaluator.py`, `repositories/metrics_repo.py` | `test_evaluator.py` (each threshold at / above / below, minimum samples, DB down = no data, recovery once) | Done |
| MON-3 | Every alert states metric, value, threshold and runbook; `[RESOLVED]` on recovery | Must | `alerts/rules.py` (`metric_breach`, `metric_resolved`), `monitoring/health_checker.py`, `sent_alerts` columns | `test_metric_alerts.py`, `test_alerts.py`, `test_e2e.py`, `test_health_checker.py` | Done |
| MON-4 | Metrics endpoint and System health panel on the dashboard | Should | `routes/monitoring.py`, `frontend/js/monitoring.js`, `frontend/index.html` | `test_monitoring_api.py`, `test_authorization.py` (MATRIX), `test_frontend.py` | Done |
| MON-5 | Runbook with a section per alert, real triggers or "tests only" | Must | `RUNBOOK.md`, `MONITORING.md` | `test_monitoring_docs.py` (every anchor in code exists in the runbook) | Done |
| MON-6 | Request helper for the live M2 trigger (password typed, never an argument) | Should | `scripts/send_requests.py` | `test_send_requests.py` | Done |
| AI-6 | AI evaluation: test set, script, numbers in AI_EVALUATION.md | Should | `evaluation/`, `scripts/evaluate_ai.py`, `AI_EVALUATION.md` | `test_ai_evaluation.py`; real Gemini run on 2026-12-14 (Elgun Atayev, gemini-3.5-flash-lite) recorded in AI_EVALUATION.md; p95 latency 10057 ms misses the 8000 ms target | Done |
| DOC-1 | Use cases, AI design, AI use disclosure, presentation outline | Should | `USE_CASES.md`, `AI_DESIGN.md`, `AI_USE_DISCLOSURE.md`, `PRESENTATION_OUTLINE.md` | manual review | Done |
| FR-29 | Secrets from environment / `.env` only; never in frontend, committed files or logs | Must | `config.py`, `.env.example` (secrets empty), `.gitignore`, `scripts/security_check.py` | `test_security.py` (scanner on the project and on planted secrets), `test_config.py`, `test_alerts.py` / `test_ai_fallback.py` (token and key never in logs) | Done |

## Security additions (rubric: login and roles checked on the server)

Not part of FR-01 … FR-29; added in the final iteration (decision D-16). They do not change any FR.

| ID | Requirement (short) | Implementation | Verification | Status |
|---|---|---|---|---|
| SEC-01 | Sign-in with username and password; session in an HttpOnly cookie; sign-out ends it on the server | `auth/passwords.py` (scrypt), `auth/sessions.py`, `routes/auth.py`, `users`/`sessions` tables, `scripts/manage_users.py`, `frontend/login.html` | `test_auth_api.py`, `test_auth_passwords.py`, `test_manage_users.py`, `test_db.py` | Done |
| SEC-02 | Roles checked on the server: analyst changes data, viewer only reads | `auth/dependencies.py` (`current_user`, `require_analyst`) on every `/api/v1` route | `test_authorization.py` (every route × anonymous/viewer/analyst; guard test for new routes) | Done |
| SEC-03 | Audit: who uploaded an analysis and who last changed an incident's status | `analyses.created_by`, `incidents.status_changed_by` | `test_authorization.py` | Done |

## Requirements that needed decisions

| Topic | Decision |
|---|---|
| Authentication | First removed (D-01): no FR needs it and a token in browser JavaScript would break FR-29. **Added back in the final iteration as D-16** with an HttpOnly session cookie, which JavaScript cannot read, so FR-29 still holds (SEC-01 … SEC-03). |
| Manual incident creation and deletion | Removed: incidents come only from detection rules; only the status can change (D-02). |
| 5 MB | Means 5 × 1024 × 1024 bytes (D-13). |
| Analysis deletion | Not provided; FR-17 asks only to view analyses (D-15). |
| Gemini free-tier data policy | Accepted because only sanitized data is sent (D-14, FR-20). |
