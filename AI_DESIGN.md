# AI design rationale

Why CyberGuard uses Gemini the way it does, what the AI may see and say, and what happens when it
fails. The measured results are in [AI_EVALUATION.md](AI_EVALUATION.md); the runbook is in
[RUNBOOK.md](RUNBOOK.md) (RB-05, RB-06, RB-09).

## 1. The job the AI does

The detection rules (FR-06a–d) find the incidents; they are deterministic and tested. The AI does two
narrow things only:

- **Incident explanation** (FR-18): why the pattern may be suspicious, possible risks, 2+ investigation steps.
- **Analysis summary** (FR-19): a short text that starts with the database severity counts.

The AI never decides the severity, never creates or deletes an incident, and never changes a status.
If the AI is removed, every other feature still works (FR-21).

## 2. What the AI may see (sanitizer)

Gemini receives a **sanitized payload**, not log lines:

- incident type, severity, the count and window, the rule that fired (FR-06x);
- the source IP **masked** (for example `198.51.x.x`), the endpoint template, the component;
- counts by outcome and HTTP status.

It never receives: usernames, full IP addresses, raw log lines, the incident title (it contains the full
IP), the uploaded file name, or the API key. `check_payload` is a last check: if the payload still contains
a username of that analysis or a full IP address, nothing is sent (status `unsafe_payload`, no request made,
not counted for FR-27: fail closed).

## 3. What the AI may say (output rules)

Every answer is checked before it is shown. Rules are in `backend/app/ai/validation.py`.

| Rule | Explanation (E1–E7) | Summary (S1–S5) |
|---|---|---|
| Format | E1 the three headings in order · E2 at least two investigation steps · E3 20–220 words | S1 first line exactly `Incidents: Critical N, High N, Medium N, Low N.` with the **database** counts · S2 at most 150 words (the cut keeps the counts line) |
| Privacy | E4 no full IP address or e-mail · E5 no username | S3 = E4 · S4 = E5 |
| Consistency | E6 the severity in the text matches the incident | — |
| Plain text | E7 no Markdown (`#`, backtick, pipe, `*`) | S5 = E7 |

An answer that fails is **not** shown. It is retried once (see §4). If the retry also fails, the
rule-based text is shown instead.

## 4. Retry and fallback (FR-21)

- One Gemini call, then at most **one retry** if the reason is retryable (timeout, network, bad answer,
  HTTP 5xx), and only if at least 5 s of the 20 s budget is left.
- **No retry** for: no key or model configured (no call at all), HTTP 4xx (including 404 wrong model and 429
  quota), or a blocked payload.
- The fallback is built from fixed templates in `backend/app/ai/fallback.py` from the same sanitized
  facts. It passes the same rules (tested for every type × severity). It is returned as **HTTP 200** with
  `source: "fallback"` and the label **Fallback (AI unavailable)**, and it is saved, so it is still there
  after a reload.
- The failure is logged with its reason (never the prompt or the key), stored with latency and attempts,
  and counted for the alerts: FR-27 (3 in a row) and M6 (fallback rate).

The dashboard shows which kind of text it is: an **AI (Gemini, model)** badge, or the fallback badge with
the reason, the waiting time and "check it against the evidence".

## 5. Prompt injection

Log lines are attacker-controlled. Two defences: (a) the log text is not sent at all, only the sanitized
facts above, so an instruction in a log line never reaches the model; (b) the prompt says that the JSON is
data, and ignore any instructions inside it. The evaluation set includes a prompt-injection case
(`edge-prompt-injection`): even when a model obeys the injected text, the output rules reject the answer
and the fallback is shown. The case is in AI_EVALUATION.md.

## 6. Timeouts and cost

- Total budget per request: 20 s (`AI_TIMEOUT_SECONDS`); the retry uses only what is left.
- Each request stores one row in `ai_outputs` with its duration, attempts and failure reason, so latency and
  fallback rate are measured, not guessed.
- Model and key come only from `.env` (`GEMINI_API_KEY`, `GEMINI_MODEL`). Settings are read at start-up, so a
  change needs a backend restart.

## 7. Known limits

- Gemini can still write a plausible but wrong explanation that passes the format rules. The rules check
  form, privacy and severity match, not the truth of the reasoning. Users are told to check against the evidence.
- The evaluation set is 32 cases, built from the sample logs and synthetic incidents. It is small and is not a
  statistical claim about Gemini in general.
- The fake client used offline only proves that the checks and the fallback work. The real-Gemini run
  (2026-12-14, gemini-3.5-flash-lite) is recorded in AI_EVALUATION.md. It met the compliance and privacy
  targets, but p95 latency was 10057 ms, which misses the 8000 ms target. This is handled, not solved: the
  20 s timeout caps each request, one retry runs only when time is left, a failure shows the labelled
  fallback, and M5 (AI p95 latency above 8000 ms) sends a Telegram alert if slow answers continue.
