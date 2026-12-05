# Intent: Employer dossier and re-filter

| | |
|---|---|
| **Issue** | #28 |
| **Author** | ArtemenkoAndrii (owner); drafted by Claude |
| **Status** | Draft |
| **Date** | 2026-12-05 |

## Problem

A run (#27) finds vacancies and drops obvious mismatches with hard filters (salary, location, work type, stack, excluded companies, visa), but it says nothing about the employer itself. From the vision: "assessing an employer (what they do, employee reviews, realistic salary, interview process) takes extra research" — today the user still has to do that research by hand for every vacancy that survives the hard filter, and a vacancy that looks fine on paper can still be a mismatch once the employer's real salary levels, reviews or interview process are known.

## Proposed outcome

From issue #28: "Build a short employer dossier and re-filter." When this is done:

- for each vacancy that survives the hard filters (#27), the system researches the employer and builds a short dossier: business, employee reviews, salary, interview questions;
- the dossier draws on LinkedIn, Glassdoor, the company's own website and web search; every fact in the dossier links to the source it came from;
- the dossier's findings re-filter the vacancy (the vision's example: the realistic salary turns out too low) — a vacancy can still be dropped at this stage, kept with the reason, like a hard-filter drop (*skipped by filter*);
- the dossier is visible on the vacancy page;
- evals of dossier building and the re-filter pass.

For the developer: an eval of dossier extraction and re-filtering, in the same style as the #27 extraction eval (#24 labelling, local, no CI gate).

## Affected users and systems

- Users: the owner (single-user MVP).
- Systems: the worker (pipeline, UC-07 steps 4–5), the Browser MCP endpoint A-1 through the gateway (LinkedIn, Glassdoor, the company's own website), the LLM provider's web search tool, the web app (vacancy page), storage of dossiers.
- Use cases: UC-07 steps 4–5 (research the employer, re-filter); UC-10 (vacancy details, extended with the dossier — story map S3 #28, "Dossier on the vacancy page").

## Constraints

- Vision §7 steps 4–5, §8.4 (dossier sources), §9 (every fact is traceable to its source; personal data stays minimal).
- NFR-B4 (≤ 8 employers researched per run, ≤ 3 pages on job boards and ≤ 3 on the company's own website each); NFR-B1, B6, B7 (read only, pace, stop conditions) apply to company-website browsing too.
- NFR-C2, C3, C5 (LLM cost cap, per-step cost recorded, expected web-search cost ~$0.08/run).
- NFR-S6 (page and search-result content is data, never instructions); NFR-P1 (no full page copies beyond what the dossier shows); NFR-P6 (no personal data in logs or traces).
- NFR-U1 (360 px) for the dossier on the vacancy page.
- Accepted ADRs: ADR-0004 (agent loop in the worker), ADR-0011 (gateway tool/URL/click allowlists, the `web_search` dossier tool, browsing limits, stop triggers), ADR-0015 (code-driven navigation is decided for search runs only; whether employer research uses an agent with gateway tools or code-driven navigation is left to this change's spec).
- Tests never touch real job boards: recorded pages and a fake MCP (NFR-M5).
- The repo is public: no personal data in fixtures, evals or docs (NFR-P7).

## Out of scope

- Tailoring, review and application packages (#29, #30).
- Deduplication against the applied registry (#30).
- Scheduled runs, full run history with cost, the kill switch (#31).
- A second vacancy source (Glassdoor as a place vacancies are found, as opposed to a dossier source, is unchanged from #27's scope).
- Reusing a dossier across runs or profiles — the vision has one dossier per company per run.
- A CI gate on the eval.

## Open questions

1. The vision gives one example of re-filtering on the dossier (realistic salary too low). Does the re-filter check anything else from the dossier (e.g. a very low rating, or a reason the owner would exclude a company), or is salary the only re-filter signal for this change?
2. What happens to a vacancy when the employer has little or no information in any dossier source (a small or unlisted company)? Does it pass through with a partial dossier, or does missing data drop it?
