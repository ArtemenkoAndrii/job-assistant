# ADR-0016: Employer research limit, and the dossier's web-search shape

| | |
|---|---|
| **Status** | Accepted |
| **Date** | 2026-12-05 |
| **Issue** | #28 |
| **Deciders** | ArtemenkoAndrii (owner); drafted with Claude |
| **Supersedes** | ADR-0011, in part only: §5 (Limits and pace), the "employers researched per run" row; §2, the `web_search(company, topic)` row (query shape). [NFR-B4](../requirements/nfr.md) |

## Context

[ADR-0011](0011-browser-automation-policy.md) §5 caps "employers researched per run" at **8**; [NFR-B4](../requirements/nfr.md) states the same number. Both were set before #27 shipped a working search run and before any real run showed how many vacancies pass the hard filters. Writing the spec of #28 (employer dossier and re-filter), the owner decided every vacancy that passes the hard filters should get a dossier, up to **20** per run, not 8 (intent #28, decision 5).

Separately, and decided later in the same review: **dossier research does no A-1 browsing at all for the MVP** (intent #28, decision 6). An earlier draft of #28's spec had the dossier browse LinkedIn, Glassdoor and a company's own website through `BrowserGateway`, which would have needed new ADR-0011 §4 click-allowlist entries and relied on the still-unverified Glassdoor validation of ADR-0011 §10 item 3. The owner chose instead a **web-search-only** agent: it uses the LLM provider's own hosted web search (ADR-0004 point 5) to find LinkedIn, Glassdoor, company-site and salary pages, with every fact keeping the URL of the result it came from. This removes the need for any click-policy change or A-1 validation; ADR-0011's browsing sections (§3–§7) are untouched by #28.

ADR-0011 §2 already named a `web_search(company, topic)` tool with "a fixed topic (reviews, salaries, news)", built for a design where web search only supplemented A-1 browsing. Now that web search is the *only* dossier mechanism, its query needs to carry more of the work and more care about personal data and company identity (intent #28, decisions 8–9):

- the query is built only from the company name, the vacancy's job title and the vacancy's own location text, exactly as its page states it (e.g. "Málaga (Remote)") — never profile or resume data (NFR-P5);
- request 1 searches the employer itself ("company + location"), not the job posting, with the job title only focusing pay figures on that role; when that gives no usable salary, request 2 searches "company + location" with no title for a company-level approximation;
- a result that cannot be tied unambiguously to the vacancy's company is treated as missing, not guessed;
- a fact is kept only if its URL is one the search itself actually returned, not merely one the model typed out (intent #28, decision on source provenance).

This has no fixed "topic" any more: one search's results are read for whatever they contain (business, rating, reviews, salary, interview), and a second, salary-focused fallback search runs only when the first gave no usable salary figure.

**Verifying a provider-side cap (revised after a closer reading of the Responses API, below).** Pydantic AI's `WebSearchTool.max_uses` ("maximum number of web searches per run") is documented as supported only by Anthropic and OpenRouter; its own code marks it as a restricting setting the OpenAI Responses adapter does not take (`unsupported_native_tool_settings`), so it is ignored, not enforced, on Job Finder's provider. That is a dead end, but it is not the only lever: OpenAI's Responses API has its own, separate, request-wide parameter, **`max_tool_calls`** ("the maximum number of total calls to built-in tools that can be processed in a response... any further attempts to call a tool by the model will be ignored"), confirmed present in the installed `openai` SDK's `responses.create()` signature. Pydantic AI does not expose it as a named setting (it is not one of `OpenAIResponsesModelSettings`'s typed fields, confirmed by reading `_settings.py` and the `_ResponsesCreateParams` the adapter builds), but it reaches the real request through the **generic `extra_body` model setting**, which every call already merges into the body sent to `responses.create()` (confirmed in `_responses_model.py`: `extra_body=model_settings.get('extra_body')`). So `ModelSettings(extra_body={"max_tool_calls": 1})` on a step that offers only the `WebSearch` tool genuinely caps that one request to at most one hosted search, enforced by OpenAI, not by an instruction.

This is close to, but short of, a hard guarantee: the owner's own review of OpenAI's community forum found reports of `max_tool_calls` being exceeded in practice. **Pydantic AI can still verify what actually happened**, independent of whether the provider honoured the cap: setting the model setting **`openai_include_web_search_sources=True`** makes the Responses API return each search's actual source list (`web_search_call.action.sources`); pydantic-ai surfaces it as a `NativeToolReturnPart` with `tool_name="web_search"` and `content["sources"]` holding the real URLs that search returned (confirmed in `models/openai/_native_tools.py::map_web_search_tool_call`). Counting `NativeToolCallPart`/`NativeToolReturnPart` entries with `tool_name="web_search"` in a response's parts gives the **actual** number of hosted searches made in that request, whatever `max_tool_calls` asked for; and the same `sources` lists give the actual URLs returned, for checking a cited fact against (decision below).

## Decision drivers

- UC-07 step 4: the dossier should cover every vacancy that reaches it, not an arbitrary subset.
- NFR-C2, C4, C5: the monthly cap and the per-run cost estimate must still hold.
- NFR-P5: no personal data in a web-search query.
- NFR-S6: a fact's provenance must be real, not merely claimed by the model (prompt-injection and hallucination defence).
- Owner's decisions (#28 intent): 20 per run; web search only; ≤ 2 searches per company, enforced by the provider and verified in code; the query shape above; source URLs verified against what the search actually returned; cost accepted at the computed range.

## Options considered

### Option 1: keep the limit at 8

- Good: no change, smallest cost.
- Bad: on a week with more than 8 matches, most matched vacancies reach the user with no dossier, which defeats UC-07 step 4; the owner explicitly asked for every match to be researched, up to 20.

### Option 2: raise the limit to 20

- Good: matches the owner's ask directly; every matched vacancy gets a dossier attempt.
- Bad: at up to 2 searches × 20 employers, the dossier's web-search cost alone pushes the run above the $0.25/run figure the owner first named. The owner reviewed the computed range (#28's spec, Security, privacy and cost) and accepted it (intent #28, decision 11).

## Decision

**Option 2.** The employer limit (ADR-0011 §5, NFR-B4) becomes **20**.

1. `web_search(company, topic)` (ADR-0011 §2) is replaced for the dossier by a query built only from the company name, the vacancy's job title and the vacancy's own location text (never profile or resume data, NFR-P5): first the employer ("company + location"; the job title only focuses pay on that role, role-specific salary and whatever else surfaces); if that gives no usable salary, a second "company + location" search with no title for a company-level approximation. There is no `topic` parameter any more.
2. At most **2 web searches per company, in code and in the provider's own request**: two separate `employer-search` calls at most (the second only if the first gave no usable salary), each with `ModelSettings(extra_body={"max_tool_calls": 1})` — a real Responses API cap on that one request, not an instruction. `openai_include_web_search_sources=True` is set on both, so the pipeline can read back the actual search count and the actual returned URLs regardless of whether the provider honoured the cap (Context, above).
3. The cost ledger charges `employer-search`'s hosted-tool fee **per actual `web_search` tool-call part found in the response**, counted in code, not assumed to be 1 or 2: this keeps the ledger and the budget guard (NFR-C4) correct even on the known occasions the provider exceeds `max_tool_calls`.
4. A fact is kept only if its `url` is one of the URLs the triggering search actually returned (`web_search_call.action.sources`, read via `openai_include_web_search_sources`); a URL the model wrote itself but the search never returned is dropped, not trusted.
5. A search result not clearly about the vacancy's own company (a same-named but different firm) is treated as missing, not used (intent #28, decision 9) — a first, coarse filter in code (the normalised company key — `company_key`, legal suffixes stripped — must appear in the result's title or snippet, not the raw company name), backed by `dossier-synthesis`'s own instruction as the main defence.
6. Nothing in ADR-0011 §3–§7 (URL provenance for browsing, click policy, stop triggers, reader/writer separation) applies to the dossier: it does no browsing. ADR-0011 §10's Glassdoor validation item is not a precondition of #28.
7. #28's spec computes the resulting cost, worst case and typical case; the owner reviewed and accepted the range (intent #28, decision 11). NFR-C5 is updated to it.

## Consequences

- Positive: every vacancy that passes the hard filters gets a dossier attempt, which is what UC-07 step 4 requires.
- Positive: no new click-policy surface, no A-1 validation dependency, no browsing-side prompt-injection exposure for the dossier (ADR-0011's defences already cover #27; #28 adds none of its own browsing risk).
- Positive: the search-count cap is now a real provider-enforced limit per request (`max_tool_calls`), not only an instruction; and the ledger counts the actual number of searches made, so cost stays correct even when the provider's cap is reported to slip.
- Negative: `max_tool_calls` is not a named pydantic-ai setting, so it is carried through `extra_body`, a generic escape hatch; if a future pydantic-ai version adds first-class support, the plan should move to it rather than leave `extra_body` as the only way this is expressed.
- Negative: cost at 20 employers (~$0.31–0.53/run, #28's spec) is above the owner's original $0.25/run figure; accepted explicitly by the owner (intent #28, decision 11) rather than re-shaped to fit.
- Follow-ups: #28 implements the limit, the query rule, the two-request search cap, the actual-count ledger fee, and the source-URL verification. A-1 browsing for the dossier (the earlier draft's design) is not pursued now; #38 can revisit it if web search proves insufficient.

Correction (#111): the query uses the vacancy's location text, not a separate country field.

Correction (#111): request 1 searches the employer, not the job posting; the job title only focuses pay.

Correction (#111): at most one search per provider request (`employer-search` has `request_limit` 1, since `max_tool_calls` is per request), and at most 3 per company: request 1, one retry of it (after an error or a run with no search), and request 2.
