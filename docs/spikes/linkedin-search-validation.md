# Spike: LinkedIn search validation for #27

| | |
|---|---|
| **Issue** | #27 |
| **Status** | Done, with one re-check open (see "Open") |
| **Date** | 2026-12-04 |
| **How to run** | [spikes/browser-flows/prompts/06-validate-27.md](../../spikes/browser-flows/prompts/06-validate-27.md) |

## Goal

Check, on the real LinkedIn account of A-1 and with read-only steps, what the search run of #27 relies on: the search URL, paging, the card click, and what `browser_snapshot` can return. Numbers and yes/no only; no names, job ids or URLs with ids.

## Findings

| Question | Result |
|---|---|
| Which arguments does `browser_snapshot` take? | `target` (a ref or a unique selector), `depth`, `boxes`, `filename` |
| Does a targeted snapshot work? | Yes. `target` `main` with `depth` 6 returns the results list and the details pane, without the header and the filters |
| Are refs stable? | No: refs go stale after a re-render. A selector keeps working |
| Snapshot size | Full search page about 45,000 characters; after a card click 77,700 |
| What does `browser_navigate` return? | A snapshot file path, not the page. A separate `browser_snapshot` is needed to read the page |
| Does `/jobs/search/` stay? | No. LinkedIn redirects it to `/jobs/search-results/` (an AI search page) |
| Is `location=` honoured? | No. It is dropped and the account's default location is used |
| How are keywords read? | They go into a natural-language box. `(A) OR (B)` works, but matching is loose: 7 exact cards, then a line saying more results "may not be exact matches", then 18 loose ones |
| Does paging work? | Yes. `start=25` loads the second page (2 pages in total) |
| Do cards have links? | No. Cards are buttons |
| Is a card selected on arrival? | Yes. Page 1 opens with the first card selected and its job id (`currentJobId`) in the URL |
| Does a click change the id? | Yes. A click changes `currentJobId` |
| Does the URL carry more? | Yes. The URL gains tracking parameters, so only the id is ever stored, never the URL |

## Consequences for #27

- The gateway asks for `main` and falls back to the full snapshot (and its own crop) if the tool rejects `target`.
- The stop triggers run on the snapshot, not on the navigate result.
- The place is also written into the keywords (`... in <first location>`) and `location=` is kept in case LinkedIn honours it again. Matching after the 7 exact cards is loose; the filters of #27 (stack, location, seniority) are what keep it useful.
- `/jobs/search-results/` is under the `/jobs/` path that ADR-0011 §3 allows; no ADR change.
- Cards that open with a selected first card mean a click on it does not change the URL; the id is read from the URL as it stands.

## Owner re-check (A-1, Playwright MCP 1.66 alpha)

Numbers and yes/no only.

| Question | Answer |
|---|---|
| `browser_click` parameters | `target` (string, required: a ref from the snapshot or a unique selector), `element` (optional), `button`, `doubleClick`, `modifiers`. There is no `ref` parameter; unknown parameters are rejected |
| `browser_snapshot` parameters | `target`, `depth`, `boxes`, `filename`, all optional |
| ` in <city>` in the keywords, city is not the account's default (Madrid) | Yes: LinkedIn sets "Location Madrid (40 km)"; 9 of the first 10 cards in or near Madrid |
| The first check (Málaga) | Proved nothing: Málaga is the account's default |
| Page URL line in the targeted snapshot (`target` "main") and in the click result | Yes; `currentJobId` changes on a click |
| A ref from a snapshot taken 5 s earlier | Failed with "Ref <id> not found in the current page snapshot. Try capturing new snapshot." Refs go stale within seconds of a page load |

What the code does with it:

- The gateway clicks with `{"target": <ref>, "element": "job card"}`; the test fake follows this schema (target required, unknown parameters rejected).
- A click error that says the ref was not found: one fresh snapshot, the card is resolved again, one more click. A second failure leaves the vacancy *found* with reason `stale_card` (taken again next run, not "seen"). Transport errors stay `a1_unreachable`; any other tool error is `browser_tool_error` (#121).

## Open

Nothing for #27. The first real run confirms the Firestore indexes.
