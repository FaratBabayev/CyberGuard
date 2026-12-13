# Presentation outline (10 minutes)

Order: problem → use cases → system → AI → monitoring → live demo. Each claim names the demo step
that proves it (step IDs from USE_CASES.md). Speaker names are the proposal; the team changes them if needed.

| Time | Section | Speaker | Slides and claims | Proof in the demo |
|---|---|---|---|---|
| 0:00–1:00 | Problem | Elgun | A security analyst has log files and no quick way to see the important patterns. Claim: CyberGuard finds them and shows the evidence. | — |
| 1:00–2:00 | Use cases | Farat | The six use cases (USE_CASES.md), actors on one slide. | D1–D6 are the steps shown live |
| 2:00–3:30 | System | Elgun | Browser → FastAPI → PostgreSQL; sign-in with server-side sessions and two roles; detection rules FR-06a–d. Claim: every rule is tested and the server checks every request. | D1 (two roles), D2 (upload → incidents) |
| 3:30–5:00 | AI | Farid | Sanitized facts only; output rules; one retry; labelled fallback. Claim: AI text is checked, and if it fails the user sees a labelled fallback, not an error. Numbers from AI_EVALUATION.md. | D4 (AI badge, then fallback badge) |
| 5:00–6:30 | Monitoring | Farid | Six metrics, thresholds and reasons (MONITORING.md); every alert names metric, value, threshold and runbook. Say plainly which are live and which are tests only (M1, M5, FR-26). | D6 (live alerts, see below) |
| 6:30–9:00 | Live demo | All (each runs their part) | D1 → D2 → D3 → D4 → D5 → D6 in that order (see below) | as listed |
| 9:00–10:00 | Limits and questions | Farat | What is not done: real traffic tuning, in-memory request metrics, fallback text is templates, AI can still be wrong. | — |

## Demo order and what each step proves

| Step | Action | Proves | Set up before |
|---|---|---|---|
| D1 | Sign in as analyst, then as viewer; show the role in the header | UC-01, server-side roles | Two accounts created with `scripts\manage_users.py` |
| D2 | Upload `samples\auth_sample.log` | UC-02: 2 Critical incidents, FR-22 Telegram alert arrives on the phone | Telegram configured in `.env` |
| D3 | Open a Critical incident, set Investigating | UC-03: audit line shows who changed it | — |
| D4 | Explain with AI (normal), then with the wrong model | UC-04: AI badge; fallback badge with reason, HTTP 200 | Wrong model prepared off-screen; restore after |
| D5 | Viewer account: buttons hidden; direct API call refused | UC-05: server refuses (403), not only the UI | Viewer account |
| D6a | Upload `auth_sample.log` a second time | M4 alert (4 Critical in 60 min ≥ 3) | after D2 |
| D6b | Five explanations with the wrong model | RB-09 (FR-27) after 3, M6 after 5 | after D4 |
| D6c | `python scripts\send_requests.py --count 30`, stop PostgreSQL, press Enter | M2 alert, handled 503s counted | the very last database step; PostgreSQL restarted afterwards |
| D6d | Stop the backend (Ctrl+C), wait for the checker | M3 alert after 3 failed checks; start again → `[RESOLVED]` | health checker on the second computer; **do this last** |

Not shown live (say so): M1 and M5 (automated tests only), FR-26 (automated tests only).

## Questions the team should be ready for

- *Why not a fault switch to demonstrate alerts?* We decided against it: only real triggers are shown.
- *Can an attacker see log contents through the alerts?* No: alerts carry metric values and the incident
  number; a test checks that Telegram messages contain no log lines or usernames.
- *Why are request metrics in memory?* One process, 15-minute window, cheap, and M2 keeps working when the
  database is down. A restart resets them; this is documented.
- *How do you know the AI does not invent facts?* It only gets sanitized facts and is checked for format,
  privacy and severity. It can still write a wrong sentence; the page says to check against the evidence.
