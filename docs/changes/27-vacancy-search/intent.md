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

When this is done, the user can (delivered in several PRs, split in the spec):

- click "Run now" on a profile (UC-05) and see the run queued, then running, then finished;
- get vacancies found from one job source, LinkedIn, searched with the profile's criteria, within the browsing limits;
- not see vacancies already processed in earlier runs of the same profile, nor the same vacancy twice; repeats are recognised from the search list, before a vacancy page is opened, so they do not use the page limit (NFR-B3);
- have obvious mismatches dropped by hard filters on salary, location, work type, seniority, stack, excluded companies and visa (rules in Decisions); each dropped vacancy stays visible with its reason (*skipped by filter*);
- open a run page listing vacancies with title, company, status and the skip or failure reason (basic UC-10);
- when the job board blocks the run (login page, CAPTCHA, challenge, restriction) or A-1 is unreachable, see the run stop at once, keep what it already found, and after fixing the cause (e.g. logging in again on A-1) click "Resume run" (UC-08 step 3);
- receive a short email for any run-level problem: blocked by the board, A-1 unreachable, budget stop or run crash. Single failed vacancies appear on the run page only;
- delete a profile and have its runs and vacancies deleted with it (NFR-P4; #26 deletes only the profile and its files);
- do all of this comfortably on a phone.

For the developer: a local eval of vacancy and search extraction against the #24 labelling (`expected.json`, synthetic and private), with a per-field report and no CI gate (#25 is deferred).

## Affected users and systems

- Users: the owner (single-user MVP).
- Systems: the web app (run button, run page), the worker (pipeline), the Browser MCP endpoint A-1 through a gateway with fakes for tests, the LLM provider (extraction), storage of runs and vacancies, email notifications.
- Use cases: UC-05, UC-08, UC-07 steps 1–3 (search, deduplicate against earlier runs, hard filter), UC-10 (basic run details).

## Constraints

- Vision §8 and §9: read-only browsing, polite guest, minimal personal data.
- NFR-B1 to B6 (browsing limits and pace), NFR-R2 (sequential runs), NFR-A2, A4, A5 (A-1 down, failing vacancies), NFR-C2, C3 (LLM cost cap and per-run cost), NFR-S6 (page content is data), NFR-P3 (retention of runs and vacancies), NFR-P4 (deletion), NFR-U1 (360 px).
- Accepted ADRs: ADR-0004 (agent loop in the worker), ADR-0006, ADR-0007 (storage, run lease), ADR-0010 (email), ADR-0011 (gateway allowlists and stop triggers).
- Risk (#24 labelling rule 21): LinkedIn search cards carry no job link, so collecting job ids may need clicks; the click allowlist in ADR-0011 §4 must allow them.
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
3. A vacancy with no value for a filter is kept by that filter (salary, location, work type, seniority, stack), except visa (decision 6).
4. Hard filters: salary, location, work type, seniority, stack, excluded companies, visa.
5. Stack: the vacancy must need the profile's core technology or language, judged by the model against the `stack` of the requirements file, by family, not by exact name (a Java profile accepts Kotlin: both JVM). When the profile's core is AI-first development (AI SDLC), the language does not matter if the vacancy is AI-first. "AI-first development" and "AI SDLC" count as stack items, both when extracted from the requirements file and from vacancies (labelling rule 7); check the #26 extraction prompt and eval for this.
6. Visa: if the profile needs sponsorship, keep only vacancies that state they offer it; a vacancy that does not mention it is dropped. Without that need, visa is not filtered.
7. Seniority: exact match with the profile's list; several values → any of them.
8. Salary in another currency or period is converted only for the filter, with a fixed rate table in code; the user always sees the original values.
9. All positions of the profile are combined into one search (NFR-B2: 2 search pages per source per run).
10. Any run-level problem (blocked by the board, A-1 unreachable, budget stop, run crash) sends an email with a short description. Single failed vacancies are shown on the run page only. This extends UC-08 and ADR-0011 §6, where a challenge is shown but not emailed: see Open questions 1.

## Open questions

1. **Decision 10 changes accepted text.** UC-08 step 2 and ADR-0011 §6 (Notifications) say a login or restriction notifies, while a challenge is only shown in the run and the summary; UC-07 A5 alerts on a budget stop but nothing emails a run crash. To change: UC-08 (every run-level problem emails; a skipped board with a challenge counts, even if the run still completes), UC-07 A5 and a new alternative flow for a crash. ADR-0011 §6 contradicts the decision, and accepted ADRs are not edited casually: does it need an amendment ADR that supersedes that one bullet (as ADR-0012 and ADR-0013 did for theirs), or an edit in place? Owner decides.
2. **Decision 5 and the #26 extraction.** No mention of "AI-first development" or "AI SDLC" was found in the #26 extraction code (`apps/jobfinder/src/jobfinder/llm/extraction.py`, `evals/profile_extraction.py`). Does the owner want this fixed inside #27 (spec) or as a separate small change on #26's extraction?
