# Sample log files

These files are for testing and demonstration only. They contain no real data:

- IP addresses are documentation addresses only: `192.0.2.x`, `198.51.100.x`, `203.0.113.x`.
- Usernames are fake (alice, bob, admin, ...).

The formats are described in `docs/LOG_FORMATS.md`. All syslog lines are dated 10 January. The year comes from the upload date (see README, Known limitations).

## Phase 4 expected parsing results

| File | Lines | Parsed events | Skipped lines |
|---|---|---|---|
| `auth_sample.log` | 74 | 74 | 0 |
| `app_error_sample.log` | 21 | 21 | 0 |
| `web_access_sample.log` | 26 | 26 | 0 |
| `mixed_with_invalid_lines.log` | 13 | 6 | 6 (line numbers 2, 5, 6, 7, 9, 10) |

## Phase 5 expected detections (verified by tests)

The expectations below were checked against the detection rules in `backend/tests/test_detection.py`. The sample files were not changed, and no expectation was adjusted.

| File | Incidents | Suspicious events |
|---|---|---|
| `auth_sample.log` | 3: FAILED_LOGIN_BURST from 198.51.100.23 (Low, 6); LOGIN_SUCCESS_AFTER_FAILURES from 198.51.100.23 (Critical, 6); FAILED_LOGIN_BURST from 203.0.113.77 (Critical, 52) | 59 (6 + 52 failures, plus the 1 success) |
| `app_error_sample.log` | 1: REPEATED_APP_ERROR in `payment` (Low, 6) | 6 |
| `web_access_sample.log` | 1: REPEATED_SERVER_ERROR on `/api/orders` (Low, 5) | 5 |
| `mixed_with_invalid_lines.log` | none | 0 |

Each FR-06a and FR-06d incident for the same IP is a separate incident. The 6 failures are part of both, but the success adds one more suspicious event.

The explanations below describe the design of each file.

### Design notes (Phase 4 and 5)

### `auth_sample.log`

- **Failed-login burst (FR-06a), Low:** 198.51.100.23 has 6 failed logins between 10:05:00 and 10:06:30 (90 seconds). The sliding 2-minute window and the 5-failure threshold are both met.
- **Success after failures (FR-06d), Critical (FR-09b):** the same IP succeeds at 10:06:45, within 2 minutes of its 6 failures.
- **Critical burst (FR-09a, 50 or more events):** 203.0.113.77 has 52 failed logins between 10:20:00 and 10:21:42, with no success. This gives Critical severity.
- **Background traffic, no incident:** the other source IPs have at most 2 failures each and no failure run of 5 or more. Their successes come without a preceding run of 5 failures.

### `app_error_sample.log`

- **Repeated application error (FR-06b), Low:** `Connection to database timed out (code 1042)` appears 6 times between 10:30:05 and 10:35:02 (under 5 minutes). This is an exact repeat here. Normalization of messages is a Phase 5 task.
- **No incident:** the two `Unexpected null value ... product N` lines differ in the product number and are only 2 in total. The `CRITICAL` line and the INFO and WARN lines are single events.

### `web_access_sample.log`

- **Repeated server errors on one endpoint (FR-06c), Low:** `/api/orders` returns HTTP 503 five times between 10:10:00 and 10:14:30, from five different IPs (5 HTTP 5xx on one endpoint within 5 minutes).
- **No incident:** `/api/cart` has 2 HTTP 500 responses. The 404 responses are not 5xx and do not count. One line uses a `+0400` timezone offset and is stored as 10:03:00 UTC.

### `mixed_with_invalid_lines.log`

- **No incident expected.** The file contains 6 valid events and 6 skipped lines. The blank line (line 11) is counted in the 13 lines but is not skipped. Its only purpose is to test the skipped-line count (FR-04) and the mixed-format parsing.
- Skipped lines: 2 (free text), 5 (syslog line with an unknown message), 6 (application line without brackets), 7 (invalid date, Feb 30), 9 (invalid IP address), 10 (invalid month name). Line 11 is blank, so it is not skipped.

## Security test file: `xss_test.log`

This file proves that the dashboard shows log content as text and never runs it (cross-site scripting, XSS). Log files are written by whoever attacks or uses a system, so their content must be treated as untrusted.

- 5 failed logins from 198.51.100.99 whose usernames are HTML/JavaScript (`<script>alert(1)</script>`, `<img/src=x/onerror=alert(2)>`), and 1 application error whose message contains `<img src=x onerror=alert(3)>`.
- Expected result: 6 lines, 6 parsed events, 0 skipped, 1 incident (FAILED_LOGIN_BURST from 198.51.100.99, Low, 5).
- In the browser, the incident's evidence table shows the usernames as plain text. No alert box may appear. See `frontend/MANUAL_TEST_CHECKLIST.md`.
