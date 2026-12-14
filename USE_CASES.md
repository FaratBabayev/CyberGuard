# Use cases

Six use cases for CyberGuard. Each has an actor, a goal, the main steps, the error or alternative
path, the result, and the **demo step** that shows it live (see PRESENTATION_OUTLINE.md). The
actors are analysts (upload, change status, ask AI) and viewers (read only).

| ID | Use case | Actor | Demo step |
|---|---|---|---|
| UC-01 | Sign in and use the role I am given | Analyst or viewer | D1 |
| UC-02 | Upload a log file and see the incidents found | Analyst | D2 |
| UC-03 | Triage an incident: read the evidence, change its status | Analyst | D3 |
| UC-04 | Ask AI to explain an incident (or get the labelled fallback) | Analyst | D4 |
| UC-05 | Read the dashboard as a viewer (changes are blocked) | Viewer | D5 |
| UC-06 | Notice a problem through monitoring and alerts | Analyst on call | D6 |

---

## UC-01 Sign in and use the role I am given

- **Actor:** analyst or viewer (accounts are created by a team member with `scripts\manage_users.py`).
- **Goal:** use CyberGuard with my own account; the server decides what I may do.
- **Steps:**
  1. Open `http://127.0.0.1:8001/`; the app sends me to the sign-in page.
  2. Enter username and password; the server checks them and sets a session cookie (HttpOnly, SameSite=Strict).
  3. The header shows my name and role; the dashboard opens.
  4. Sign out with the button in the header; the session is ended on the server.
- **Error / alternative paths:**
  - Wrong password or unknown user → 401 `INVALID_CREDENTIALS` "The username or password is wrong." (same answer for both, so the message does not reveal which one).
  - Five wrong attempts for the same username and IP in 15 minutes → HTTP 429 `TOO_MANY_ATTEMPTS`.
  - Session expired (SESSION_HOURS, default 8) → 401 `UNAUTHENTICATED` → back to sign-in.
  - Database down during sign-in check → 503 `DATABASE_UNAVAILABLE` (not sent to sign-in, so the outage is visible).
- **Result:** the session is stored in the database only as a SHA-256 hash of the token; the password is never stored or logged.
- **Tests:** `test_auth_api.py`, `test_authorization.py`, `test_auth_passwords.py`, `test_manage_users.py`.
- **Demo step D1:** sign in as the analyst, then as the viewer; show the role in the header.

## UC-02 Upload a log file and see the incidents found

- **Actor:** analyst.
- **Goal:** find suspicious patterns in an authentication, application or web access log without reading every line.
- **Steps:**
  1. On the Analyses page, choose a log file (text file, at most MAX_UPLOAD_MB, default 5 MB).
  2. CyberGuard parses each line (invalid lines are counted and skipped), stores the events, runs the
     detection rules (failed-login bursts, login success after failures, repeated app errors, repeated 5xx)
     and stores the incidents with a severity (Low, Medium, High, Critical).
  3. The result page shows parsed events, skipped lines, incidents and the Critical ones.
  4. Each Critical incident sends one Telegram alert (FR-22).
- **Error / alternative paths:**
  - Viewer tries to upload → 403 `FORBIDDEN` before the file is read; nothing is stored (tested).
  - Wrong file type → 415 `UNSUPPORTED_FILE_TYPE`; not text → 400 `NOT_TEXT_FILE`; empty → 400 `EMPTY_FILE`; over MAX_UPLOAD_MB (default 5) → 413 `FILE_TOO_LARGE`. Nothing stored.
  - Log lines with script tags or odd characters are stored as text and shown as text (the dashboard never uses innerHTML for data).
  - Database down → 503 `DATABASE_UNAVAILABLE`; temp files are deleted and nothing is half-saved.
- **Result:** analysis with counts, incidents and evidence; the uploader's name is stored (`uploadedBy`).
- **Tests:** `test_upload.py`, `test_detection.py`, `test_parser.py`, `test_e2e.py` (full flow), `test_alerts.py`.
- **Demo step D2:** upload `samples/auth_sample.log` → 2 Critical incidents, 2 Telegram alerts.

## UC-03 Triage an incident: read the evidence, change its status

- **Actor:** analyst.
- **Goal:** decide what happens to an incident and keep a record of who changed it.
- **Steps:**
  1. Open the incident from the list (filter by severity, type or status).
  2. Read the title, window, count, masked source IP, endpoint or component, and the evidence lines
     (the raw text is shown as text, escaped).
  3. Change the status to Open, Investigating or Resolved and save.
  4. The incident shows a "Status changed by" line with the analyst's username.
- **Error / alternative paths:**
  - Viewer sees the status control hidden, and the server refuses a direct call with 403 `FORBIDDEN`.
  - Unknown incident → 404 `NOT_FOUND`.
  - Invalid status value → 400 `VALIDATION_ERROR` naming the field.
- **Result:** status stored with the analyst's ID; dashboard counts update.
- **Tests:** `test_api_queries.py`, `test_authorization.py` (every route × anonymous/viewer/analyst), `test_frontend.py` (role-aware controls).
- **Demo step D3:** set a Critical incident to Investigating, then show the audit line.

## UC-04 Ask AI to explain an incident (or get the labelled fallback)

- **Actor:** analyst.
- **Goal:** understand why an incident is suspicious, what the risks are, and what to check next, using only the sanitized facts.
- **Steps:**
  1. On an incident, click **Explain with AI**.
  2. CyberGuard builds a sanitized payload (no full IP address, no usernames, no raw lines) and asks Gemini.
  3. The answer is checked against the output rules (headings, 2+ steps, length, no private data, matching
     severity, no Markdown). It is shown with a badge **AI (Gemini, model)**, the time it took and "check against the evidence".
  4. If the answer breaks a rule or is slow, CyberGuard retries once within the 20 s budget.
- **Error / alternative paths:**
  - Gemini still fails → a rule-based text is shown with the badge **Fallback (AI unavailable)** and the reason (HTTP 200, not an error page). It is saved, so it is still there after a reload.
  - No API key or model configured → fallback without any request to Gemini.
  - Wrong model (HTTP 404) → no retry, fallback; the failure counts for FR-27 and M6.
  - Viewer → the button is hidden and the server refuses with 403.
- **Result:** one stored AI text per request with status, latency, attempts and failure reason (never the prompt or the key).
- **Tests:** `test_ai_explanations.py`, `test_ai_validation.py`, `test_ai_fallback.py`, `test_ai_fallback_texts.py`, `test_ai_evaluation.py`; measured on 32 cases in AI_EVALUATION.md.
- **Demo step D4:** one normal explanation; then, with the wrong model prepared off-screen, the fallback badge.

## UC-05 Read the dashboard as a viewer (changes are blocked)

- **Actor:** viewer (for example a manager or a teammate who may only look).
- **Goal:** see the state of the incidents without being able to change anything.
- **Steps:**
  1. Sign in with the viewer account.
  2. The header shows the role "viewer"; the upload panel, status controls and AI buttons are not shown.
  3. Lists, details, statistics and the monitoring panel work as normal.
- **Error / alternative paths:**
  - A viewer who calls an upload, status or AI endpoint directly → 403 `FORBIDDEN`, with the message
    "Your role (viewer) can only read data."
  - Hiding buttons is for the experience only; the server check is the real one.
- **Result:** read-only access; nothing stored by a viewer.
- **Tests:** `test_authorization.py` (MATRIX of every route for anonymous, viewer and analyst), `test_frontend.py` (`viewer-note` and CSS rules).
- **Demo step D5:** sign in as the viewer, show the missing buttons, then try a change with the API (403).

## UC-06 Notice a problem through monitoring and alerts

- **Actor:** analyst on call (reads the Telegram chat and the monitoring panel).
- **Goal:** know within minutes when the system or the AI feature is not working, and know what to do.
- **Steps:**
  1. The dashboard's **System health** panel shows six metrics (M1–M6), each with its value, threshold and reason.
  2. When a metric breaches its threshold, one `[ALERT][CATEGORY]` message arrives with the metric, value,
     threshold and the runbook section (for example `RUNBOOK.md#rb-02`).
  3. The on-call person opens RUNBOOK.md at that section and follows the first checks.
  4. When the metric is back under its threshold, one `[RESOLVED]` message arrives.
- **Error / alternative paths:**
  - The backend stops → the separate health checker sends an alert after 3 failed checks (M3).
  - PostgreSQL stops → the API answers 503; the error rate (M2) breaches; the database metrics show "no data".
  - Alerts repeat at most once every 10 minutes per metric (no flood).
- **Result:** each alert is recorded in `sent_alerts`; the monitoring panel lists the latest ones.
- **Tests:** `test_metrics.py`, `test_metric_alerts.py`, `test_evaluator.py` (to be added), `test_health_checker.py`, `test_monitoring_docs.py` (to be added).
- **Demo step D6:** upload `auth_sample.log` twice (FR-22, then M4), stop PostgreSQL with `scripts\send_requests.py` (M2), stop the backend last (M3). Which alerts are live and which are tests-only is listed in MONITORING.md.
