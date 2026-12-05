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

- for each vacancy that survives the hard filters (#27), the system researches the employer and builds a short dossier: what the company does, rating, pros and cons from reviews, salary levels, interview difficulty and questions (vision §7 step 4);
- the dossier draws on LinkedIn, Glassdoor, the company's own website and web search; every fact in the dossier links to the source it came from; a source that has nothing to add is marked as such, not treated as a failure;
- the dossier's salary re-filters a vacancy whose own listing states no salary — the vacancy's own salary always wins over the dossier's; rating and reviews are shown for the owner to judge and never drop a vacancy by themselves;
- the dossier is visible on the vacancy page;
- evals of dossier building and the salary re-filter pass.

For the developer: an eval of dossier extraction and re-filtering, in the same style as the #27 extraction eval (#24 labelling, local, no CI gate).

## Affected users and systems

- Users: the owner (single-user MVP).
- Systems: the worker (pipeline, UC-07 steps 4–5), the Browser MCP endpoint A-1 through the gateway (LinkedIn, Glassdoor, the company's own website), the LLM provider's web search tool, the web app (vacancy page), storage of dossiers.
- Use cases: UC-07 steps 4–5 (research the employer, re-filter); UC-10 (vacancy details, extended with the dossier — story map S3 #28, "Dossier on the vacancy page").

## Constraints

- Vision §7 steps 4–5, §8.4 (dossier sources), §9 (every fact is traceable to its source; personal data stays minimal).
- Glassdoor reality, from spike #2 ([browser-flows.md](../../spikes/browser-flows.md) §3): overview and rating are open, but a rating can rest on a single review; review texts and salaries sit behind the give-to-get wall even when logged in; interview questions were not checked; Glassdoor search hit a Cloudflare challenge on 2 of 3 attempts. The realistic salary will mostly come from web search, not Glassdoor. The Glassdoor part of the A-1 validation open item ([architecture.md](../../architecture.md) §9) is still open and belongs to this change.
- NFR-B4 and [ADR-0011](../../adr/0011-browser-automation-policy.md) §5 cap employer research at 8 per run; the owner's decision below raises this to 20, which needs a new ADR amending ADR-0011 §5, proposed together with the spec. NFR-B1, B6, B7 (read only, pace, stop conditions) apply to company-website browsing too.
- NFR-C2, C3 (LLM cost cap, per-step cost recorded); NFR-C5's ~$0.08/run web-search estimate is being recalculated for this change (owner's decision on cost, below).
- NFR-S6 (page and search-result content is data, never instructions); NFR-P1 (no full page copies beyond what a package shows; reviewer and interviewer names appearing in reviews are never stored); NFR-P3 (dossiers of vacancies not applied to are kept 90 days); NFR-P6 (no personal data in logs or traces).
- NFR-U1 (360 px) for the dossier on the vacancy page.
- "One dossier per company per run" is UC-07 step 4, not the vision.
- Accepted ADRs: ADR-0004 (agent loop in the worker), ADR-0011 (gateway tool/URL/click allowlists, the `web_search` dossier tool, browsing limits — §5 to be amended, stop triggers), [ADR-0014](../../adr/0014-run-problem-notifications.md) (a run-level problem notifies the owner; a second dossier failure in a run is a run-level problem, see Decisions below), ADR-0015 (code-driven navigation is decided for search runs only; whether employer research uses an agent with gateway tools or code-driven navigation is left to this change's spec).
- Tests never touch real job boards: recorded pages and a fake MCP (NFR-M5).
- The repo is public: no personal data in fixtures, evals or docs (NFR-P7).

## Decisions (owner)

1. Dossier content follows vision §7 step 4: what the company does, rating, pros and cons from reviews, salary levels, interview difficulty and questions.
2. Re-filter: salary only, and only when the vacancy's own listing states no salary — the vacancy's own salary wins. Rating and reviews are shown in the dossier for the owner to judge; they never drop a vacancy.
3. Little or no data from a dossier source is not a failure: the vacancy passes with a partial dossier that marks which sources had nothing (UC-07 A4).
4. A dossier failure (every source errored, or the dossier step itself failed — not a source that answered with no data) is a defect to fix. First failure in a run: keep the vacancy without a dossier, marked as such, and the run continues. A second failure in the same run stops the run and emails the owner (ADR-0014). Whether a vacancy without a dossier is retried in the next run follows #27's retry rules; the spec decides.
5. Limit: research every employer that passes the hard filters, up to **20 per run**. This supersedes NFR-B4 and ADR-0011 §5 (currently 8); a new ADR amending ADR-0011 §5 is proposed together with the spec.
6. Cost: the owner accepts about **$0.25 per run**. With up to 20 employers and the three web-search topics of ADR-0011 §2, web search alone could reach ~$0.60/run; the spec recalculates NFR-C5 with the cost-guard skill and, if it exceeds $0.25, proposes how to fit (e.g. fewer searches per company).

## Out of scope

- Tailoring, review and application packages (#29, #30).
- Deduplication against the applied registry (#30).
- Scheduled runs, full run history with cost, the kill switch (#31).
- A second vacancy source (Glassdoor as a place vacancies are found, as opposed to a dossier source, is unchanged from #27's scope).
- Reusing a dossier across runs or profiles — UC-07 step 4 has one dossier per company per run.
- A CI gate on the eval.

## Open questions

None at the moment.
