# Monitoring

How CyberGuard watches itself: six metrics, what each threshold means, how an alert reaches the
team, and what to do (RUNBOOK.md). The dashboard's **System health** panel shows the same values.

## The six metrics

| ID | Category | Metric and definition | Computed in | Threshold | Why this threshold | Alert channel | Runbook | Live trigger or tests only |
|---|---|---|---|---|---|---|---|---|
| M1 | System | API p95 response time, last 5 min, ≥ 20 requests; uploads and AI requests excluded | `monitoring/request_metrics.py` (memory) | > 1500 ms | The dashboard makes 3–4 API calls per page; a p95 above 1.5 s makes pages feel broken. | Telegram `[ALERT][SYSTEM]` | [RB-01](RUNBOOK.md#rb-01) | **Tests only** (no honest way to slow the real API) |
| M2 | System | 5xx error rate including handled 503s, last 5 min, ≥ 20 requests | `request_metrics.py` (memory) | > 5 % | More than 1 failed request in 20 means users regularly see errors. | Telegram `[ALERT][SYSTEM]` | [RB-02](RUNBOOK.md#rb-02) | **Live:** stop PostgreSQL, run `scripts\send_requests.py` |
| M3 | System | Failed health checks in a row, one check every 60 s (FR-25) | `monitoring/health_checker.py` (separate process) | ≥ 3 | Three minutes of failures ignores one network blip but alerts before an analyst notices. | Telegram `[ALERT][SYSTEM]`, `[RESOLVED]` | [RB-03](RUNBOOK.md#rb-03) | **Live:** stop the backend (last step) |
| M4 | Business | Critical incidents created in the last 60 min | SQL on `incidents` (`monitoring/evaluator.py`) | ≥ 3 | Each Critical incident already alerts; three in an hour suggests a coordinated attack. | Telegram `[ALERT][BUSINESS]` | [RB-04](RUNBOOK.md#rb-04) | **Live:** upload `samples\auth_sample.log` twice |
| M5 | AI | AI p95 latency over the last 20 Gemini requests (≥ 5, past 24 h), from `ai_outputs.latency_ms` | SQL on `ai_outputs` | > 8000 ms | The UI promises an answer within 20 s; a p95 over 8 s means timeouts are near. | Telegram `[ALERT][AI]` | [RB-05](RUNBOOK.md#rb-05) | **Tests only** (`test_evaluator.py`, stored latencies) |
| M6 | AI | AI fallback rate over the last 10 AI rows (≥ 5, past 24 h): share not showing a Gemini answer | SQL on `ai_outputs.status` | > 30 % | If almost one answer in three is the template, the AI feature is effectively down. | Telegram `[ALERT][AI]` | [RB-06](RUNBOOK.md#rb-06) | **Live:** wrong `GEMINI_MODEL`, 5 × Explain with AI |

Event alerts keep their own sections: FR-22 Critical incident ([RB-07](RUNBOOK.md#rb-07), live: upload
`auth_sample.log`), FR-26 burst of unhandled 500s ([RB-08](RUNBOOK.md#rb-08), **tests only**), FR-27 AI
failures in a row ([RB-09](RUNBOOK.md#rb-09), live with the wrong model).

## How a metric alert works

1. After each `/api/v1` request, the backend checks the metrics at most every 15 seconds, in a
   background thread-pool call, so a slow database never delays a response. Tests switch this off and
   call the evaluator directly.
2. A breach sends **one** message: `[ALERT][SYSTEM] M2 5xx error rate = 62 % (threshold > 5 %, last 5 min, handled 503s included). Runbook: RUNBOOK.md#rb-02`.
3. While it stays breached, the same metric alerts at most once every 10 minutes (FR-28a, per-metric cooldown).
4. When it is back under the threshold, one `[RESOLVED]` message is sent.
5. Every sent alert is stored in `sent_alerts` (type, metric, value, threshold, message). The dashboard lists the latest ten.
6. Messages contain no log lines, usernames, IP addresses, prompts or secrets (checked by `test_security.py`).

With PostgreSQL down, M1 and M2 still work (memory), and M4–M6 show **no data**. They never show a
false zero. "No data" is also shown when there are fewer samples than the minimum.

## Limits (be honest in the demo)

- Request metrics live in memory: a restart clears them. The AI and business metrics come from the database.
- M3 needs the health checker running on another computer or terminal; the backend cannot report that it is down.
- The 10-minute cooldown and the 15-second check interval are fixed in code (`alerts/cooldown.py`, `monitoring/evaluator.py`).
- Metric alerts are only as good as the thresholds: they were chosen for a single-team, local tool and are
  reviewed after the demo, not tuned on real traffic.

## Where to look

| What | Where |
|---|---|
| Values, thresholds and reasons (JSON) | `GET /api/v1/monitoring/metrics` (any signed-in user) |
| Dashboard | **System health** panel on the dashboard |
| Catalogue | `backend/app/monitoring/thresholds.py` |
| Logs | `logs\cyberguard.log` (lines with `Metric alert sent`, `Metric resolved`) |
| Alert history | table `sent_alerts` |
