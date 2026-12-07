# Intent: Employer dossier and re-filter

| | |
|---|---|
| **Issue** | #28 |
| **Author** | ArtemenkoAndrii (owner); drafted by Claude |
| **Status** | Accepted |
| **Date** | 2026-12-05 |

## Problem

A run (#27) finds vacancies and drops obvious mismatches with hard filters (salary, location, work type, stack, excluded companies, visa), but it says nothing about the employer itself. From the vision: "assessing an employer (what they do, employee reviews, realistic salary, interview process) takes extra research" — today the user still has to do that research by hand for every vacancy that survives the hard filter, and a vacancy that looks fine on paper can still be a mismatch once the employer's real salary levels, reviews or interview process are known.

## Proposed outcome

From issue #28: "Build a short employer dossier and re-filter." When this is done:

- for each vacancy that survives the hard filters (#27), the system researches the employer and builds a short dossier: what the company does, rating, pros and cons from reviews, salary levels, interview difficulty and questions (vision §7 step 4);
- the dossier is built by a **web-search-only agent for the MVP**: no A-1 browsing for the dossier. The agent uses the LLM provider's hosted web search, which finds LinkedIn, Glassdoor, company-site and salary pages through search; every fact in the dossier keeps the URL of the search result it came from. Data a search cannot see (e.g. much of Glassdoor) is simply missing, not a failure;
- the dossier's salary re-filters a vacancy whose own listing states no salary — the vacancy's own salary always wins over the dossier's; rating and reviews are shown for the owner to judge and never drop a vacancy by themselves;
- the dossier is visible on the vacancy page;
- evals of dossier building and the salary re-filter pass.

For the developer: an eval of dossier extraction and re-filtering, in the same style as the #27 extraction eval (#24 labelling, local, no CI gate).

## Affected users and systems

- Users: the owner (single-user MVP).
- Systems: the worker (pipeline, UC-07 steps 4–5), the LLM provider's hosted web search tool (no A-1 involvement for the dossier), the web app (vacancy page), storage of dossiers.
- Use cases: UC-07 steps 4–5 (research the employer, re-filter); UC-10 (vacancy details, extended with the dossier — story map S3 #28, "Dossier on the vacancy page").

## Constraints

- Vision §7 steps 4–5, §8.4 (dossier sources), §9 (every fact is traceable to its source; personal data stays minimal).
- Glassdoor reality, from spike #2 ([browser-flows.md](../../spikes/browser-flows.md) §3): overview and rating are open to a logged-in browser, but a rating can rest on a single review, review texts and salaries sit behind the give-to-get wall, interview questions were not checked, and Glassdoor search itself hit a Cloudflare challenge on 2 of 3 attempts. This is part of why the owner chose web search over A-1 browsing for the dossier (decision 6): browsing Glassdoor directly was not going to be fruitful either. Web search can only use what is itself findable and public, so Glassdoor content stays thin for this change too (decision 3).
- NFR-B4 and [ADR-0011](../../adr/0011-browser-automation-policy.md) §5 cap employer research at 8 per run; the owner's decision below raises this to 20, which needs a new ADR amending ADR-0011 §5, proposed together with the spec; until it is accepted, the limit stays 8.
- NFR-C2, C3 (LLM cost cap, per-step cost recorded); NFR-C5 is updated for this change to ~$0.31–0.53 per run at the 20-employer limit, accepted by the owner (decision 11).
- NFR-S6 (search-result content is data, never instructions; a cited URL is trusted only when the search itself returned it, decision 10); NFR-P1 (no full page copies beyond what a package shows; reviewer and interviewer names appearing in a review are never stored); NFR-P3 (dossiers of vacancies not applied to are kept 90 days); NFR-P5 (the agent sees only the company name, the vacancy's job title and the vacancy's own stated location text for its query — never profile or resume data, decision 8); NFR-P6 (no personal data in logs or traces).
- NFR-U1 (360 px) for the dossier on the vacancy page.
- Accepted ADRs: ADR-0004 point 5 (web search for the dossier uses the provider's own hosted web-search tool), [ADR-0011](../../adr/0011-browser-automation-policy.md) §2 (the `web_search(company, topic)` shape, amended by this change's query rule), [ADR-0014](../../adr/0014-run-problem-notifications.md) (a run-level problem notifies the owner; a second dossier failure in a run is a run-level problem, see Decisions below). ADR-0011's browsing sections (§3–§7, click policy, URL provenance, stop triggers) and ADR-0015 (code-driven navigation for search runs) do not apply to this change: the dossier does no browsing at all.
- Tests never touch real job boards or the real web-search provider: fakes only (NFR-M5).
- The repo is public: no personal data in fixtures, evals or docs (NFR-P7).

## Decisions (owner)

1. Dossier content follows vision §7 step 4: what the company does, rating, pros and cons from reviews, salary levels, interview difficulty and questions.
2. Re-filter: salary only, and only when the vacancy's own listing states no salary — the vacancy's own salary wins. Rating and reviews are shown in the dossier for the owner to judge; they never drop a vacancy.
3. Little or no data for a part of the dossier is not a failure: the vacancy passes with a partial dossier; a part search cannot see (e.g. much of Glassdoor) is simply missing.
4. A dossier failure (the search calls erroring, or the synthesis step itself failing — not a search that ran but found nothing) is a defect to fix. First failure in a run: keep the vacancy without a dossier, marked as such, and the run continues. A second failure in the same run stops the run and emails the owner (ADR-0014). Whether a vacancy without a dossier is retried in the next run follows #27's retry rules; the spec decides.
5. Limit: research every employer that passes the hard filters, up to **20 per run**. This needs a new ADR amending ADR-0011 §5 and NFR-B4, proposed together with the spec; until it is accepted, the limit stays 8.
6. **Dossier research is a web-search-only agent for the MVP: no A-1 browsing for the dossier.** The agent uses the LLM provider's hosted web search; it finds LinkedIn, Glassdoor, company-site and salary pages through search, and every fact keeps the URL of the result it came from. This replaces the browsing-based design (company-page navigation, new click classes, Glassdoor tab browsing, the A-1 Glassdoor validation) considered in an earlier draft of the spec.
7. Web-search budget: at most **2 searches per company**, decided by pipeline code, not the model — request 1 ("company + job title + location"); request 2, only if request 1 gave no usable salary figure ("company + location"). Each request caps itself to one hosted search with the Responses API's own `max_tool_calls=1` (a real request-level parameter, not only an instruction). The cost ledger counts the actual number of `web_search` tool calls returned in each response and charges the per-call fee for that many, so it and the budget guard stay correct even on the occasions, reported on OpenAI's own forum, where the provider exceeds `max_tool_calls`.
8. Query shape: the agent sees only the company name, the vacancy's job title and the vacancy's own stated location text, as its page states it (e.g. "Málaga (Remote)") — not a country parsed or normalised from it — never profile or resume data, so no personal data can reach a query (NFR-P5). It prefers "company + job title + location" for salaries; when that gives nothing usable, "company + location" and an approximation from the company's salary levels there. `salary_estimate` records its basis (role-specific or company-level approximation), the country it states (when the search result itself states one) and the URL it came from; the re-filter still uses the highest value, converted, and a vacancy whose own listing states a salary is never re-filtered.
9. Company identity: when a search result cannot be tied unambiguously to the vacancy's company (same name, different firm), that source is treated as missing rather than guessed.
10. Source URLs come from the search, not the model: a fact is kept only if its URL is among the URLs the triggering search actually returned (the Responses API's own `web_search_call` sources); a URL the model types but the search never returned is dropped, not trusted (NFR-S6).
11. Cost: the owner accepts **~$0.31–0.53 per run** at the 20-employer limit, the range the spec computes with the cost-guard skill. This is accepted, not merely flagged.

## Out of scope

- Tailoring, review and application packages (#29, #30).
- Deduplication against the applied registry (#30).
- Scheduled runs, full run history with cost, the kill switch (#31).
- A second vacancy source (Glassdoor as a place vacancies are found, as opposed to a dossier source, is unchanged from #27's scope).
- Reusing a dossier across runs or profiles — UC-07 step 4 has one dossier per company per run.
- A-1 browsing for the dossier (decision 6); may be revisited in #38.
- A CI gate on the eval.

## Open questions

None at the moment.
