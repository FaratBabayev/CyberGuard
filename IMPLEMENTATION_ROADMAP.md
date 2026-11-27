# Implementation Roadmap — CyberGuard

This document outlines the main development phases for CyberGuard. The project proposal remains the reference for requirements, features, technology choices and team responsibilities.

## Phase 1 — Project setup and API adaptation

- Create the new CyberGuard repository structure.
- Reuse the existing Assignment 2 FastAPI REST API as the foundation.
- Adapt its authentication, mock Bearer tokens, user/admin roles, incident routes, validation and error handling.
- Keep the original Assignment 2 repository unchanged.
- Set up PostgreSQL and connect the backend to the database.
- Configure environment variables and `.env` handling.

## Phase 2 — Log upload and parsing

- Implement `.log` and `.txt` file upload.
- Validate file extensions, size and content.
- Parse the three supported log formats.
- Extract the required event information.
- Report unrecognized lines and delete temporary uploaded files after parsing.
- Store parsed events and analysis information in PostgreSQL.

## Phase 3 — Detection and incident management

- Implement the four detection rules described in the proposal.
- Mark suspicious events and calculate incident severity.
- Create incidents and link them to their corresponding analyses.
- Implement incident listing, details, filtering and status updates.
- Store incidents and related information in PostgreSQL.

## Phase 4 — Frontend development

- Build the CyberGuard dashboard using HTML, CSS and vanilla JavaScript.
- Implement file upload and validation feedback.
- Display analysis results, dashboard statistics, incidents and analysis history.
- Add incident details, filters and status updates.
- Make the interface responsive.

Frontend development can proceed alongside backend work using agreed API response formats. Final integration will happen when the required endpoints are available.

## Phase 5 — AI integration

- Integrate the Google Gemini API.
- Prepare sanitized evidence before sending information to Gemini.
- Implement incident explanations and analysis summaries.
- Handle AI failures and timeouts without losing analysis results.
- Store generated AI outputs in PostgreSQL.

## Phase 6 — Telegram alerts and monitoring

- Implement Telegram notifications for critical incidents.
- Add alerts for repeated backend errors and consecutive AI failures.
- Implement the `/health` endpoint.
- Develop the separate health-checker process.
- Implement alert cooldowns and duplicate notification prevention.

## Phase 7 — Integration and testing

- Connect the frontend and backend.
- Test the complete workflow: upload, parsing, detection, incident creation, AI explanation and dashboard display.
- Test authentication and role-based authorization.
- Test error handling, monitoring and Telegram notifications.
- Check security requirements, including secret management and sanitized AI requests.
- Fix identified issues and verify the main project requirements.

## Phase 8 — Final preparation

- Complete the README with installation, configuration, running and usage instructions.
- Record final test results.
- Prepare the project demonstration.
- Check the final repository and submission files.