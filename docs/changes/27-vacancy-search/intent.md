# Intent: Vacancy search and filtering

| | |
|---|---|
| **Issue** | #27 |
| **Author** | ArtemenkoAndrii (owner); drafted by Claude |
| **Status** | Draft |
| **Date** | 2026-12-03 |

## Problem

A search profile (#26) exists, but nothing uses it: the user still has to open the job board, repeat the search and read vacancies to see that most are irrelevant (salary, location, stack). Repeated runs also show the same vacancies again.

## Proposed outcome

From issue #27: "Find vacancies from one source and drop obvious mismatches."

When this is done, the user can:

- click "Run now" on a profile (UC-05) and see the run queued, then running, then finished;
- get vacancies found from one job source, LinkedIn, searched with the profile's criteria, within the browsing limits;
- not see vacancies already processed in earlier runs of the same profile, nor the same vacancy twice;
- have obvious mismatches dropped by hard filters on salary, location, work type, stack and excluded companies; a vacancy that does not show a value (e.g. no salary) is kept, not dropped; each dropped vacancy stays visible with its reason (*skipped by filter*);
- open a run page listing vacancies with title, company, status and the skip or failure reason (basic UC-10);
- when the job board blocks the run (login page, CAPTCHA, challenge, restriction) or A-1 is unreachable, see the run stop at once, keep what it already found, and receive an email (UC-08), and after fixing the cause (e.g. logging in again on A-1) click "Resume run" (UC-08 step 3);
- delete a profile and have its runs and vacancies deleted with it (NFR-P4; #26 deletes only the profile and its files);
- do all of this comfortably on a phone.

For the developer: a local eval of vacancy and search extraction against the #24 labelling (`expected.json`, synthetic and private), with a per-field report and no CI gate (#25 is deferred).

## Affected users and systems

- Users: the owner (single-user MVP).
- Systems: the web app (run button, run page), the worker (pipeline), the Browser MCP endpoint A-1 through a gateway with fakes for tests, the LLM provider (extraction), storage of runs and vacancies, email notifications.
- Use cases: UC-05, UC-08, UC-07 steps 1–3 (search, deduplicate against earlier runs, hard filter), UC-10 (basic run details).

## Constraints

- Vision §8 and §9: read-only browsing, polite guest, minimal personal data.
- NFR-B1 to B6 (browsing limits and pace), NFR-R2 (sequential runs), NFR-A2, A4, A5 (A-1 down, failing vacancies), NFR-C2, C3 (LLM cost cap and per-run cost), NFR-S6 (page content is data), NFR-P4 (deletion), NFR-U1 (360 px).
- Accepted ADRs: ADR-0004 (agent loop in the worker), ADR-0006, ADR-0007 (storage, run lease), ADR-0010 (email), ADR-0011 (gateway allowlists and stop triggers).
- Tests never touch real job boards: recorded pages, fake MCP.
- The repo is public: eval data is synthetic or private; no personal data committed.

## Out of scope

- A second job source (Glassdoor).
- Deduplication against the applied registry and merging across sources (#30, #27 has one source).
- Employer dossier, re-filter, tailoring, review, packages (#28–#30).
- Scheduled runs and the full run history with counts and cost (#31); the kill switch (#31).
- Pausing the schedule for a board after a restriction (UC-08 A1), since there is no schedule yet.
- A CI gate on the eval (#25).

## Decisions (owner)

1. The first source is LinkedIn.
2. "Resume run" (UC-08 step 3) is part of #27.
3. A vacancy with missing salary or location is kept by the hard filter.
4. Work type and excluded companies are hard filters in #27, together with salary, location and stack.

## Open questions

None at the moment.
