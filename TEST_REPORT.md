# CyberGuard — Test Report

Status: final (Phase 12). How to run each part is described in `README.md`; requirement-by-requirement evidence is in `REQUIREMENTS_TRACEABILITY.md`.

## 1. How to run the tests

```
.venv\Scripts\Activate.ps1          # Windows PowerShell
pip install -r requirements-dev.txt
python database\init_db.py
python -m pytest                     # all automated tests
python scripts\security_check.py     # secret scan (exit code 0 = clean)
```

The database tests use `TEST_DATABASE_URL` (a database whose name ends in `_test`) and never touch the main database. Gemini and Telegram are replaced by fakes, so the default run makes no network calls.

## 2. Automated test results

Reference run: Python 3.13, PostgreSQL 16, Linux. Result: **368 passed, 1 skipped** (the skipped test is the optional live Gemini test). The full suite was run 5 times in a row with the same result, to check for flaky tests.

| Test file | Tests | What it covers | Requirements |
|---|---:|---|---|
| `test_config.py` | 10 | Settings from `.env`, clear errors, secrets hidden in `repr` | FR-29 |
| `test_db.py` | 3 | Schema creates all tables, can be applied twice, CHECK constraints | FR-15 |
| `test_health.py` | 3 | `/health` with the database up and down | FR-24 |
| `test_upload.py` | 32 | Extensions, 5 MB limit (exact and +1 byte), empty/binary files, temp file deletion, filenames | FR-01, FR-02a, FR-02b, FR-16 |
| `test_parser.py` | 40 | Three log formats, missing fields, skipped and blank lines, mixed files | FR-03, FR-04, FR-05 |
| `test_events_storage.py` | 12 | Events stored in one transaction, raw lines never stored, incidents per sample | FR-07, FR-15, FR-16 |
| `test_detection.py` | 71 | Four rules, window edges (2:00 / 2:01, 5:00 / 5:01), severity edges (9/10, 19/20, 49/50), one burst = one incident, normalization | FR-06a–d, FR-07, FR-08, FR-09a, FR-09b |
| `test_api_queries.py` | 46 | Incident list, filters, pagination, details, status change, history, dashboard stats | FR-10–FR-13, FR-17 |
| `test_frontend.py` | 37 | Pages served, referenced files exist, element IDs, labels, no `innerHTML`, CSP present | FR-14 (structure), XSS |
| `test_integration_api.py` | 12 | User journeys through the API, field contract between pages and API | FR-10–FR-17 |
| `test_sanitizer.py` | 12 | AI payloads: masked IPs, no usernames, no raw lines, for every sample | FR-20 |
| `test_ai_explanations.py` | 9 | Explanation and summary endpoints, prompts, 150-word limit, 404s | FR-18, FR-19 |
| `test_ai_fallback.py` | 16 | Timeout, HTTP errors, blocked/empty answers, missing key, failure logged and stored | FR-21, FR-23, FR-29 |
| `test_ai_live.py` | 1 (skipped) | Optional real Gemini call (see §5) | FR-18 |
| `test_alerts.py` | 20 | Critical alert once per incident, 500 burst (4 vs 5), AI failures (2 vs 3), sender errors, token never logged | FR-22, FR-26, FR-27, FR-28a, FR-28b, FR-29 |
| `test_cooldown.py` | 4 | 10-minute cooldown (9:59 suppressed, 10:01 sent) | FR-28a |
| `test_health_checker.py` | 8 | 3 failures before an alert, timeouts, database down, repeat every 10 min, recovery message | FR-25, FR-28a |
| `test_security.py` | 31 | Secret scan, security headers, path traversal, generic 500s, upload bypass, SQL injection, Telegram content | FR-02a, FR-29, security |
| `test_e2e.py` | 2 | Whole system: upload → detect → Telegram → AI → dashboard → status → history, and the same with AI down | FR-01–FR-28 |

### Results on team computers

| Who | Computer / OS | Python | Result | Date |
|---|---|---|---|---|
| Elgun | | | | |
| Farat | | | | |
| Farid | | | | |

## 3. Security checklist

| # | Check | Result | Evidence |
|---|---|---|---|
| 1 | No secrets in the repository | Pass | `scripts/security_check.py` (Telegram tokens, Google API keys, private keys, DB URLs with passwords); `test_project_contains_no_secrets_and_env_is_ignored`; the scanner is proven to catch planted secrets in `test_security_check_finds_planted_secrets` |
| 2 | `.env` git-ignored, `.env.example` secrets empty | Pass | Same script; `.gitignore` contains `.env` and `.env.*` (except `.env.example`) |
| 3 | Upload checks cannot be bypassed | Pass | `.log.exe`, `.LOG.php`, `.txt.zip`, no extension, 5 MB + 1 byte, false `Content-Length`, empty and binary files, 400-character and `C:\..\..\` filenames (`test_upload.py`, `test_security.py`) |
| 4 | Database queries use parameters | Pass | Code review: every value is passed as a `%s` parameter; f-strings only join fixed column lists and fixed `WHERE` pieces. Injection attempts in every filter are rejected with 400 and change nothing (`test_injection_attempts_are_rejected_and_change_nothing`) |
| 5 | Log content in the browser is escaped | Pass | No `innerHTML` in any JS file (`test_javascript_never_inserts_html`); CSP `script-src 'self'` on every page; browser test with `samples/xss_test.log`: usernames shown as text, no alert box, no CSP violations |
| 6 | Error responses never include stack traces | Pass | Generic `INTERNAL_ERROR` body; tracebacks go to the log file only (`test_unexpected_errors_return_a_generic_message`); database errors do not reveal the connection URL |
| 7 | Gemini payloads contain no usernames or raw lines | Pass | `test_prompts_for_every_sample_contain_no_raw_lines_usernames_or_full_ips`; a final check refuses to send a payload that still contains a username or full IP |
| 8 | Telegram messages contain no raw log lines | Pass | `test_telegram_messages_contain_no_log_content` (no lines, usernames or IPs) |
| 9 | Only the frontend folder is served | Pass | `/.env`, `/%2e%2e/.env`, `/..%2f.env`, `/backend/app/config.py` and similar all return 404 |
| 10 | Browser hardening headers | Pass | `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer` on pages, API answers and handled errors (added in Phase 11). Not on unhandled 500 errors: FastAPI sends those from its outer error layer; their body is only the generic JSON message |
| 11 | Known vulnerabilities in dependencies | Pass | `pip-audit -r requirements.txt`: "No known vulnerabilities found" (checked 2026-12-09) |
| 12 | Secrets never logged | Pass | Gemini key sent in a header, never in the URL or logs; Telegram token never in logs or `repr` even with all loggers at DEBUG |

## 4. Manual and browser checks

- Followed `frontend/MANUAL_TEST_CHECKLIST.md` in Chromium: every expected number matched (uploads, dashboard totals, filters, status change, history).
- Layout at 360 px, 768 px, 1280 px: no horizontal page scrolling; wide tables scroll inside their own box.
- AI panels: "not configured", "unavailable" and success states, with the saved explanation shown again after a reload.
- Health checker as a real process: healthy backend reported healthy; with the backend stopped, an alert attempt after exactly 3 failed checks; the fake token did not appear in the output.

## 5. Problems found and fixed in Phase 11

| Problem | Fix |
|---|---|
| Responses had no browser hardening headers | Middleware in `backend/app/main.py` adds three headers to every response except unhandled 500 errors |
| Rare test failure (database deadlock): an alert thread from one test could still write to the test database while the next test reset it | Tests now run alert jobs immediately instead of in a background thread (`backend/tests/conftest.py`); 5 full runs in a row pass |
| The secret scan flagged the fake password in `test_config.py` | Line marked `# security-check: ignore (fake test value)` |

## 5b. Automated results of the rubric-improvement branch

Branch `feat/rubric-improvements`, after the monitoring work: **636 passed, 1 skipped** (full
`python -m pytest`), security check passed before every commit. The skipped test is the live Gemini test
(`test_ai_live.py`), which needs a real key. The team runs the real-Gemini evaluation with
`python scripts\evaluate_ai.py --client gemini --delay 4` and fills in AI_EVALUATION.md.

New live checks for the team (add the results in section 6):

| ID | Check | How (see RUNBOOK.md) | Expected | Result |
|---|---|---|---|---|
| L6 | M4 Critical incidents per hour | Upload `samples\auth_sample.log` twice | `[ALERT][BUSINESS] … M4 …`, RB-04 | |
| L7 | M6 AI fallback rate and FR-27 | Wrong `GEMINI_MODEL`, restart, 5 × Explain with AI | Fallback badge each time; `[ALERT][AI]` FR-27 after 3, M6 after 5 | |
| L8 | M2 error rate (handled 503) | `python scripts\send_requests.py --count 30`, stop PostgreSQL, press Enter | `[ALERT][SYSTEM] M2 …`; after PostgreSQL restarts `[RESOLVED]` | |
| L9 | M3 health checker | Checker on the second computer (`--url http://<IP>:8001/health`), stop the backend | `[ALERT][SYSTEM] M3 …` after 3 failed checks; `[RESOLVED]` after restart | |
| L10 | Real-Gemini AI evaluation | `python scripts\evaluate_ai.py --client gemini --delay 4` | AI_EVALUATION.md real section filled in | |

Covered by automated tests only (no honest live trigger): M1 (`test_evaluator.py`, `test_metrics.py`),
M5 (`test_evaluator.py`), FR-26 (`test_alerts.py`).

## 6. Live checks with the real services (done by the team)

These cannot run in the automated tests, because they need personal keys or a second computer. Fill in the result and keep a screenshot for each.

| # | Check | How | Expected | Result |
|---|---|---|---|---|
| L1 | Gemini explanation (FR-18) | `.env` with `GEMINI_API_KEY`; `$env:CYBERGUARD_LIVE_AI="1"; python -m pytest backend/tests/test_ai_live.py -v -s`; then **Explain with AI** in the dashboard | Text with the three headings and at least two numbered steps | |
| L2 | Gemini summary (FR-19) | **Summarize with AI** on the `auth_sample.log` analysis | Summary of about 150 words or fewer with incidents by severity | |
| L3 | Telegram Critical alerts (FR-22, FR-28b) | `.env` with the bot token and chat ID; upload `samples/auth_sample.log` | 2 `[ALERT] CRITICAL incident #…` messages, no repeats | |
| L4 | Health checker (FR-25, M3, FR-28a) | Checker on a second computer (`--url http://<IP>:8001/health`); stop the backend for about 4 minutes, then start it | `[ALERT][SYSTEM] M3 failed health checks = 3 …` after 3 failed checks, `[RESOLVED][SYSTEM] M3 …` after the restart | |
| L5 | AI failure alert (FR-27) | Set a wrong `GEMINI_API_KEY`, restart, click **Explain with AI** 3 times | Dashboard shows "AI is unavailable"; 1 `[WARNING]` message | |
| L6 | Other browsers | Firefox and Edge, sections 2, 5 and 7 of `frontend/MANUAL_TEST_CHECKLIST.md` | Same behaviour as in Chromium | |

## 7. Out of scope

- Many users at the same time: CyberGuard is a single-team tool.
- Unhandled 500 responses do not carry the security headers (they contain only the generic error message).
