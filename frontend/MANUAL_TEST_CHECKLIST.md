# Manual test checklist: dashboard

Use this list before a pull request that changes the frontend, and before the demo.
Automated checks live in `backend/tests/test_frontend.py` (page structure, XSS rule) and
`backend/tests/test_integration_api.py` (the same flows through the API).

## Setup

1. Activate the virtual environment and create the tables:
   ```
   .venv\Scripts\Activate.ps1
   python database\init_db.py
   ```
2. Start with an empty database so the numbers below match. In pgAdmin (Query Tool on `cyberguard`):
   ```sql
   TRUNCATE analyses RESTART IDENTITY CASCADE;
   ```
3. Start the server and open http://127.0.0.1:8001/
   ```
   python -m uvicorn backend.app.main:create_app --factory --reload --port 8001
   ```
4. Open the browser developer tools (F12) → **Console**, and keep it open. It must show no red JavaScript errors.
   (A red line for a 404 or 422 network response is expected in the error tests below.)

Write **OK** or the problem next to each step.

## 0. Sign-in and roles (D-16)

Create the users first (setup step 6 in `README.md`). The server is the real check; these steps confirm the browser experience.

| # | Step | Expected |
|---|---|---|
| 0.1 | Open http://127.0.0.1:8001/ without signing in | Redirected to the sign-in page. |
| 0.2 | Sign in with a wrong password | "The username or password is wrong." The password field is cleared. |
| 0.3 | Sign in as the **analyst** | Dashboard opens. The header shows the username, an `analyst` badge and **Sign out**. |
| 0.4 | Open an incident link, sign out, open the same link again, sign in | After signing in you are back on that incident. |
| 0.5 | Sign in as the **viewer** | Blue read-only notice. No upload form, no status form, no **Explain with AI** / **Summarize with AI** buttons. Data and saved AI text are visible. |
| 0.6 | As the viewer, open http://127.0.0.1:8001/docs and try `PATCH /api/v1/incidents/1/status` | 403 `FORBIDDEN` (the server refuses even though the browser hid the button). |
| 0.7 | F12 → Application → Cookies | `cg_session` is marked HttpOnly and SameSite Strict. Nothing is stored in Local Storage. |
| 0.8 | Click **Sign out**, then press the browser's Back button | The page cannot load data and returns to the sign-in page. |

## 1. Empty state

| # | Step | Expected |
|---|---|---|
| 1.1 | Open the dashboard | All numbers are 0. "No incidents yet." "No analyses yet." |
| 1.2 | Open **Analysis history** | "No analyses yet." |

## 2. Upload (FR-01, FR-02a, FR-02b, FR-03, FR-04)

| # | Step | Expected |
|---|---|---|
| 2.1 | Upload `samples/auth_sample.log` | Green message. 74 parsed, 0 skipped, 59 suspicious, 3 incidents (Low 1, Critical 2). Links to the 2 Critical incidents. |
| 2.2 | Look at the Incidents list | It is filtered to this analysis and shows 3 incidents. The address bar shows `?analysisId=1`. |
| 2.3 | Upload `samples/mixed_with_invalid_lines.log` | 6 parsed, 6 skipped. "Lines that could not be interpreted: 2, 5, 6, 7, 9, 10." 0 incidents. |
| 2.4 | Upload `samples/app_error_sample.log` and `samples/web_access_sample.log` | 1 Low incident each. |
| 2.5 | Choose any `.pdf` or `.docx` file | Red message: only .log and .txt files are supported. Nothing is uploaded. |
| 2.6 | Upload a `.txt` file containing only `hello` | Red message from the server: no line matches a supported log format. Nothing saved. |
| 2.7 | Upload an empty `.log` file | Red message: the file is empty. |
| 2.8 | After all uploads, open the project folder `uploads/` | No files left behind (FR-16). |

## 3. Dashboard statistics (FR-12)

| # | Step | Expected |
|---|---|---|
| 3.1 | Look at **Overview** after section 2 | 127 parsed events, 70 suspicious events. Low 3, Medium 0, High 0, Critical 2. |
| 3.2 | **Recent analyses** | The 4 uploads, newest first. Each name opens that analysis. |

## 4. Incident list and filters (FR-10, FR-13)

| # | Step | Expected |
|---|---|---|
| 4.1 | Click **Reset** | All 5 incidents, newest first. |
| 4.2 | Severity **Critical** → Apply | 2 incidents. |
| 4.3 | Status **Investigating** → Apply (Severity: All) | "No incidents match these filters." |
| 4.4 | Analysis ID **0** → Apply | The browser shows a hint that the value must be 1 or more; the list is not reloaded. (Letters cannot be typed into the field.) |
| 4.5 | Reload the page with filters set | The filters stay (they are in the address). |

## 5. Incident details and status (FR-10, FR-11)

| # | Step | Expected |
|---|---|---|
| 5.1 | Open the Critical "Failed login burst from 203.0.113.77" | Peak count 52, Evidence count 52, time window, source IP. Evidence table with Previous/Next if more than one page. |
| 5.2 | Change status to **Investigating** → Save | Green "Incident status updated." Badge, "Last status change" and "Status changed by" (your username) update. |
| 5.3 | Reload the page | Status is still Investigating. |
| 5.4 | Back on the dashboard | Incidents by status: Open 4, Investigating 1. |
| 5.5 | Open `incident.html?id=99999` | Red message: incident not found. |

## 6. Analysis history (FR-17)

| # | Step | Expected |
|---|---|---|
| 6.1 | Open **Analysis history** | 4 rows, newest first, with counts per severity. |
| 6.2 | Click `auth_sample.log` | Summary cards (74 lines, 74 parsed, 0 skipped, 59 suspicious, 3 incidents) and its 3 incidents. |
| 6.3 | Open `analyses.html?id=abc` | Red message: the analysis ID is not valid. |

## 7. Security: log content is shown as text (XSS)

| # | Step | Expected |
|---|---|---|
| 7.1 | Upload `samples/xss_test.log` | 6 parsed, 1 incident (Low). **No alert box appears.** |
| 7.2 | Open its incident | The Username column shows `<script>alert(1)</script>` and `<img/src=x/onerror=alert(2)>` as text. No alert box, no broken image. |
| 7.3 | Console | No "Content Security Policy" violations. |

## 8. Responsive layout (FR-14)

In developer tools, click the phone/tablet icon (Toggle device toolbar).

| # | Step | Expected |
|---|---|---|
| 8.1 | Width **360px**: dashboard, incident page, history | No sideways scrolling of the page. Cards stack. Wide tables scroll inside their own box. |
| 8.2 | Width **768px** | Filters in a row of three. |
| 8.3 | Width **1920px** | Content centered, readable line length. |

## 9. Keyboard and readability

| # | Step | Expected |
|---|---|---|
| 9.1 | Use only **Tab** / **Enter** to upload a file, filter, open an incident and save a status | Everything reachable; a yellow focus outline shows where you are. |
| 9.2 | Severity badges | Each shows its text (Low/Medium/High/Critical), not only a color. |

## 10. Backend still fine

| # | Step | Expected |
|---|---|---|
| 10.1 | Open http://127.0.0.1:8001/health | JSON with `"status": "ok"`. |
| 10.2 | Open http://127.0.0.1:8001/docs | Swagger page loads. |
| 10.3 | Open http://127.0.0.1:8001/api/v1/nothing | JSON error `NOT_FOUND`, not an HTML page. |
