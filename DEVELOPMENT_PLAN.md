# CyberGuard — Development Plan (final)

This is the final version of the development plan. The first draft is kept in `IMPLEMENTATION_ROADMAP.md`. The project proposal stays the reference for requirements; `REQUIREMENTS_TRACEABILITY.md` maps every requirement to code and tests.

## Way of working

- One phase at a time, each on its own feature branch (`feat/...`), merged into `main` with a pull request after the tests pass.
- Small commits, each by the team member who owns the change (see `TEAM_COMMIT_PLAN.md`).
- The original Assignment 2 API repository was not changed; reusable parts (response envelope, error handling, validation and pagination style) were copied into this project.
- Secrets only in a local `.env`; `python scripts\security_check.py` before committing.

## Phases

| # | Phase | Owner(s) | Result | Requirements | Status |
|---|---|---|---|---|---|
| 1 | Inspection and architecture | All | Analysis of the original API, roadmap, traceability, team split, project structure, decisions D-01 to D-15 | — | Done |
| 2 | Project structure and PostgreSQL | Elgun (Farid: `/health`) | Settings from `.env`, schema and init script, response envelope, logging, `/health` | FR-15, FR-23, FR-24, FR-29 | Done |
| 3 | Upload and validation | Elgun | Extension, 5 MB and text checks, random temp files deleted in every case | FR-01, FR-02a, FR-02b, FR-16 | Done |
| 4 | Log parsing | Elgun | Three formats, skipped-line reporting, events stored in one transaction, sample files | FR-03, FR-04, FR-05, FR-15 | Done |
| 5 | Detection rules | Elgun | Four rules with inclusive sliding windows, severity levels, normalization, incidents with evidence | FR-06a–FR-09b | Done |
| 6 | Incidents, statistics, history | Elgun | Incident list/filters/details/status, dashboard statistics, analysis history | FR-10–FR-13, FR-17 | Done |
| 7 | Frontend | Farat (Elgun: serving) | Dashboard, upload, incident and history pages; responsive; XSS-safe; served by FastAPI | FR-01, FR-10–FR-14, FR-17 | Done |
| 8 | Frontend/backend integration | Farid, Farat | End-to-end API journeys, page/API field contract, manual checklist, XSS sample | FR-10–FR-17 | Done |
| 9 | Gemini AI | Farid (Elgun: storage, endpoints; Farat: AI panels) | Sanitized payloads, explanations, summaries, 20 s timeout, "AI unavailable" handling | FR-18–FR-21 | Done — live check by the team |
| 10 | Telegram alerts and monitoring | Farid (Elgun: alert storage, hooks) | Critical / HTTP 500 / AI-failure alerts, 10-minute cooldown, once per incident, separate health checker | FR-22, FR-25–FR-28b | Done — live check by the team |
| 11 | Integration testing and security | Farid, Elgun | End-to-end test, security tests, secret scanner, security headers, test report | All, FR-29 | Done |
| 12 | Documentation and final package | All | README, final plan, traceability, commit plan, test report, log formats, final ZIP | — | Done |

## Decisions

| ID | Topic | Decision |
|---|---|---|
| D-01 | Authentication | ~~Removed. No requirement needs it, and a token in browser JavaScript would break FR-29.~~ **Replaced by D-16.** |
| D-02 | Manual incidents | No manual create/delete; incidents come only from detection rules. Status can be changed (FR-11). |
| D-03 | Log formats | Authentication syslog, application error log, web Common Log Format (`LOG_FORMATS.md`). |
| D-04 | Database access | psycopg 3 with plain, parameterized SQL; schema in `database/schema.sql`. |
| D-05 | Tests and PostgreSQL | A separate `cyberguard_test` database; tests refuse any database whose name does not end in `_test`. |
| D-06 | Gemini model | Set with `GEMINI_MODEL` (not hard-coded); proposal model `gemini-3.5-flash-lite`. |
| D-07 | Telegram naming | `TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID`, as in FR-29. |
| D-08 | Health checker | Separate process, on a second computer during the demo. |
| D-09 | Incident types | `FAILED_LOGIN_BURST`, `LOGIN_SUCCESS_AFTER_FAILURES`, `REPEATED_APP_ERROR`, `REPEATED_SERVER_ERROR`, each linked to its analysis. |
| D-10 | Original API files | Kept out of the repository (`.gitignore`). |
| D-11 | Frontend testing | Automated structure checks plus a manual browser checklist. |
| D-12 | Serving the frontend | FastAPI serves the static files: one origin, no CORS setup. |
| D-13 | 5 MB | 5 × 1024 × 1024 bytes. |
| D-14 | Gemini data policy | Accepted, because only sanitized data is sent (FR-20). |
| D-15 | Deleting analyses | Not provided (FR-17 only asks to view them). |
| D-17 | Monitoring (replaces the fault switch in the first plan) | Six metrics only (M1 API p95, M2 5xx rate incl. handled 503, M3 failed health checks, M4 Critical incidents per hour, M5 AI p95, M6 AI fallback rate), each with a threshold, a one-sentence reason and a runbook section. **No demo fault switch**: live triggers are real (upload `auth_sample.log`, wrong `GEMINI_MODEL`, stop PostgreSQL with `scripts/send_requests.py`, stop the backend). M1, M5 and FR-26 are covered by tests only, and the docs say so. Request metrics live in memory (15 min); AI and business metrics come from the database. |
| D-18 | Port 8001 everywhere | The demo laptop blocks 8000; README, `.env.example`, the health checker and the checklist all use 8001. |
| D-16 | Sign-in and roles (replaces D-01) | Server-side sessions: a random token in an **HttpOnly, SameSite=Strict** cookie (`cg_session`, 8 h), so JavaScript never sees it and FR-29's concern behind D-01 is solved. The database keeps only the SHA-256 of the token and **scrypt** password hashes. Roles: **analyst** (upload, change status, request AI) and **viewer** (read only). Every `/api/v1` route checks the role on the server (401/403); `/health`, the static pages and sign-in stay public. Users are created with `scripts/manage_users.py` (passwords typed in, never in arguments or `.env`). 5 failed sign-ins per username+IP in 15 min → 429. Unsafe requests from a foreign `Origin` → 403. Uploads and status changes record the user. |

## Changes from the first roadmap

| First roadmap (`IMPLEMENTATION_ROADMAP.md`) | What was built | Reason |
|---|---|---|
| 8 phases | 12 smaller phases (table above) | Smaller steps are easier to review, test and commit |
| Phase 1: adapt the mock Bearer tokens and user/admin roles | Authentication removed | D-01 |
| Phase 1: adapt the incident routes | Incidents come only from detection; only the status can change | D-02 |
| Phase 7: test authentication and role-based authorization | Not applicable | D-01 |
| Phase 4: frontend in parallel, integration later | Frontend served by FastAPI from the same server | D-12: one command, no CORS setup |
| — | Security headers and a secret scanner | Found in the Phase 11 security review |

## Problems met and how they were solved

| Problem | Solution |
|---|---|
| Phase 6 was not merged before Phases 7–9, so `main` could not start | A separate `fix/incidents-api` branch added the missing Phase 6 files; tests confirmed the result |
| Wrong commit messages and unrelated file changes on a branch | Reset to the last good commit and repeated the commits; the changed-file list is checked before each commit |
| AI failure records were lost when the error rolled back the transaction | The failure is saved before the 503 error is raised (found by a test in Phase 9) |
| Rare test deadlock from background alert threads | Tests run alert jobs immediately (Phase 11) |

## Remaining before the demo

- Each member runs `python -m pytest` and fills in their row in `TEST_REPORT.md`.
- Live checks with the real services: Gemini (FR-18, FR-19), Telegram (FR-22) and the health checker on a second computer (FR-25). Record results and screenshots in `TEST_REPORT.md`.
- Rehearse the demo script in `README.md`.
