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

## Open

- A short A-1 re-check, before the first real run: with ` in <city>` in the keywords, are the results in that city?
- Whether the targeted snapshot and the click result still carry the page URL line (the job id is read from it).
