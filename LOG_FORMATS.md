# Supported log formats

CyberGuard reads three formats. A file may mix them. Each line is tried against each format in turn. A line that matches none of them is skipped and counted (FR-04). Only the lines that are recognized are stored, and only their extracted fields (never the raw line).

## 1. Authentication (syslog style)

```
Jan 10 10:00:01 web01 sshd[1234]: Failed password for alice from 203.0.113.10 port 22 ssh2
Jan 10 10:00:09 web01 sshd[1240]: Accepted password for alice from 203.0.113.10 port 22 ssh2
```

Recognized messages:

| Message starts with | event_type | outcome | username | source_ip |
|---|---|---|---|---|
| `Failed password for [invalid user ]NAME from IP` | `login_failure` | `failure` | NAME | IP |
| `Accepted password for NAME from IP` or `Accepted publickey for NAME from IP` | `login_success` | `success` | NAME | IP |

- **Time:** syslog has no year or timezone. The year is the year of the upload, and the time is read as **UTC**. See README.md, Known limitations.
- **Severity:** not present in this format, so `log_level` is empty.
- Any other syslog line (for example `Connection closed by ...`) is skipped.
- An invalid IP address or an impossible date (for example Feb 30) makes the line skipped.

## 2. Application error log

```
2026-01-10 10:00:01 ERROR [payment] Connection to database timed out (code 1042)
```

Format: `YYYY-MM-DD HH:MM:SS LEVEL [component] message`

- `LEVEL` is one of `DEBUG`, `INFO`, `WARN`, `WARNING`, `ERROR`, `CRITICAL`, `FATAL`.
- `event_type` is `app_error` for `ERROR`, `CRITICAL` and `FATAL`, and `app_message` for the others.
- `component` is the text in brackets. `message` is the text after the brackets.
- The time is read as UTC.
- Usernames and IP addresses are empty for this format.
- The stored message is the extracted text, unchanged. Grouping similar errors is done later by the detection step.

## 3. Web server access log (Common Log Format)

```
203.0.113.5 - - [10/Jan/2026:10:00:01 +0000] "GET /api/orders HTTP/1.1" 503 512
```

Format: `IP ident user [DD/Mon/YYYY:HH:MM:SS +ZZZZ] "METHOD target PROTOCOL" STATUS BYTES`

- `username` is empty when the user field is `-`.
- `endpoint` is the path of the target, without the query string.
- `http_method` and `http_status` come from the request line and the status code.
- The timezone offset is applied, and the stored time is UTC. For example `14:03:00 +0400` is stored as 10:03:00 UTC.
- The byte count is not stored.
- `event_type` is `http_request`. No outcome is set.

## Rules that apply to all formats

- Missing fields are stored as empty values. They are never invented or guessed.
- Lines longer than 4096 characters are skipped.
- Blank and whitespace-only lines are counted in the total line count, but they are not skipped and do not appear in the skipped line numbers.
- The API reports the number of skipped lines and at most the first 10 skipped line numbers. It never returns the content of a skipped line.
- A file with no recognized lines is rejected with `422 NO_RECOGNIZABLE_EVENTS`, and nothing is saved.
