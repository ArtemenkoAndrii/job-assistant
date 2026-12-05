# ADR-0016: Employer research limit raised to 20 per run, interview tab added

| | |
|---|---|
| **Status** | Proposed |
| **Date** | 2026-12-05 |
| **Issue** | #28 |
| **Deciders** | ArtemenkoAndrii (owner); drafted with Claude |
| **Supersedes** | ADR-0011, in part only: §5 (Limits and pace), the "employers researched per run" row; §4 (Click policy), two bullets added (company-page tabs gain Interviews; a company's own result in a LinkedIn or Glassdoor company-name search becomes clickable). [NFR-B4](../requirements/nfr.md) |

## Context

[ADR-0011](0011-browser-automation-policy.md) §5 caps "employers researched per run" at **8**, each at most 3 pages on job boards and 3 on the company site; [NFR-B4](../requirements/nfr.md) states the same number. Both were set before #27 shipped a working search run and before any real run showed how many vacancies pass the hard filters.

Writing the spec of #28 (employer dossier and re-filter), the owner decided every vacancy that passes the hard filters should get a dossier, up to **20** per run, not 8 (intent #28, decision 5). A run's matched vacancies are expected to be well under the current 25-vacancy-per-run ceiling (NFR-B3) most weeks, but a strong week could pass more than 8 companies' worth of hard filters, and a dossier the owner never sees defeats the point of UC-07 step 4.

Separately, the dossier wants "interview difficulty and questions" (vision §7 step 4), which on Glassdoor lives on a company page tab the spike never checked (intent #28 constraints: "interview questions were not checked"). ADR-0011 §4's company-page tab allowlist does not include it (About, Jobs, Reviews, Salaries only), so #28's spec needs it added. §4 also has no allowed click to get **onto** a company page in the first place: #28's spec reaches one by having the gateway build a LinkedIn or Glassdoor company-name search URL (already allowed by §3's "company paths" bullet) and clicking the matching result, which needs its own allowed click class.

Raising the limit also raises cost: the dossier's web search (ADR-0004 point 5, ADR-0011 §2) is the most expensive part per employer. #28's spec recalculates the expected cost under this new limit (cost-guard skill) and caps web search at one call per employer, used only when needed for the re-filter, to keep the total near the owner's $0.25-per-run target (intent #28, decision 6).

## Decision drivers

- UC-07 step 4: the dossier should cover every vacancy that reaches it, not an arbitrary subset.
- NFR-B4, NFR-B5: still a polite guest — more employers means more page loads, within the daily 150/board limit.
- NFR-C2, C4, C5: the monthly cap and the per-run cost estimate must still hold.
- Owner's decision (#28 intent): 20 per run; cost fitted to ~$0.25/run or flagged if it cannot be.

## Options considered

### Option 1: keep the limit at 8

- Good: no change, smallest cost.
- Bad: on a week with more than 8 matches, most matched vacancies reach the user with no dossier, which defeats UC-07 step 4; the owner explicitly asked for every match to be researched, up to 20.

### Option 2: raise the limit to 20, uncapped web search per employer

- Good: matches the owner's ask directly.
- Bad: worst case 20 × 3 web-search topics × ~$0.01 ≈ $0.60/run just for web search (intent #28, decision 6) — more than double the $0.25/run target, and more than half the $10/month LLM cap on a few runs.

### Option 3: raise the limit to 20, web search capped at one call per employer, used only when needed

As Option 2, but `web_search` (ADR-0011 §2) is called **at most once per employer**, for the `salaries` topic only, and only when every one of that company's matched vacancies in the run states no salary of its own (the vacancy's own salary always wins over the dossier's, #28 spec decision). The `reviews` and `news` topics stay available on the tool but are not used by #28; `reviews`/`news` content comes from LinkedIn, Glassdoor and the company website only.

- Good: fits the cost target in the common case (most vacancies state a salary); the worst case (every one of 20 employers needs it) is $0.20 for web search, ~$0.05 for the LLM calls, ~$0.30/run total including #27's ~$0.05/run — over the $0.25 target by $0.05, but a small fraction of the $10/month cap and the budget guard still refuses any call that would pass it.
- Bad: a dossier's reviews and salary signal that would have come from web search for employers whose salary is already known is not gathered this way; #28's spec flags this narrowing of vision §7 step 4 for the owner.

## Decision

**Option 3.** Employer research is not capped by this ADR at a fixed worst-case budget below $0.25/run; it is capped by call count (one `web_search` per employer, used only when needed) and by the existing monthly budget guard (NFR-C4), which refuses any call that would pass the $10 cap regardless of this limit.

1. "Employers researched per run" (ADR-0011 §5, NFR-B4) becomes **20**, each still at most 3 pages on job boards and 3 on the company site.
2. `web_search` (ADR-0011 §2) is used at most once per employer, topic `salaries`, only when no matched vacancy of that company states its own salary (#28 spec).
3. ADR-0011 §4's click allowlist gains two entries: **company-page tabs now include Interviews**, alongside About, Jobs, Reviews and Salaries; and **a company's own result in a LinkedIn or Glassdoor company-name search** becomes a clickable target (the same kind of check as a job card: the ref must be in the latest snapshot, and the denied-words check still applies). If a company's Glassdoor page has no Interviews tab, or it is walled, the dossier's interview content for that company is missing (intent #28, decision 3), not an error; if no company-search result matches the name closely enough, that source is missing too.
4. Everything else in ADR-0011 §4, §5 and NFR-B4 stands: the other tabs, the page-load sub-limits, the daily 150/board limit, pace, and the rest of ADR-0011.
5. #28's spec recalculates NFR-C5 under this limit and records the figures; a run whose actual cost departs from the estimate by more than 2× is investigated, as NFR-C5 already says.

## Consequences

- Positive: every vacancy that passes the hard filters gets a dossier attempt, which is what UC-07 step 4 and the dossier's purpose require.
- Positive: the one-call, salary-only use of `web_search` keeps the common-case cost close to the owner's $0.25/run target without a second LLM call per employer.
- Negative: the worst case (~$0.30/run) is above the $0.25/run target by $0.05; accepted, since it is still a small fraction of the $10/month cap and the budget guard is the hard backstop.
- Negative: reviews and news from web search are not used for employers whose salary is already known from the vacancy itself, which is narrower than vision §7 step 4's "web search (news, salary and review sites)" for every employer; a follow-up can widen this once real-run costs are known (#38 territory).
- Follow-ups: #28 implements the limit, the `web_search` rule and the updated NFR-C5 estimate.
