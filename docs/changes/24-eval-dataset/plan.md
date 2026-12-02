# Plan: Eval dataset and MCP replay

| | |
|---|---|
| **Issue** | #24 |
| **Spec** | None — test infrastructure with no user-facing behaviour (owner decision). Acceptance comes from the issue's «Done when» and the checks below |
| **Status** | Approved |
| **Date** | 2026-11-30 |

## Context

- Two parts of #24 are already done outside the repo. 30 real vacancies (20 LinkedIn, 10 Glassdoor) are recorded through A-1. Each one is a JSON file holding only the MCP answer: `id`, `source_url`, `board`, `collected_at`, `collected_by` and `snapshot`. They were labelled by an LLM draft and reviewed by the owner, under labeling rules v3. Everything lives in the owner's `evals/private/`: 30 `NN-<board>-<company>-vacancy.json` files and `expected.json`.
- These files hold job-board content as recorded, so they never enter the public repo. CI therefore cannot use them. CI gets **synthetic** pages that are written by hand and safe to commit (NFR-P7, NFR-M5).
- What #24 still has to deliver:
  - **the format in the repo:** schema, rules and a loader;
  - **a fake MCP** that replays recorded or synthetic pages to the real `HttpMcpSession` and to `BrowserGateway`;
  - **synthetic stop pages:** ADR-0011 §6 says the stop patterns «are tested against recorded pages (#24)»;
  - **recorded search-result pages:** the search task starts from a list, and the dataset has none yet.
- Out of scope, moved to #25: vacancies with injected instructions (NFR-S6, ADR-0011 «#25: an eval with injected vacancy text»), the eval runner, metrics and the CI gate. Out of scope, moved to #25/#27: the owner's «would apply» verdict, which needs the profile requirements file.

## Files that change

| File | Change |
|---|---|
| `.gitignore` | **new rule `evals/private/`** — today the folder is *not* ignored on `main` (checked with `git check-ignore`) |
| `scripts/check_evals_private.py` | new: fails if `git ls-files evals/private` returns anything. Runs in `scripts/lint.sh` |
| `scripts/lint.sh` | modified: runs the check above |
| `tests/scripts/test_check_evals_private.py` | new: unit test for the check |
| `evals/README.md` | new: what the dataset is for; the private vs synthetic split; file layout; how to add a case; privacy rules; how to run the loader locally |
| `evals/labeling-rules.md` | new: labeling rules v3 (copied from the Rules sheet), the single source of truth for labels |
| `evals/schema/snapshot.schema.json` | new: JSON Schema of a recorded vacancy file |
| `evals/schema/expected.schema.json` | new: JSON Schema of `expected.json` (schema_version 1.0: `expected`, `dedup_group`, `tags`, `labeling`) |
| `evals/schema/cassette.schema.json` | new: JSON Schema of a replay cassette (below) |
| `evals/synthetic/pages/*.json` | new, committed: synthetic pages in the snapshot format — one normal LinkedIn vacancy, one normal Glassdoor vacancy, one search-results list per board, plus stop pages: LinkedIn login wall / authwall, Cloudflare «Just a moment…», Glassdoor «Verifica que eres humano», «unusual activity» restriction, blank page, page under 100 chars |
| `evals/synthetic/expected.json` | new: labels for the two normal synthetic vacancies (same schema as private) |
| `evals/synthetic/cassettes/*.json` | new: replay flows built from the synthetic pages (search → card → vacancy; each stop case) |
| `apps/jobfinder/src/jobfinder/evals/__init__.py` | new package (test infrastructure; never imported by `web` or `worker`) |
| `apps/jobfinder/src/jobfinder/evals/dataset.py` | new: Pydantic models of the three formats; `load_dataset(root)` → validated cases (snapshot + expected), checks that every `expected` id has a snapshot file and the reverse, `dedup_group` has ≥ 2 members, enums, `n/a` → `None` |
| `apps/jobfinder/src/jobfinder/evals/replay.py` | new: `ReplaySession` (implements the `McpSession` protocol) and `replay_transport()` (an `httpx.MockTransport` that speaks Streamable HTTP: `initialize`, `notifications/initialized`, `tools/call`, JSON or event-stream, `mcp-session-id`) — so `HttpMcpSession(url, …, transport=replay_transport(cassette))` runs unchanged against recorded answers |
| `apps/jobfinder/tests/unit/test_dataset.py` | new: loader on `evals/synthetic` (always) and on `evals/private` (skipped with a reason when absent) |
| `apps/jobfinder/tests/unit/test_replay.py` | new: replay semantics and the wire protocol through the real `HttpMcpSession` |
| `apps/jobfinder/tests/unit/test_stop_triggers.py` | modified: parametrised over every synthetic stop page → expected `Reason`, and every normal page → `None` |
| `apps/jobfinder/tests/unit/test_gateway.py` | modified: one end-to-end case `BrowserGateway` → `HttpMcpSession` → `replay_transport` for the search page, normal and blocked |
| `docs/architecture.md` | modified: open-items row for #24 → done; one line on the private/synthetic split |
| `docs/changes/24-eval-dataset/plan.md` | this plan |

## Formats

**Recorded page** (`*-vacancy.json`, also synthetic pages): `id`, `source_url`, `board` (`linkedin` / `glassdoor`), `collected_at` (UTC or `null`), `collected_by`, `snapshot` — the text of one `browser_snapshot` answer, unchanged except for redaction.

**Cassette** — one replayed flow:
```json
{ "id": "search-linkedin-01", "board": "linkedin",
  "steps": [
    {"tool": "browser_navigate", "match": {"url": "https://www.linkedin.com/jobs/search/?…"}, "page": "pages/search-linkedin.json"},
    {"tool": "browser_snapshot", "page": "pages/search-linkedin.json"},
    {"tool": "browser_click", "match": {"element": "Lead Software Engineer"}, "page": "pages/vacancy-linkedin.json"},
    {"tool": "browser_snapshot", "page": "pages/vacancy-linkedin.json"} ] }
```
- `ReplaySession` keeps a current page. `navigate` and `click` are matched by URL or by the element's accessible name, not by `ref`, because refs change between runs.
- `snapshot` returns the current page; the `target` argument is accepted and ignored.
- A call that matches no step returns `isError` with «no recorded answer». It never falls through to the network.
- Each call is recorded in `calls` for assertions.

## Steps

1. Branch `24-eval-dataset` from `main`. First commit: this plan as `docs/changes/24-eval-dataset/plan.md` and the `.gitignore` rule `evals/private/`.
2. `check_evals_private.py` + test + wire into `lint.sh`.
3. `evals/README.md`, `evals/labeling-rules.md`, the three JSON Schemas.
4. Synthetic pages, written by hand in the Playwright snapshot format:
   - Use the real recordings only as a guide to structure: same roles and nesting.
   - Invent all text, companies, names and URLs (`example.com` style, non-existent ids).
   - Stop pages contain the exact phrases that `stop_triggers.py` matches, in English and Spanish.
5. `jobfinder/evals/dataset.py` + `test_dataset.py`.
6. `jobfinder/evals/replay.py` + `test_replay.py`.
7. Stop-trigger and gateway tests over the synthetic pages and cassettes.
8. Recorded search pages (owner + agent, outside the repo, like the 30 vacancies):
   - Record 2 LinkedIn and 2 Glassdoor search-result pages through A-1.
   - The snapshot is targeted to the result list (ADR-0011 §2), with the owner's identifiers and session tokens redacted.
   - Save them to `evals/private/` with cassettes linking each card to its already recorded vacancy, and label the list in `expected.json` (`kind: "search"`: the job ids and titles shown).
   - The loader learns `kind: "vacancy" | "search"`.
9. `docs/architecture.md` update; `scripts/build.sh`, `lint.sh`, `test.sh` green; verifier subagent; PR with `Refs #24`.

## Risks

| Risk | Mitigation |
|---|---|
| A private recording is committed to the public repo | `.gitignore` rule in the first commit; `check_evals_private.py` in lint and CI; gitleaks; README rule; synthetic pages contain no real text |
| Synthetic pages drift from what A-1 really returns, so tests pass but production fails | Synthetic pages copy the structure of the recorded ones; `test_dataset` also runs every loader and replay check on `evals/private` when present (owner's machine); #25 runs the extraction eval on private data |
| Replay hides protocol bugs | `replay_transport` drives the real `HttpMcpSession`, including event-stream answers and the session header |
| `jobfinder.evals` leaks into production code | Not imported by `web` or `worker`; a test asserts the import graph (or a Ruff banned-import rule for those packages) |
| Labels and rules diverge over time | `evals/labeling-rules.md` is the source of truth; `schema_version` in `expected.json`; loader rejects an unknown version |
| Search-page recording needs the owner's time and an A-1 session | Step 8 is separate and last; everything before it is done with synthetic data |

## Proof

| Check | Evidence |
|---|---|
| Issue: «30–50 vacancies labeled manually» | `evals/private/expected.json`: 30 records, `labeling.method = llm_draft+human_review`, reviewer `owner`. `test_dataset` (private) passes on the owner's machine; output pasted in the PR (counts only, no content) |
| Issue: «Recorded MCP responses collected» | 30 vacancy snapshots + 4 search pages in `evals/private`; loader report in the PR |
| Issue: «Fake MCP server replays recorded responses» | `test_replay.py`: a cassette replays through `HttpMcpSession` + `replay_transport`; unknown call → error, no network (`block_outside_network` fixture stays on) |
| ADR-0011 §6: stop patterns tested against recorded pages | `test_stop_triggers.py` parametrised over all synthetic stop pages and normal pages |
| Nothing private in the repo | `scripts/lint.sh` → «evals/private not tracked: ok»; gitleaks ok; `git ls-files evals` shows only README, rules, schema, synthetic |
| Build, lint, tests | `scripts/build.sh`, `scripts/lint.sh`, `scripts/test.sh` output in the PR |

## Security and privacy

- Security: no new exposure. No secrets; no new runtime code paths; `ReplaySession` and `replay_transport` cannot reach the network; tests keep `block_outside_network` (NFR-M5, NFR-S2).
- Privacy: real recordings stay only in the owner's gitignored `evals/private/` (NFR-P7). Recruiters' names and contacts are already redacted there, and session tokens (`mt`, `referenceId`, `urlhash`) are removed. Committed pages are synthetic. Nothing is sent to an LLM in #24 (NFR-P5).
- Flagged: `evals/private/` is not in `.gitignore` on `main` today. Until step 1 is merged, `git add -A` in the owner's clone would stage the private files.

## Divergence log

- **Step 7 done with the rest.** The task scope listed steps 2–6 and 9; step 7 (stop-trigger and gateway tests over the synthetic pages) is needed for the Proof rows and is small, so it was done.
- **Stop-page naming.** Stop pages are `stop-<reason>-<slug>.json`; `<reason>` is the expected `Reason`. Blank and short pages expect `empty_snapshot` (the gateway's size check), and `evaluate` returns `None` for them.
- **Synthetic search pages, their labels and cassettes** exist already (`kind: "search"` in the loader); only the recordings in `evals/private` remain in step 8.
- **`jsonschema` dev dependency** validates the synthetic files against `evals/schema`.
- **`evals/labeling-rules.md`** first landed as a skeleton (the implementer could not read the owner's «Rules» sheet); the text of rules v3 was added from the sheet afterwards.
- **`seniority: manager` and `channel: email`** added to the loader and `expected.schema.json`, to match rules 11 and 14.
- **One layout for both datasets.** Pages live only in `<root>/pages/` (the private vacancies moved from the root, with `snapshot_file` updated in the owner's `expected.json`); a JSON file at the root other than `expected.json` is an error. README explains why the content of the two datasets differs.
- **Step 8 done** (2026-12-02): 2 LinkedIn and 2 Glassdoor search pages recorded through A-1 into `evals/private/pages/` (result list only; Glassdoor tracking parameters such as `uido` removed), 4 cassettes linking a card to an already recorded vacancy, and 4 `kind: "search"` records reviewed by the owner. A search item now holds `company` and `location`, and `job_id` may be `null`: LinkedIn cards carry no job link (ADR-0011), only the selected card's `currentJobId` is in the page URL.
