# ADR-0015: Code-driven navigation in search runs

| | |
|---|---|
| **Status** | Proposed |
| **Date** | 2026-12-03 |
| **Issue** | #27 |
| **Deciders** | ArtemenkoAndrii (owner); drafted with Claude |
| **Supersedes** | ADR-0004, Option C of the browsing decision and decision point 2 ("Browsing agents get gateway tools, not MCP tools"), for search runs only |

## Context

[ADR-0004](0004-agent-runtime.md) decided that browsing tasks are LLM agents with a few gateway tools (`navigate`, `snapshot`, `find`, `click`, `back`, `tabs`) and a fresh context per task, run in the worker over `BrowserGateway` (option L2 + H2). It noted that search never succeeded in spike #3 (blank pages), so its ceiling was "the least certain".

The search run of #27 is a fixed sequence: build the search URL, read result pages, drop what was seen, open each remaining card, read it, filter. Every step is known in advance; only reading the page text needs a model. Spike #2 also found that LinkedIn cards have no link, that refs go stale after each click and that filters by click are unreliable, so the sequence is mostly mechanical work the gateway can do itself.

## Decision drivers

- NFR-B1, NFR-S6: a page must not be able to steer the browser; fewer decisions left to a model means fewer ways to be steered.
- NFR-C2, NFR-C5: cost per run; every agent turn re-reads a large snapshot (spike #2).
- NFR-M5: tests run on recorded pages and a fake MCP; fixed code is simple to test, a loop of model decisions needs recorded model turns.
- ADR-0011 stays whole: tool allowlist, URL provenance, click policy, limits, pace, stop triggers.

## Options considered

### Option 1: browsing agents with gateway tools (ADR-0004 as written)

- Good: flexible when pages change layout.
- Bad: up to 40 tool calls and 400k tokens of ceiling per search task; each turn re-reads snapshots; a page can try to steer the agent; the loop is the least tested part.

### Option 2: navigation in code, the model only reads page text

The pipeline calls the gateway directly (open URL, snapshot, click a card found in a fresh snapshot). A single-call model step turns a snapshot into typed data. The model gets no tools and decides nothing about navigation.

- Good: one snapshot per model call, bounded cost (about $0.05 per run); a page can change only typed fields; fully testable on recordings; same gateway checks apply to every call.
- Bad: a layout change breaks the code that finds a card, instead of an agent adapting; this is caught by tests on recordings and by the `card_not_found` failure.

## Decision

Option 2, for **search runs** (UC-07 step 1 and the opening of a result card in step 1–3), as designed in the spec of #27.

1. In a search run, navigation is driven by code through `BrowserGateway`. Every call still passes the gateway: allowlist, URL and click policy, pace, counters, stop triggers (ADR-0011 §2–§6).
2. Models read text only: single-call steps with typed output, no tools. They never see the resume (ADR-0011 §7).
3. Browsing by an agent with gateway tools (ADR-0004 Option C) is **not** removed from the platform; it is not used for search runs. Whether other tasks (employer research, #28) use it is decided in their specs, and the whole approach is reviewed in #38, as ADR-0004 already says.
4. Everything else in ADR-0004 stands: the pipeline in plain Python, the LLM gateway, registry, ledger, budget guard, `UsageLimits`, `store=false`.

## Consequences

- Positive: lower and predictable cost; a smaller attack surface for page-borne instructions; simpler tests.
- Negative: the card-finding code depends on the page's accessibility structure and needs upkeep when LinkedIn changes it; the first line of defence is a recorded page per layout and the eval of #27.
- Follow-ups: #27 implements it (spec Design, PR3a). #28 decides the same question for employer research. #38 reviews agent browsing. ADR-0004 is not edited; this ADR's Supersedes row, the ADR index and `CLAUDE.md` carry the link.
