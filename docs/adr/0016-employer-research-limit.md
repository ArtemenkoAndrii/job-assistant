# ADR-0016: Employer research limit, and the dossier's web-search shape

| | |
|---|---|
| **Status** | Proposed |
| **Date** | 2026-12-05 |
| **Issue** | #28 |
| **Deciders** | ArtemenkoAndrii (owner); drafted with Claude |
| **Supersedes** | ADR-0011, in part only: §5 (Limits and pace), the "employers researched per run" row; §2, the `web_search(company, topic)` row (query shape). [NFR-B4](../requirements/nfr.md) |

## Context

[ADR-0011](0011-browser-automation-policy.md) §5 caps "employers researched per run" at **8**; [NFR-B4](../requirements/nfr.md) states the same number. Both were set before #27 shipped a working search run and before any real run showed how many vacancies pass the hard filters. Writing the spec of #28 (employer dossier and re-filter), the owner decided every vacancy that passes the hard filters should get a dossier, up to **20** per run, not 8 (intent #28, decision 5).

Separately, and decided later in the same review: **dossier research does no A-1 browsing at all for the MVP** (intent #28, decision 6). An earlier draft of #28's spec had the dossier browse LinkedIn, Glassdoor and a company's own website through `BrowserGateway`, which would have needed new ADR-0011 §4 click-allowlist entries (a company-page search result, the Glassdoor Interviews tab) and relied on the still-unverified Glassdoor validation of ADR-0011 §10 item 3. The owner chose instead a **web-search-only** agent: it uses the LLM provider's own hosted web search (ADR-0004 point 5) to find LinkedIn, Glassdoor, company-site and salary pages, with every fact keeping the URL of the result it came from. This removes the need for any click-policy change or A-1 validation; ADR-0011's browsing sections (§3–§7) are untouched by #28.

ADR-0011 §2 already named a `web_search(company, topic)` tool with "a fixed topic (reviews, salaries, news)", built for a design where web search only supplemented A-1 browsing. Now that web search is the *only* dossier mechanism, its query needs to carry more of the work and more care about personal data and company identity (intent #28, decisions 8–9):

- the query is built only from the company name, the vacancy's job title and the vacancy's country — never profile or resume data (NFR-P5);
- it prefers "company + job title + country" for a role-specific salary; when that gives nothing usable, "company + country" for a company-level approximation;
- a result that cannot be tied unambiguously to the vacancy's company is treated as missing, not guessed.

This has no fixed "topic" any more: one search's results are read for whatever they contain (business, rating, reviews, salary, interview), and a second, salary-focused fallback search runs only when the first gave no usable salary figure.

**Verifying a provider-side cap.** Pydantic AI's `WebSearchTool.max_uses` ("maximum number of web searches per run") is documented as supported only by Anthropic and OpenRouter; its own code marks it as a restricting setting the OpenAI Responses adapter does not take (`unsupported_native_tool_settings`), so on Job Finder's provider it is ignored, not enforced. Pydantic AI's own `UsageLimits.tool_calls_limit` counts only tool calls pydantic-ai itself dispatches (`function_indices`, i.e. our own gateway-style function tools); a hosted web-search call is executed by the provider inside one model turn and is not counted there either. **There is no provider-side or framework-side way to cap how many times one call can search.**

#28's spec therefore makes exactly **one** `employer-search` call per company through the existing `LlmGateway` (so the pipeline's own call count is simply "one per company", easy to test), and puts the "at most 2 searches" cap into that call's own instructions — try the role-specific query first, and only fall back to the company-level one if the first gave no usable salary — backed by a generous but finite `request_limit`/token ceiling as a backstop. This is a code-level discipline, not a guarantee: nothing stops a single call from having the model invoke the hosted tool more than twice if it chooses to ignore the instruction. The monthly budget guard (NFR-C4) is the actual hard backstop regardless of how many searches one call makes, and the step's worst-case bound (used by that guard) is set generously to account for it (#28's spec, Design).

## Decision drivers

- UC-07 step 4: the dossier should cover every vacancy that reaches it, not an arbitrary subset.
- NFR-C2, C4, C5: the monthly cap and the per-run cost estimate must still hold, or the gap is at least visible.
- NFR-P5: no personal data in a web-search query.
- Owner's decisions (#28 intent): 20 per run; web search only; ≤ 2 searches per company; the query shape above; cost shown and flagged, not necessarily fitted.

## Options considered

### Option 1: keep the limit at 8

- Good: no change, smallest cost.
- Bad: on a week with more than 8 matches, most matched vacancies reach the user with no dossier, which defeats UC-07 step 4; the owner explicitly asked for every match to be researched, up to 20.

### Option 2: raise the limit to 20

- Good: matches the owner's ask directly; every matched vacancy gets a dossier attempt.
- Bad: at up to 2 searches × 20 employers, the dossier's web-search cost alone can reach several times the owner's own $0.25/run target (#28's spec, Security, privacy and cost). The owner chose to see this number and decide later rather than have the limit shaped by cost (intent #28, decision 10).

## Decision

**Option 2.** The employer limit (ADR-0011 §5, NFR-B4) becomes **20**, pending acceptance of this ADR; **8** stays in force until then.

1. `web_search(company, topic)` (ADR-0011 §2) is replaced for the dossier by a query built only from the company name, the vacancy's job title and the vacancy's country (never profile or resume data, NFR-P5): first "company + job title + country" (role-specific salary and whatever else surfaces); if that gives no usable salary, a second "company + country" search for a company-level approximation. There is no `topic` parameter any more.
2. At most **2 searches per company**, a constant in code, inside **one** `employer-search` call per company (not two separate calls): the instructions state the two-tier order and tell the model to search at most twice; `request_limit` and the token ceiling are set generously as a backstop. The provider gives no way to enforce the count server-side (Context, above).
3. A search result not clearly about the vacancy's own company (a same-named but different firm) is treated as missing, not used (intent #28, decision 9).
4. Nothing in ADR-0011 §3–§7 (URL provenance, click policy, stop triggers, reader/writer separation) applies to the dossier: it does no browsing. ADR-0011 §10's Glassdoor validation item is not a precondition of #28.
5. #28's spec shows the resulting cost, worst case and typical case, against the owner's $0.25/run figure, and flags the difference rather than resolving it (intent #28, decision 10); NFR-C5 is updated to the new range.

## Consequences

- Positive: every vacancy that passes the hard filters gets a dossier attempt, which is what UC-07 step 4 requires.
- Positive: no new click-policy surface, no A-1 validation dependency, no browsing-side prompt-injection exposure for the dossier (ADR-0011's defences already cover #27; #28 adds none of its own browsing risk).
- Negative: the search-count cap (at most 2, inside one call) is a code-level instruction, not a guarantee the provider enforces; the budget guard's per-step worst case is set generously to compensate (NFR-C4 remains the hard backstop regardless).
- Negative: cost at 20 employers is expected to be well above the owner's $0.25/run target (#28's spec shows the figures); accepted for now as a flagged, not a resolved, concern.
- Follow-ups: #28 implements the limit, the query rule, the search-count cap and the updated NFR-C5 estimate. A-1 browsing for the dossier (the earlier draft's design) is not pursued now; #38 can revisit it if web search proves insufficient.
