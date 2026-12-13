# CyberGuard runbook

What to do when an alert arrives in the team's Telegram chat. Every alert names its section, for
example `Runbook: RUNBOOK.md#rb-02`. Metrics, thresholds and reasons are listed in
[MONITORING.md](MONITORING.md); the current values are on the dashboard (**System health** panel).

All commands are for Windows PowerShell, run from the project folder with the virtual environment
active (`.\.venv\Scripts\Activate.ps1`). The backend runs on **port 8001**.

**Alert format.** `[ALERT][CATEGORY] <metric> = <value> (threshold <comparator> <limit>, <window>). Runbook: RUNBOOK.md#rb-XX`.
When a metric is back under its threshold, one `[RESOLVED]` message follows. While a problem lasts,
the same alert is repeated at most once every 10 minutes (FR-28a).

| Section | Alert | Category | Threshold | Shown live in the demo? |
|---|---|---|---|---|
| [RB-01](#rb-01) | M1 API p95 response time | SYSTEM | > 1500 ms, last 5 min, ≥ 20 requests | No: automated tests only |
| [RB-02](#rb-02) | M2 5xx error rate | SYSTEM | > 5 %, last 5 min, ≥ 20 requests | Yes: stop PostgreSQL |
| [RB-03](#rb-03) | M3 failed health checks | SYSTEM | ≥ 3 in a row | Yes: stop the backend |
| [RB-04](#rb-04) | M4 Critical incidents per hour | BUSINESS | ≥ 3 in 60 min | Yes: upload `auth_sample.log` twice |
| [RB-05](#rb-05) | M5 AI p95 response time | AI | > 8000 ms, last 20 AI requests (≥ 5) | No: automated tests only |
| [RB-06](#rb-06) | M6 AI fallback rate | AI | > 30 %, last 10 AI requests (≥ 5) | Yes: wrong `GEMINI_MODEL` |
| [RB-07](#rb-07) | FR-22 Critical incident | BUSINESS | every Critical incident, once | Yes: upload `auth_sample.log` |
| [RB-08](#rb-08) | FR-26 unhandled HTTP 500 errors | SYSTEM | ≥ 5 in 5 min | No: automated tests only |
| [RB-09](#rb-09) | FR-27 Gemini failures in a row | AI | ≥ 3 | Yes: wrong `GEMINI_MODEL` |

Useful everywhere:

```powershell
Get-Content logs\cyberguard.log -Tail 50                       # latest backend log lines
Select-String -Path logs\cyberguard.log -Pattern "ERROR|WARNING" | Select-Object -Last 20
Invoke-RestMethod http://127.0.0.1:8001/health                 # status and database check
Get-Service postgresql*                                        # is PostgreSQL running?
```

The log never contains passwords, the API key, the Telegram token, raw log lines or AI prompts
(FR-29), so it is safe to paste lines from it into the team chat.

---

<a id="rb-01"></a>
## RB-01: API p95 response time (M1)

**Means:** 1 in 20 dashboard API requests took longer than 1.5 s over the last 5 minutes. Uploads
and AI requests are not counted (they are slow by design; AI has its own metric, M5).

**First checks**
1. Open the dashboard: does it feel slow? The System health panel shows the current p95.
2. `Get-Content logs\cyberguard.log -Tail 50`: many uploads or errors at the same time?
3. Is the computer busy? `Get-Process | Sort-Object CPU -Descending | Select-Object -First 5`
4. Large tables: in psql, `SELECT count(*) FROM parsed_events;`

**Likely causes:** a very large upload being parsed at the same time; PostgreSQL busy or slow
disk; the laptop on battery saving; many browser tabs refreshing.

**Actions:** wait for running uploads to finish; close other heavy programs; restart PostgreSQL
if it is stuck (`Restart-Service postgresql-x64-16`, adjust to your service name); delete old test
analyses you do not need from the Analyses page's data (ask Elgun first).

**Recovered when:** the `[RESOLVED]` message arrives (p95 back to 1500 ms or less).
**Escalate:** to Elgun (database) if it lasts more than 15 minutes.

**How it is tested:** there is no honest way to make the real API slow on demand, so M1 is
**covered by automated tests only**: `backend/tests/test_evaluator.py::test_each_threshold_just_below_at_and_above[M1-…]`
and `backend/tests/test_metrics.py::test_p95_and_error_rate_over_a_window`.

---

<a id="rb-02"></a>
## RB-02: 5xx error rate (M2)

**Means:** more than 1 in 20 API requests failed with a server error in the last 5 minutes. This
includes handled errors such as **503 `DATABASE_UNAVAILABLE`**, so a database outage shows here.

**First checks**
1. `Invoke-RestMethod http://127.0.0.1:8001/health`: if `database` is not `ok`, PostgreSQL is the cause.
2. `Get-Service postgresql*`: is it `Running`?
3. `Select-String -Path logs\cyberguard.log -Pattern "Database|ERROR" | Select-Object -Last 20`

**Likely causes:** PostgreSQL stopped or restarted; wrong `DATABASE_URL` after a `.env` change;
a code bug that raises an exception (then RB-08 usually fires too).

**Actions:** start PostgreSQL (`Start-Service postgresql-x64-16`); check `.env` `DATABASE_URL` and
restart the backend; for exceptions, read the traceback in the log and fix the code.

**Recovered when:** `[RESOLVED]` arrives (error rate 5 % or less over the last 5 minutes). Requests
keep counting for 5 minutes, so the resolved message comes a few minutes after the fix.
**Escalate:** to Elgun (database) or Farid (backend errors).

**Live trigger (demo):**
```powershell
python scripts\send_requests.py --count 30   # sign in, then it waits for Enter
# stop PostgreSQL now (Services, or Stop-Service postgresql-x64-16 in an admin PowerShell)
# press Enter: 30 requests answer 503 -> error rate 100 % -> [ALERT][SYSTEM] M2
Start-Service postgresql-x64-16              # then send a few more requests -> [RESOLVED]
```
`/health` also answers 503 while the database is down, so RB-03 fires as well after about 3 minutes.

---

<a id="rb-03"></a>
## RB-03: Failed health checks (M3, FR-25)

**Means:** the separate health checker (`python -m monitoring.health_checker`, ideally on a second
computer) got no healthy answer from `GET /health` 3 times in a row (one check every 60 s).

**First checks**
1. Is the backend window still open, and did it print a traceback?
2. `Invoke-RestMethod http://127.0.0.1:8001/health` on the backend computer.
3. From the checker computer: `Test-NetConnection <backend-IP> -Port 8001` (firewall or Wi-Fi?).
4. If `/health` answers but says the database is unreachable, follow RB-02.

**Likely causes:** the backend was stopped or crashed; the laptop went to sleep; Wi-Fi changed the
IP address; PostgreSQL down.

**Actions:** start the backend again:
```powershell
python -m uvicorn backend.app.main:create_app --factory --host 0.0.0.0 --port 8001
```
Fix the network or the `HEALTH_CHECK_URL` in the checker's `.env` if the IP changed.

**Recovered when:** `[RESOLVED][SYSTEM] M3 …: backend responding again` arrives.
**Escalate:** to Elgun if the backend will not start.

**Live trigger (demo, last step):** with the health checker running, stop the backend (Ctrl+C)
→ alert after 3 failed checks (about 3 minutes) → start it again → `[RESOLVED]`.

---

<a id="rb-04"></a>
## RB-04: Critical incidents per hour (M4)

**Means:** 3 or more Critical incidents were created in the last 60 minutes. Each one already
sent its own alert (RB-07); several together suggest a coordinated attack.

**First checks**
1. Dashboard → filter severity **Critical**: which types, which analyses, which (masked) sources?
2. Same source in several incidents? Same time window?
3. Were these real logs, or test uploads of the sample files?

**Likely causes:** a brute-force or credential-stuffing attack; a misconfigured service failing
logins in a loop; the same sample file uploaded twice for testing.

**Actions:** assign one analyst to the whole group; set the incidents to **Investigating**;
use the AI explanation and the evidence to decide on blocking the source; record the decision.

**Recovered when:** `[RESOLVED]` arrives (fewer than 3 Critical incidents in the last 60 minutes).
**Escalate:** to the whole team when a successful login after failures (`LOGIN_SUCCESS_AFTER_FAILURES`) is among them.

**Live trigger (demo):** upload `samples\auth_sample.log` (2 Critical → 2 × RB-07), then upload it
again (4 Critical in 60 min → M4 alert).

---

<a id="rb-05"></a>
## RB-05: AI p95 response time (M5)

**Means:** over the last 20 AI requests that reached Gemini (at least 5, past 24 hours), 1 in 20
took longer than 8 s, including the retry.

**First checks**
1. The incident page shows "waited X s" under each AI text.
2. In psql: `SELECT created_at, latency_ms, attempts, status, failure_reason FROM ai_outputs ORDER BY id DESC LIMIT 10;`
3. Many `attempts = 2`? Then answers were rejected and retried (see RB-06 / AI_EVALUATION.md).

**Likely causes:** Gemini is slow or overloaded; free-tier rate limits; slow internet; prompts
that make the model produce long answers.

**Actions:** try again later; check the internet connection; check the Gemini status page;
consider a faster model in `GEMINI_MODEL` (restart the backend after changing `.env`).

**Recovered when:** `[RESOLVED]` arrives. **Escalate:** to Farid (AI).

**How it is tested:** we cannot make Gemini slow on demand, so M5 is **covered by automated tests
only** (`backend/tests/test_evaluator.py::test_m5_and_m6_use_stored_ai_rows`, using stored latencies). The real latency is
also measured by `python scripts\evaluate_ai.py --client gemini` (AI_EVALUATION.md).

---

<a id="rb-06"></a>
## RB-06: AI fallback rate (M6)

**Means:** more than 30 % of the last 10 AI requests (at least 5, past 24 hours) showed the
rule-based fallback text instead of an AI answer. Users still get a labelled explanation, but the
AI feature is effectively down.

**First checks**
1. In psql: `SELECT created_at, status, attempts, failure_reason FROM ai_outputs ORDER BY id DESC LIMIT 10;`
2. Read `failure_reason`:
   - `not_configured` → `GEMINI_API_KEY` or `GEMINI_MODEL` missing in `.env`;
   - `http_404` → wrong model name;
   - `http_401`/`http_403` → wrong or revoked key;
   - `http_429` → quota or rate limit;
   - `timeout` / `network` → Gemini slow or no internet;
   - `validation: E…` → the answers broke the output rules (see AI_EVALUATION.md for the rule codes).
3. `Select-String -Path logs\cyberguard.log -Pattern "AI request failed" | Select-Object -Last 10`

**Actions:** fix `.env` (key or model) and **restart the backend** (settings are read at start-up);
wait for the quota to reset; for validation failures, run `python scripts\evaluate_ai.py --client gemini`
to see which rule fails and adjust the prompt.

**Recovered when:** `[RESOLVED]` arrives (fallback rate 30 % or less over the last 10 requests).
**Escalate:** to Farid (AI).

**Live trigger (demo, prepared off-screen):** set `GEMINI_MODEL=gemini-does-not-exist` in `.env`,
restart the backend, click **Explain with AI** on 5 incidents → each answer is the labelled
fallback (HTTP 404, no retry) → RB-09 after 3, M6 after 5. Restore the model and restart afterwards.

---

<a id="rb-07"></a>
## RB-07: Critical incident (FR-22)

**Means:** a new incident was rated Critical: 50 or more events in one window (FR-09a), or a
successful login after 5+ failures from the same source (FR-06d, always Critical). Sent once per
incident (FR-28b).

**First checks:** open the incident from the dashboard (the alert gives its number and analysis
ID); read the evidence lines; ask for the AI explanation; check whether the same source appears in
other incidents.

**Actions:** set the status to **Investigating**; for a login after failures, treat the account as
possibly compromised (reset its password, check what it did next); block the source if the
evidence supports it; set **Resolved** with what was done.

**Escalate:** a successful login after failures always goes to the whole team.

**Live trigger (demo):** upload `samples\auth_sample.log` → 2 Critical incidents → 2 alerts.

---

<a id="rb-08"></a>
## RB-08: Unhandled HTTP 500 errors (FR-26)

**Means:** the backend raised 5 or more unexpected exceptions in 5 minutes (handled errors such
as 400, 404 or 503 are not counted here; they count in M2).

**First checks:** `Select-String -Path logs\cyberguard.log -Pattern "Unhandled error" -Context 0,20 | Select-Object -Last 3`
shows the exception type and the endpoint. Which endpoint, since when, after which change?

**Likely causes:** a bug in recent code; an unexpected input file; a database schema that does not
match the code (run the schema again: `Get-Content database\schema.sql | psql -U cyberguard -d cyberguard`).

**Actions:** reproduce with the same request; fix and add a test; restart the backend.
**Escalate:** to the author of the failing module.

**How it is tested:** we do not ship a way to raise exceptions on purpose, so FR-26 is
**covered by automated tests only** (`backend/tests/test_alerts.py::test_four_500_errors_send_nothing_five_send_one_alert`
and the other `test_500_*` tests).

---

<a id="rb-09"></a>
## RB-09: Gemini failures in a row (FR-27)

**Means:** 3 AI requests in a row failed at Gemini (timeout, HTTP error, invalid output twice).
Users see the labelled rule-based fallback; uploads and incidents work normally.
"Not configured" does not count, because no request was made.

**First checks and actions:** as in [RB-06](#rb-06): read `failure_reason` in `ai_outputs`, fix the
key or model in `.env`, restart the backend.

**Live trigger (demo):** the wrong `GEMINI_MODEL` from RB-06 → the 3rd failure sends this alert.
