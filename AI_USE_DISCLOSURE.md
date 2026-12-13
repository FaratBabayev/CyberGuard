# AI use disclosure (DRAFT: the team completes and checks this)

> **Status: draft.** This file is a template. The facts in square brackets must be filled in by the
> people who did the work, honestly, before the presentation. Do not submit it with brackets left in.
> Delete this note when it is complete.

## 1. AI in the product (runtime)

- **What:** Google Gemini, called from the backend for incident explanations (FR-18) and analysis
  summaries (FR-19). The detection rules do not use AI.
- **Model and version:** [GEMINI_MODEL value used for the demo and for the evaluation run].
- **Data sent:** sanitized facts only (see AI_DESIGN.md §2). No usernames, full IP addresses or raw log lines.
- **Failure behaviour:** labelled rule-based text (AI_DESIGN.md §4). The fallback is never presented as AI.
- **Measured quality:** AI_EVALUATION.md. The fake-client numbers are not evidence about Gemini; the
  real-Gemini section is filled in by [name] on [date].

## 2. AI in building the project (development)

Describe, for each team member, which AI tools were used and for what. Be specific and honest; "some help"
is not enough.

| Who | Tool and version | Used for | Not used for | Checked by |
|---|---|---|---|---|
| [Name, role] | [e.g. Claude Code, model] | [e.g. drafting test cases, explaining a stack trace] | [e.g. writing the security decisions] | [how the output was checked: tests, review, manual run] |
| [Name, role] | [tool] | [use] | [not used for] | [check] |
| [Name, role] | [tool] | [use] | [not used for] | [check] |

Notes for the team:
- Code written with AI help went through the same review and tests as the rest (the commit history shows
  every change; the test suite and the security check ran before each commit).
- Decisions on security, authorization and the AI output rules were made by the team and recorded in
  RUBRIC_GAP_ANALYSIS.md and DEVELOPMENT_PLAN.md; [confirm this matches what happened].

## 3. What the team did not use AI for

[List the parts written and reviewed by people only, for example the final report text or the choice of thresholds.]

## 4. Sign-off

| Name | Role | Confirms this disclosure is accurate (initials, date) |
|---|---|---|
| [Name] | Frontend | [ ] |
| [Name] | Backend and database | [ ] |
| [Name] | AI, alerts and monitoring | [ ] |
