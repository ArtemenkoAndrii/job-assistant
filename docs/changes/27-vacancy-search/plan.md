# Plan: Vacancy search and filtering

| | |
|---|---|
| **Issue** | #27 |
| **Spec** | [spec.md](spec.md) (Accepted) |
| **Status** | Approved |
| **Date** | 2026-12-03 |

## Context

Five PRs, in this order: **PR1** documents and prerequisites, **PR2** models, LLM steps, filters and eval, **PR3a** search, open and store, **PR3b** blocks, resume, emails, deletion, **PR4** pages. Each PR branches from the latest `main` after the previous one is merged (ADR-0003), is named `27-<slug>`, and carries its part of this plan; only PR4 says `Closes #27`. The first commit of each PR updates the status lines of this file (Divergence log, Proof). If a PR diverges from the plan, this file is changed in the same commit.

Reused as is: the `BrowserGateway` skeleton (`check_search_page`, `_call`, `_inspect`, stop triggers, page-load counter, pace), `McpSession` and `ReplaySession`/`replay_transport` (`evals/replay.py`), `load_dataset()`, `LlmGateway` and its registry, `FirestoreCostLedger`, the run lease and `run_once`, `Notifier` and `EmailChannel`, `JobStarter`, the protected router, `NAV`, `base.html`, `app.css`, the htmx fragment pattern of `web/checks.py`, and the repository pattern (protocol, `InMemory*` with a lock, `Firestore*` with a lazy client).

## Findings that shape the plan

- **The run model of #71 is a validation run**: `RunKind` has `a1_check` and `email_test`, `RunRepository.create_if_none_active(kind, now)` is per kind, `RunStatus` has no `blocked`, `RETENTION` is 30 days. A `search` run needs `profile_id`, counters, cost, delivery, 12-month `expire_at`, and one active run per profile. The existing methods stay for the checks.
- **LinkedIn cards carry no link** (labelling rule 21, spike #2), so the job id comes from the page URL after the click, and a ref is stale after every click. The click is therefore always preceded by a fresh snapshot, from which a pure function finds the card's ref by title and company.
- **The worker is synchronous, `LlmGateway.run` is async.** The pipeline owns one `asyncio.Runner` per run and calls the gateway through it; the lease renewer thread is unaffected.
- **`snapshot` has no `target` use yet** in the skeleton. ADR-0011 §2 requires targeted snapshots; whether the A-1 Playwright MCP version supports it is item 2 of the ADR's validation list (§10). The plan builds the targeting behind one gateway method with a fallback: full snapshot, size cap, redaction (risk R2 below).
- **`evals/` is test infrastructure**: `web` and `worker` must not import it (`test_evals_isolation.py`). The eval module lives in `jobfinder.evals`; pure rules it needs for comparing stack and salary live in `domain`.
- Firestore: the active-run lookup (`profile_id` equality with `status in [queued, running]`) and delete-by-profile use equality filters only, which Firestore serves by merging single-field indexes; the run list needs only `created_at` descending. No new composite index is expected; if the emulator-free review of `infra/platform` shows one is needed, it is an owner apply and is called out in PR3a.
- No new Python dependency is expected.

## Fixed by this plan (values the spec left open)

| Item | Value |
|---|---|
| Registry, `extract-search` | gpt-6-luna, effort low, 3 requests, 60,000 tokens, 25 s |
| Registry, `extract-vacancy` | gpt-6-luna, effort low, 3 requests, 40,000 tokens, 25 s |
| Registry, `judge-fit` | gpt-6-luna, effort low, 3 requests, 15,000 tokens, 25 s |
| Search URL | `https://www.linkedin.com/jobs/search/?keywords=<kw>[ in <loc>]&location=<loc>&f_TPR=r604800&start=<0 or 25>` (LinkedIn redirects to `/jobs/search-results/` and drops `location=`, so the first location is also written into the keywords; A-1 check, `docs/spikes/linkedin-search-validation.md`); `<kw>` is the first 5 positions, each cut to 80 characters, each in parentheses and no quotes, joined with ` OR `, then URL-encoded: `(Lead Backend) OR (Solution Architect)` becomes `%28Lead%20Backend%29%20OR%20%28Solution%20Architect%29`; a position containing `(` or `)` has them removed first; `location` is omitted when the profile has none |
| Company key | NFKD, strip accents, casefold, remove punctuation, drop trailing legal-form words (`inc ltd llc gmbh sl sa ag bv plc corp co limited srl spa ab oy`), collapse spaces |
| Title key | `<company key>\|<title casefolded, punctuation removed, spaces collapsed>`; the `(Verified job)` suffix is removed by the extraction rules (labelling rule 22), not here |
| Salary periods to year | year 1, month 12, day 260, hour 2080 |
| Currency table to EUR | `EUR 1.00, USD 0.90, GBP 1.15, CHF 1.05, PLN 0.23, SEK 0.09`, dated 2026-12-03 in the file; rounded values, **confirmed by the owner in the plan review**; any other currency passes the filter |
| Vacancy link | `https://www.linkedin.com/jobs/view/<digits>` only |
| Run list | latest 20, newest first |
| Poll interval of the run page | 5 s via htmx while the run is queued or running |

## Files that change

### PR1 — documents and the #26 fix

| File | Change |
|---|---|
| `docs/changes/27-vacancy-search/{intent,spec,plan}.md` | the three documents |
| `docs/adr/0014-run-problem-notifications.md` | new: supersedes only the notification bullet of ADR-0011 §6 (every run-level problem notifies; a single failed vacancy does not); status for the owner to set |
| `docs/adr/0015-code-driven-navigation-in-search-runs.md` | new: supersedes ADR-0004 Option C and decision point 2 for search runs only; agent browsing reviewed in #38; status for the owner to set |
| `docs/adr/README.md`, `CLAUDE.md` (ADR index), `docs/architecture.md`, `docs/adr/0004-agent-runtime.md`, `docs/adr/0011-browser-automation-policy.md` | index rows; a one-line "superseded in part by" note under the Status of ADR-0004 and ADR-0011, as ADR-0012/0013 did |
| `docs/requirements/use-cases.md` | UC-07 A5 (email on budget stop), UC-08 step 2 (every run-level problem emails, a challenge too), a new crash flow in UC-07 (A7) |
| `evals/labeling-rules.md` | rule 7: "AI-first development" and "AI SDLC" are stack items; version v4; the note that affected private labels are relabelled by the owner |
| `apps/jobfinder/src/jobfinder/llm/extraction.py` | `REQUIREMENTS_INSTRUCTIONS`: stack names AI-first development and AI SDLC |
| `evals/profile-extraction/requirements/02-prose.txt`, `expected.json` | the prose requirements file also asks for AI-first development; its expected `stack` gets the group (no new file, see Divergence log) |
| `apps/jobfinder/tests/unit/test_extraction.py`, `test_profile_eval.py` | AC1 |
| `evals/README.md` | a note that profiles created before this change must be re-created to get the AI-first stack items |
| `spikes/browser-flows/prompts/06-validate-27.md`, `spikes/browser-flows/README.md` | new prompt and a row in the scenario table: the A-1 check of the owner action "Before PR3a merges" (it has no code and touches no job board from the repo) |

### PR2 — models, LLM steps, filters, eval

| File | Change |
|---|---|
| `src/jobfinder/domain/vacancies.py` | new: `VacancyFields` (R8), `SearchCard`, `SearchPage`, `VacancyStatus`, `SkipReason`, `FailReason`, `FoundReason`, `Fit` (`fit`, `no_fit`, `unknown`), `FitVerdict`; closed value sets as the #24 labelling and `domain/profiles.py`, length caps |
| `src/jobfinder/domain/keys.py` | new: `company_key`, `title_key` |
| `src/jobfinder/domain/salary.py` | new: `to_year(amount, period)`, `to_eur(amount, currency)`, rate and period tables |
| `src/jobfinder/domain/filters.py` | new: `check_card(card, requirements)` (excluded company), `check_vacancy(fields, requirements)` returning the first failing `SkipReason` or `None` for the code filters, in R9 order; `apply_fit(verdict)` |
| `src/jobfinder/llm/vacancy_extraction.py` | new: `extract_search`, `extract_vacancy`, `judge_fit`, instructions (page text is data, delimiters, no tools, closed value sets, AI-first stack items), error mapping as in `llm/extraction.py` |
| `src/jobfinder/llm/gateway.py` | the three registry entries and step constants |
| `src/jobfinder/evals/vacancy_extraction.py` | new: loads `synthetic` and, if present, `private`; runs the two extraction steps over `kind: search` and `kind: vacancy` LinkedIn records; compares per field (stack as sets of canonical names per OR-group, salary numerically); runs the fit cases; prints the report; `--show-values` flag with the warning; exits 0; key from `OPENAI_API_KEY` |
| `evals/synthetic/pages/`, `cassettes/`, `expected.json` | new synthetic LinkedIn vacancies: an AI-first posting, a posting with injected text, a posting with a salary in month terms and one with no salary; labelled under rules v4; the loader tests keep passing |
| `evals/fit-cases/cases.json` | new: synthetic profile requirements and vacancy fields with the expected verdicts (Java and Kotlin, AI-first in another language, Java and Python, a location case) |
| `evals/README.md` | how to run the vacancy eval and what `--show-values` prints |
| `tests/unit/test_vacancy_models.py`, `test_filters.py`, `test_keys.py`, `test_salary.py`, `test_vacancy_extraction.py`, `test_vacancy_eval.py` | new |

### PR3a — search, open, store

| File | Change |
|---|---|
| `src/jobfinder/domain/runs.py` | `RunKind.SEARCH`; `Run` gains optional `profile_id`, `counters`, `cost_by_step`, `delivery`; `REASON_TEXT` for any new reason; `RETENTION_SEARCH = 12 months` |
| `src/jobfinder/storage/runs_repo.py` | `create_search_run(profile_id, now)` (one active run per profile), `get`, `list_recent`, `save_counters`, `add_cost`; both implementations; `expire_at` by kind |
| `src/jobfinder/storage/vacancies_repo.py` | new: `VacancyRepository` (`add_many`, `update`, `seen_keys(profile_id)`, `by_run`, `found_in_run`), in-memory and Firestore (`vacancies`, top level) |
| `src/jobfinder/browser/cards.py` | new, pure: `parse_url_and_title`, `job_id_from_url`, `find_card_ref(snapshot, title, company)`, `redact(text, names)` |
| `src/jobfinder/browser/gateway.py` | `search_url(profile)`, `open_search_page(page)`, `snapshot()` (targeted, capped, redacted), `open_card(title, company)` (fresh snapshot, ref lookup, click policy, pace, page-load count when the URL changes), `current_job_id()`; the skeleton's `check_search_page` stays |
| `src/jobfinder/pipeline/search_run.py` | new: the loop of the spec's Design (search, deduplicate and prefilter, open, filter, judge, store); counters; checks run and profile exist before each step; until PR3b, `BrowserBlockedError` and `BudgetExceeded` end the run *failed* with the reason |
| `src/jobfinder/worker/main.py`, `__main__.py` | `Dependencies` gains `profiles`, `vacancies`, `llm`; `_execute` dispatches `SEARCH`; dev wiring |
| `src/jobfinder/llm/gateway.py` | the gateway returns the cost of each call to the caller so the run can hold cost per step |
| `tests/unit/test_cards.py`, `test_gateway_search.py`, `test_search_run.py`, `test_vacancies_repo.py`, `test_runs_repo.py` (extended), `test_architecture.py` | new and updated |
| `infra/platform` (read only) | check the Firestore indexes; any new composite index is flagged for the owner |

### PR3b — blocks, resume, emails, deletion

| File | Change |
|---|---|
| `src/jobfinder/domain/runs.py` | `RunStatus.BLOCKED`; `ACTION_TEXT` and `is_run_problem` (the reasons `budget` and `profile_deleted` came in PR3a) |
| `src/jobfinder/pipeline/search_run.py` | `BrowserBlockedError` → *blocked* with the reason; `BudgetExceeded` → *stopped*; remaining vacancies `found` with `blocked` or `stopped`; resume path (reads counters, opens `found` first, skips pages read) |
| `src/jobfinder/storage/runs_repo.py`, `vacancies_repo.py` | `resume(run_id, now)` (only *blocked*), `delete_for_profile`, `record_delivery`; the re-send reads `list_recent` (no `unsent_problems`) |
| `src/jobfinder/notify/notifier.py`, `email_channel.py` | events `RunBlocked`, `RunStopped`, `RunFailed` (profile name, run id, reason, link; subject and body like `TestMessage`); the email channel renders them with CR/LF stripped from headers |
| `src/jobfinder/worker/main.py` | after the run, notify on a run-level problem and record delivery; at start, re-send for problems that ended less than a day ago without delivery |
| `src/jobfinder/config.py` | `public_url: str = ""` (`JOBFINDER_PUBLIC_URL`) |
| `infra/app/cloud_run_worker.tf` | env `JOBFINDER_PUBLIC_URL` from `google_cloud_run_v2_service.web.uri` |
| `src/jobfinder/web/profiles.py` | delete also removes runs and vacancies and stops an active run first (the confirmation text is PR4) |
| `tests/unit/test_blocks.py`, `test_resume.py`, `test_run_notifications.py`, `test_profile_delete_cascade.py` | new |

### PR4 — pages

| File | Change |
|---|---|
| `src/jobfinder/web/runs.py` | new: `POST /profiles/{id}/runs`, `GET /runs`, `GET /runs/{id}` (full page, fragment when `hx-request`), `POST /runs/{id}/resume`; link and text helpers |
| `src/jobfinder/web/run_view.py` | new: reasons and statuses in words, counts, vacancy rows, the LinkedIn link rule |
| `src/jobfinder/web/app.py` | the stub `/runs` route moves to `web/runs.py`; `NAV` unchanged |
| `src/jobfinder/web/templates/` | `runs.html` (list), `run.html`, `_run_body.html`, `profiles.html` ("Run now" or "View run"), `profile_delete.html` (text) |
| `src/jobfinder/web/static/app.css` | run header, counts list, stacked vacancy cards at 360 px, table at ≥ 48 rem, status badges with text |
| `tests/unit/test_web_runs.py`, `test_web_security.py` (extended), `test_routes.py`, `test_web_profiles.py` (delete text) | new and updated (`test_pages.py` needed no change: it already lists `/runs`) |
| `tests/ui/test_run_pages.py`, `tests/ui/conftest.py` | new: AC61, AC62; the live server exposes its run and vacancy repositories |
| `src/jobfinder/storage/runs_repo.py`, `web/uploads.py`, `web/profiles.py` | `set_start_error(value)`; no-store for `/runs` and `/checks`; the profiles page gets each profile's active run |
| `docs/architecture.md`, `docs/requirements/use-cases.md`, `README.md` | "planned" turned into "built" where they mention runs |

## Steps

### PR1

1. Branch `27-docs-and-extraction` from `main`; commit intent, spec and this plan (Draft).
2. Draft ADR-0014 and ADR-0015 from `docs/adr/template.md`, status Proposed; the owner sets Accepted before merge (`scripts/lint.sh` fails while one is Proposed). Update the ADR index in `docs/adr/README.md` and `CLAUDE.md`, and the notes in ADR-0004 and ADR-0011.
3. Update UC-07 A5, UC-08, add the crash flow; update `architecture.md` (notification events, navigation in search runs).
4. Labelling rule 7 and version v4; leave the private labels to the owner.
5. Extraction prompt, fictional AI-first requirements file and expected values, tests (AC1).
6. The A-1 prompt `06-validate-27.md` and its row in the kit README (see Owner actions).
7. `scripts/lint.sh`, `scripts/test.sh`; verifier; PR. The PR description lists the owner actions that follow from it.

### PR2

1. Models (`domain/vacancies.py`), keys, salary, filters, with tests first (AC4, AC5, AC8–AC14).
2. The three LLM steps and registry entries; fake-model tests (AC6, AC7).
3. Synthetic pages, labels and fit cases; loader tests.
4. The eval module and its offline test with a fake model; private-report tests (AC19, AC20, AC20a).
5. Owner runs the eval locally with a separate key (AC15–AC18); results are pasted without values into the PR if the owner wants them there.
6. Lint, test, verifier, PR.

### PR3a

0. Needs the owner's A-1 check result (Owner actions) before the PR is merged; the code can be written before.
1. Run and vacancy storage, in-memory first, then Firestore classes; retention (AC48).
2. `browser/cards.py` and gateway methods against recorded synthetic pages through `ReplaySession` (AC22, AC23, AC30, AC31, AC34).
3. The pipeline loop with fakes: search pages, dedup, prefilter, opening, filters, judging, storing, counters, limits (AC24–AC29, AC32, AC33, AC26a).
4. Worker dispatch, queue behaviour, cost per step, logs (AC41, AC42, AC47, AC50).
5. Architecture test (AC51); network guard (AC52).
6. Lint, test, verifier, PR.

### PR3b

1. Statuses and reasons; the pipeline's block, stop and resume paths (AC35–AC40).
2. Notification events, email rendering, delivery record, re-send (AC43–AC46).
3. Deletion cascade (AC49); `JOBFINDER_PUBLIC_URL` in config and in `infra/app`.
4. Lint, test, terraform fmt, verifier, PR.

### PR4

1. Routes and run view with unit tests (AC53–AC60, AC63).
2. Templates and CSS, mobile first; UI checks (AC61, AC62).
3. Docs touched by the change; the final checklist of CLAUDE.md for the whole issue; verifier verdict quoted in the PR.

## Owner actions

What only the owner can do, in order. Claude cannot do these (ADR status, private data, A-1, real runs).

| When | Action | How |
|---|---|---|
| **PR1, before merge** | Set ADR-0014 and ADR-0015 to Accepted | Read both ADRs, edit the Status row in the editor and commit. `scripts/lint.sh` fails while either is Proposed |
| **After PR1 is merged and deployed** | Re-create the search profiles, so the AI-first stack items are extracted | In the web app: Profiles, Delete the profile, New profile with the same two files. The saved extraction does not change by itself |
| **After PR1, before the PR2 eval** | Relabel the private records under labelling rule 7, v4 | In `evals/private/expected.json`, add "AI-first development" or "AI SDLC" to `stack_required` or `stack_nice` of the vacancies whose posting asks for that way of working, and update `labeling.reviewer` and `reviewed_at`. Local only; the file is never committed (`scripts/check_evals_private.py` fails the lint if it is) |
| **PR2, before merge** | Run the vacancy eval and read the per-field report | In a **separate terminal, not the agent's**, with a separate OpenAI project key that has a small spend limit (never the production key):<br>`cd apps/jobfinder`<br>`read -rs -p "Eval key: " EVAL_KEY; echo`<br>`OPENAI_API_KEY="$EVAL_KEY" uv run python -m jobfinder.evals.vacancy_extraction; unset EVAL_KEY`<br>The report prints ids, field names and counts. Add `--show-values` only to see the wrong and missing values; it prints a warning first, and its output is private: do not paste it into a PR, an issue or a chat. If fields are weak, tell Claude which fields and ids; the prompts change, then the eval runs again |
| **Before PR3a merges** | Run the A-1 check for what #27 relies on (ADR-0011 §10 item 2, adapted) | See the command below. Item 2 as written tests filters set by clicks; #27 sets nothing by clicks, it uses URL parameters and clicks only on cards, so the check covers exactly that. Record conclusions and numbers only in `docs/spikes/linkedin-search-validation.md` (no names, no raw pages) |
| **Before the first real run** | A short A-1 re-check of the search URL as built now | In A-1's browser: open the search with ` in <your city>` at the end of the keywords and report, in words, whether the results are in that city; and whether the targeted snapshot (`target` `main`) and the click result still show the `Page URL` line (the job id is read from it). Added after the A-1 check of #102 (`docs/spikes/linkedin-search-validation.md`) |
| **After PR4 is merged and deployed** | First real run | See the steps below |

### A-1 check before PR3a merges

The prompt `spikes/browser-flows/prompts/06-validate-27.md` is added in PR1. It asks the session to do only read-only steps on the real LinkedIn account of A-1: open the search URL built as in PR3a (`https://www.linkedin.com/jobs/search/?keywords=%28Lead%20Backend%29%20OR%20%28Solution%20Architect%29&location=Madrid&f_TPR=r604800&start=0`, with your own positions and location), take a snapshot, report the input parameters of `browser_snapshot` (is a targeted snapshot possible), open `start=25`, click one card and report the `currentJobId` in the URL, and say whether the `(…) OR (…)` keywords were understood. It makes no filter clicks. It stops on any challenge or login page.

In PowerShell, in a copy of the kit **outside** the repository (recordings hold personal data):

```powershell
Copy-Item -Recurse .\spikes\browser-flows C:\spikes\browser-flows-27
cd C:\spikes\browser-flows-27
. .\set-credentials.ps1
.\check-connection.ps1
claude
# in the session: edit the placeholders of prompts/06-validate-27.md, paste it, approve only the one card click
# /exit
python extract.py 06-validate-27
```

Pass means: the results page loads with cards for the combined keywords, page 2 loads with `start=25`, the card click gives a `currentJobId`, and no login page or challenge appears. Tell Claude the result (pass, or what failed, in words and numbers). If the targeted snapshot is not available, say so; the plan's fallback applies (risk R2). If anything fails, ADR-0011 is revisited before PR3a, as §10 says. Optional, same session style: §10 item 1 (20 `navigate` and `snapshot` calls without a blank page) is the other condition of that section.

### First real run after PR4

1. Settings: press "Check A-1" and "Send test email" and see both pass; confirm LinkedIn is logged in on A-1.
2. Profiles: choose one profile (re-created after PR1), press "Run now".
3. Watch the run page. Expected: queued, running, then completed within a few minutes (pauses of 1–5 s per action); counts that add up (cards read = already seen + opened + not opened + skipped by an excluded company); each vacancy with a status and a reason in words; the cost on the page (about $0.05).
4. Judge the result: are the skipped-by-filter reasons right for a few vacancies you open on LinkedIn, and did anything you would want slip through? Note wrong cases by vacancy title only, in words, for Claude; do not paste pages.
5. Press "Run now" again on the same profile: the run should find the same cards as already seen and open nothing new.
6. If a run ends *blocked*, fix the cause (log in on A-1), press "Resume run", and check that it continues without reopening what it already has. A blocked, stopped or failed run sends one email; a completed run sends none.
7. Do not run more than a couple of times a day: the limit is 150 page loads a day, and each run uses up to 27.

## Risks

| Risk | Mitigation |
|---|---|
| R1. The card finder fails on the real LinkedIn page structure (synthetic pages differ from real ones). | The finder is pure and tested on synthetic pages; the owner runs the eval and a manual run on their machine; failures show as `card_not_found`. The implementer may open private pages only to learn their structure (evals README) and writes synthetic ones from scratch. |
| R2. The A-1 Playwright MCP may not support a targeted snapshot. | One gateway method; fallback is the full snapshot with a size cap and redaction; ADR-0011 §10 validation item 2 is run by the owner before PR3a is merged. |
| R3. The model reads search pages badly (cards missed, ids invented). | Typed output, `job_id` accepted only from a URL pattern; eval AC15 on synthetic and private pages; a card without an id is normal. |
| R4. The 25 s timeout is too short for a 25-card page. | Measured in the eval; the registry value is configuration, changed with an eval run. |
| R5. Block detection raises a false positive on normal text ("captcha" in a job description). | Existing stop-trigger tests on recorded pages stay in the suite; a vacancy page that blocks is reported as a block, never retried; noted for the owner if it happens. |
| R6. The fixed currency table is wrong or stale. | Dated and rounded; unknown currency passes; the owner confirms the values in this review. |
| R7. A vacancy is written while its profile is deleted. | Accepted (spec F9); TTL removes it. |
| R8. ADR-0014 or ADR-0015 is not accepted in time. | PR1 cannot merge (lint fails); later PRs wait. |
| R9. Existing profiles lack the AI-first stack items. | Documented in PR1; the owner re-creates the profiles. |

## Proof

Every PR ends with `scripts/build.sh`, `scripts/lint.sh`, `scripts/test.sh` output pasted into the PR, and the `verifier` verdict. Unit tests run offline (socket guard). The two evals are local.

| Acceptance criterion | Evidence |
|---|---|
| AC1 | `test_extraction.py::test_27_ac1_requirements_instructions_name_ai_first_and_ai_sdlc`, `test_profile_eval.py::test_27_ac1_a_requirements_case_asks_for_ai_first_and_is_scored` |
| AC2 | `scripts/lint.sh` output |
| AC3 | `test_dataset.py` or a text check on rule 7 |
| AC4–AC7 | `test_vacancy_models.py`, `test_vacancy_extraction.py` |
| AC8–AC14 | `test_filters.py`, `test_salary.py`, `test_keys.py` |
| AC15–AC18 | eval run by the owner on the synthetic and private datasets: per-field report (no values) pasted in the PR |
| AC19, AC20, AC20a | `test_vacancy_eval.py` (fake model, planted private value, warning text) |
| AC21, AC52 | the network guard in `tests/conftest.py` stays on for every suite |
| AC22, AC23 | `test_gateway_search.py`: positions "Lead Backend" and "Solution Architect" with location "Madrid" give exactly `https://www.linkedin.com/jobs/search/?keywords=%28Lead%20Backend%29%20OR%20%28Solution%20Architect%29&location=Madrid&f_TPR=r604800&start=0` (and `start=25` for page 2); no `"` or `%22` appears; a profile without a location has no `location=`; a sixth position and characters beyond 80 are cut |
| AC24–AC29, AC26a | `test_search_run.py` over in-memory repositories and the replayed pages |
| AC30, AC31, AC34 | `test_cards.py`, `test_gateway_search.py` |
| AC32, AC33 | `test_search_run.py` |
| AC35–AC37 | `test_blocks.py` using every `stop-*` recorded page and an unreachable fake session |
| AC38, AC39, AC40 | `test_blocks.py`, `test_resume.py` |
| AC41, AC42 | `test_search_run.py`, `test_runs_repo.py` |
| AC43–AC46 | `test_run_notifications.py` with a fake channel |
| AC47, AC48 | `test_search_run.py`, `test_vacancies_repo.py`, `test_runs_repo.py` |
| AC49 | `test_profile_delete_cascade.py` |
| AC50 | log capture in `test_search_run.py` |
| AC51 | `test_architecture.py` |
| AC53–AC60, AC63 | `test_web_runs.py`, `test_web_security.py` |
| AC61, AC62 | `tests/ui/test_run_pages.py` (Playwright at 360, 768, 1280 px; axe) |

## Divergence log

### PR1

- **Branch:** the PR uses `27-vacancy-search` (where intent, spec and plan were committed), not `27-docs-and-extraction`; later PRs use their own `27-<slug>` branches. `main` could not be fetched in the sandbox, so `main` is merged by the owner's CI check or by a later `git merge origin/main`.
- **No notes added to ADR-0004 and ADR-0011.** ADR-0012 and ADR-0013 leave the superseded ADR unedited and carry the link in their own Supersedes row, the ADR index and `CLAUDE.md`; ADR-0014 and ADR-0015 do the same.
- **No new fictional requirements file for AI-first.** #26 AC20 fixes the eval at 3 to 5 requirements files and there are already five. The prose file (`02-prose.txt`) now also asks for AI-first development and its expected `stack` has the group `["AI-first development"]`.
- **The re-create note** is in `evals/README.md` (profile extraction section), not in the root README.
- **Targeted snapshots** are already used by the spike kit (`spikes/browser-flows/CLAUDE.md` says to prefer `browser_snapshot` with a `target`), so risk R2 is lower than planned; the A-1 check still reports the exact parameters.
- `evals/synthetic/expected.json` says "Labeling rules v4".

### PR2

- **Branch** `27-vacancy-models`, from `main` after PR1 (#98).
- **`FitVerdict` has no reason code.** The spec's design table mentions "a one-line reason code"; it would be neither stored nor shown, so the verdict is only `stack` and `location`.
- **The judge is skipped when there is nothing to compare** (`needs_judgement`: the profile has no stack or the vacancy names none, and the profile has no locations). This saves a call and is not in the spec; a verdict of `unknown` would have been the same result.
- **`evaluate` lives in `domain/filters.py`** (async, takes the judge as a callable), so AC13 is proven in PR2 without a pipeline.
- **Synthetic dataset:** four vacancy pages as planned, plus one search page without card links (repeated card, `(Verified job)` suffix, the "more results" line) for AC15; `test_dataset.py` counts changed (vacancies 2 to 6, searches 2 to 3). The pages are generated by hand-written content only; every company and id is invented.
- **Eval module:** `fit_requirements` and `fit_vacancy` are public helpers (the tests use them); the default report prints no value for any dataset, `--show-values` adds the warning and the values of wrong and missing fields.
- **Not yet run:** the real-model eval (AC15 to AC18) is the owner's action; the unit tests use fake models only.

- **Names differ from the PR2 table:** the verdict step is `check_fit(verdict)` (not `apply_fit`), `check_card` takes the company name (not the card), and no `evals/synthetic/cassettes/` were added: the extraction eval reads recorded pages, and the unit tests use a scripted fake model.
- **Review fix, salary filter:** a profile minimum with no period is treated as a year; with no currency the filter stays off (the spec's Filter rules say so; the earlier entry "profile salary without currency or period does not filter" is replaced by this). Follow-up for #26: the profile preview should later warn when the salary has no currency.
- **Note for PR3a, search snapshot size:** a search snapshot over `MAX_SEARCH_CHARS` must be cropped to the results list by the gateway, not refused, or every search fails when targeted snapshots are not available on A-1. `extract_search` keeps refusing an over-long text (`too_long`) as its last guard.
- **Review fixes from the owner's eval run (PR #101):**
  - *Salary K:* the vacancy prompt expands shorthand (69.2K to 69200, as the #26 requirements prompt does). Code guard in `domain/salary.py`: a yearly amount below 1,000 (after the period, before the currency rate) is implausible and counts as not stated, so the filter passes the vacancy; the stored salary stays as read. New synthetic vacancy `vacancy-linkedin-k-salary` (also covers aliases, a team stack outside the requirements and non-technologies); dataset counts changed (vacancies 6 to 7).
  - *Timeout:* `extract-vacancy` 25 s to 45 s (one call in about 20 timed out, on different pages); the other two steps stay at 25 s.
  - *Stack prompt:* methodologies (Scrum, Kanban, Agile), protocols and standards (OAuth, OpenID Connect, SAML, MCP) and categories (NoSQL, "SQL databases") are not stack items; "Our tech stack" and "We work with" lists outside the requirements go to `stack_nice` (labelling rule 8); "A/B" is two alternatives in one group, "A, B or C" one group.
  - *Canonical names in code:* `domain/technologies.py` holds a small alias table (Golang to Go, Apache Kafka to Kafka, DataDog to Datadog, Mongo to MongoDB, Postgres to PostgreSQL, K8s to Kubernetes), applied by `extract_vacancy` and, as the same table, by the eval comparison.
  - *Eval:* `stack_required` and `stack_nice` also report item recall (expected items found over all OR-groups as flat sets) and the count of extra items, next to match, missing and wrong. Tests that used a salary of 1 to 2 a year now use plausible amounts.
- **Review fixes from the third eval run (PR #101):**
  - *AI-first extraction:* the vacancy prompt adds `["AI-first development"]` (or `["AI SDLC"]` when written so) when the posting asks for AI as the main way software is built, with words such as AI-first, AI-native, AI SDLC, agentic coding or development, even without the exact words, and says the "not a technology" rule for methodologies and protocols does not exclude these two. New synthetic vacancy `vacancy-linkedin-ai-native` ("AI-native, agentic development"); dataset vacancies 7 to 8.
  - *judge-fit (owner decision):* when the profile's core is AI-first development or AI SDLC, a vacancy whose `stack_required` has an AI development tool (Claude Code, Cursor, GitHub Copilot) counts as AI-first too. Spec R10 updated; new fit case `ai-first-profile-ai-tool-vacancy`.
  - *Canonical names:* `canonical_stack` splits "A/B" into alternatives of one group (names that are one thing, such as CI/CD, TCP/IP, PL/SQL, are kept); the eval comparison uses the same function.
  - *Vacancy prompt:* certifications (for example "AWS Solutions Architect Associate"), practices (Infrastructure as Code) and work trackers (Jira, Confluence) are not stack items.

### PR3a

- **Branch** `27-search-run`, from `main` after PR2 (#101).
- **Reading and opening are interleaved per page** (spec Design step order differs): page 1 is read, its cards deduplicated and its vacancies opened, then page 2. The result list and the opened vacancies stay in the same order, and the browser is never sent back to page 1 (which would cost an extra page load). Deduplication state is shared over both pages; once 25 vacancies were tried, page 2 is not read.
- **The limit counts attempts** (a vacancy whose card was not found also uses one of the 25), not only pages opened; the `opened` counter counts pages actually opened.
- **Repository names:** `RunRepository.save_progress(run_id, counters, cost_by_step)` replaces `save_counters` and `add_cost` (one write); `VacancyRepository` has `add`, `update`, `seen`, `reopenable`, `by_run` (`found_in_run` and `seen_keys` are not needed: `seen` and `reopenable` return the rows and the pipeline builds the key sets). A card that matches a *found* or `llm_error` row of an earlier run reuses that row (it moves to the new run) instead of adding a second one.
- **Cost per step** is kept by `LlmGateway.cost_by_step` (a per-instance total) rather than returned by each call; the worker builds one gateway per run.
- **New reasons** `budget`, `profile_deleted`, `no_positions` are added in PR3a (the plan had `budget` and `profile_deleted` in PR3b), since the run ends `failed` with them until PR3b. An unreadable result list (the search step cannot return cards) ends the run `failed` with `internal_error`.
- **Click policy:** a card is the shallowest `cursor=pointer` element inside a `listitem` that holds the card's title and company exactly; the denied words of ADR-0011 §4 are checked against the clicked element's own name only (LinkedIn cards carry an "Easy Apply" label in their text, which must not block them).
- **Targeted snapshot:** not used yet; the gateway takes the full snapshot and, above 100,000 characters, crops it to the page header and the largest list (the review note for PR3a). It stays redacted of the profile's name and the notification email. The A-1 check (owner action) decides whether a targeted snapshot can replace the crop.
- **Stored title, company and location** are the card's, not the page header's, so keys stay stable; the page's typed fields are stored next to them.
- **Firestore indexes:** the new queries are `profile_id ==` with `status in [...]` (merges single-field indexes) and `profile_id ==` / `run_id ==` alone; `infra/platform` needs no new composite index, to be confirmed by the owner's first run.
- **Not done in PR3a (as planned):** blocked and stopped statuses, resume, run-level emails, profile deletion cascade, `JOBFINDER_PUBLIC_URL` (PR3b); pages (PR4).
- **Review fixes (PR #102):**
  - *Snapshot modes:* `BrowserGateway.snapshot(mode)`. `search` crops an over-long page to the results list, as before. `vacancy` crops to the job details pane and never to the results list: the pane is the largest container of the "About the job" heading (also "Acerca del empleo") that holds no result card (`browser/cards.crop_to_details`; the page header is kept), cut to `MAX_VACANCY_SNAPSHOT_CHARS` (80,000, the limit of `extract_vacancy`), so `too_long` cannot follow a crop. The pane is found by its heading and structure, since the repository holds no recorded selector notes; the owner's A-1 check confirms it on real pages.
  - *Wider than the review asked:* the vacancy crop is applied to every vacancy snapshot where the pane is found, not only over-long ones, because the model must not read a card of the list as the vacancy in a normal split view either. A small page without the heading is returned whole; a large page without it raises `DetailsNotFoundError`, and the vacancy is stored *failed* `page_unreadable` instead of a wrong extraction.
  - *Click policy:* the denied words of ADR-0011 §4 no longer apply to a card's own name (the job title, e.g. "Message Queue Engineer"); they still apply to any other element, and a card element whose name is not the title.
- **A-1 check done (owner, round 2 of #102):** findings are in `docs/spikes/linkedin-search-validation.md` (numbers and yes/no only). Consequences: `browser_snapshot` accepts `target`; the gateway asks for `main` and falls back to the full snapshot if the tool rejects it (then it stops asking); a targeted snapshot is therefore available and the crop is the fallback. `browser_navigate` returns a file path, so stop triggers are checked on the snapshot (test added). LinkedIn redirects `/jobs/search/` to `/jobs/search-results/` (still under the `/jobs/` policy path) and drops `location=`; the keywords now end with ` in <first location>` and `location=` is kept. Matching is loose after the exact cards; the filters carry the quality. Spec AC22, the Gateway paragraph, R5, R11, F4 and AC26a are updated.
- **Review fixes, round 2 (PR #102):**
  - `FailReason.DETAILS_NOT_FOUND` (`details_not_found`): a vacancy whose details pane was not found is *failed* but not *seen*; it is a candidate again next run, like `llm_error` (`Vacancy.seen`, `VacancyRepository.reopenable`), so a layout change cannot burn the vacancies of every run. `DetailsNotFoundError` now maps to it instead of `page_unreadable`.
  - `snapshot("vacancy")` raises `DetailsNotFoundError` whatever the size when the pane is not found; it never returns a snapshot that may hold the results list (this replaces "a small page without the heading is returned whole" above).
- **Owner action added, before the first real run:** a short A-1 re-check that the city is honoured with ` in <city>` in the keywords, and that the targeted snapshot and the click result still carry the page URL (the job id is read from it).

### PR3b

- **Branch** `27-blocks-resume`, from `main` after PR3a (#102).
- **Statuses:** a browser block ends the run *blocked* (reason of the block, `a1_unreachable` also when the A-1 secrets cannot be read); a budget stop ends it *stopped* with `budget`; a crash and `no_positions` stay *failed*. The vacancies not yet opened stay *found* with `blocked` or `stopped`. `budget` and `profile_deleted` were added in PR3a.
- **Resume:** `RunRepository.resume(run_id, now)` puts only a *blocked* run back to *queued*, clears its reason, finish time and delivery, and is refused when the run is gone or the profile has another queued or running run (an addition to the spec: two active runs of one profile would break the one-run rule). The pipeline continues from the stored counters: it opens the run's *found* vacancies first, loading their search page again without reading it (so a resume costs one page load for those), then reads the pages after `pages_read`. Each vacancy stores the `page` its card was read on (new optional field) so it can be found again.
- **Counters:** a new counter `attempts` is stored with the run so that a resumed run never exceeds 25 vacancies; an attempt cut short by a block or a budget stop is not counted (a resume tries it again). `not_opened` is recounted at the end from the run's *found* vacancies instead of being added up.
- **Emails:** `RunBlocked`, `RunStopped`, `RunFailed` (profile name, run id, reason, link; no vacancy, resume or token). Sent after a run that ends blocked, stopped by `budget` or failed; not for a lost lease, a deleted profile or failed vacancies. The delivery result is recorded on the run (`delivery`); at the start of each worker execution a problem that ended less than a day ago with no successful delivery is sent again (found through `list_recent(50)`, so no new Firestore index). A run that crashed in an earlier execution is marked *failed* at that start and is emailed by the same pass. The email channel puts every header value on one line (CR and LF removed).
- **Deletion:** the web delete removes the profile's runs first (a running run stops at its next step because its document is gone), then its vacancies, then the files and the profile document; each step is idempotent, so a second attempt after a failure completes. A worker whose run was deleted writes nothing; a vacancy it was in the middle of writing is removed when the next check finds the profile gone.
- **Config and infra:** `JOBFINDER_PUBLIC_URL` (`Settings.public_url`) is set on the worker job from `google_cloud_run_v2_service.web.uri`; there is no cycle (the web service does not refer to the job).
- **Not done in PR3b (as planned):** the run pages, "Run now" and "Resume run" buttons and the delete text (PR4); the web has no route that calls `resume` yet.
- **Review of #105:** (1) a *found* vacancy whose card is not found again after a resume stays *found* with the new reason `not_found_on_resume` (not *failed*, not "seen"), so the next run takes it again; `card_not_found` is only for a card read in the same execution. (2) The re-send is made once: the run's `delivery` records `resent`, and a run with `resent` is not sent again (the spec's "once"). (3) `save()` checks the run still exists before writing progress (after a page is read and at the end); a deleted run ends the execution as *stopped* `profile_deleted` with no write and no Firestore `NotFound`.

### PR4

- **Branch** `27-run-pages`, from `main` after PR3b (#105).
- **Built as planned:** `web/runs.py` (`POST /profiles/{id}/runs`, `POST /runs/{id}/resume`, `GET /runs`, `GET /runs/{id}` with a body-only fragment for `hx-request`), `web/run_view.py`, templates `run.html`, `_run_body.html`, `runs.html`, the "Run now" / "View run" button on each card, the delete text, CSS (counts grid, stacked vacancy cards; the cards stay stacked at every width, one column).
- **Divergences:** (1) the vacancy list is cards at every width, not a table at 48 rem; AC62 asks for cards at 360 px and one layout is less to keep. (2) `set_start_error(run_id, value=True)` can now clear the flag, so a successful second start removes "The worker could not be started". (3) A profile's active run is found through `list_recent(50)` (no new Firestore index). (4) `NoStoreMiddleware` now covers `/runs` and `/checks` too. (5) Run now for a profile with no position is a disabled button with a reason on the card, and the route answers 400. (6) The use case UC-05 got a "Built in #27" line; the kill switch (A2) stays unbuilt.
- **Wording:** the text for a login wall is the one built in PR3b ("Sign in to A-1's browser again, then resume the run."), not the example wording of AC56; the page and the email use the same sentence.
- **Not touched:** the UI checks of PR3 pages stay as they were; `architecture.md` and `README.md` had no "planned" text about runs to change.

### A-1 click schema (after the owner's re-check, Refs #27)

- `browser_click` is called with `target` (the ref) and `element`, as A-1's schema says; the fake rejects `ref` and unknown parameters.
- A click error saying the ref was not found: one fresh snapshot, the card resolved again, one more click; a second failure leaves the vacancy *found* with the new reason `stale_card` (not "seen"). Other tool errors are `browser_tool_error` (`a1_unreachable` before #121; it stays for transport errors). The run page text for `stale_card` is in `web/run_view.py` (`VACANCY_REASON_TEXT`), with a test.
- `docs/spikes/linkedin-search-validation.md`: the open items are closed with the owner's numbers.

### AI-search cards (after the first real run, Refs #27)

- **Cause:** on A-1, LinkedIn shows the AI-search layout. A result card is a clickable `button` (cursor pointer), not a `listitem`, so no card was found and all 18 vacancies failed with `card_not_found`; the run completed and sent no email.
- `browser/cards.py`: a card is also a clickable button whose subtree holds two or more text lines (the title and the company); the outermost such button is the card. A filter pill is not one. Listitem cards still work. Fakes (`linkedin_fakes.py`) build the three shapes from invented text: name starting with the title, name starting with the company, no name.
- Click policy (`gateway._click_card`): the card button may be clicked although its name holds "Dismiss <title> job" and "More options"; those, the title and the company are removed from the name and the denied words are checked on the rest. The inner buttons are not clickable (no pointer) and not cards, so a click on them is refused by the ref check.
- `card_not_found` is no longer "seen": finding a card loads no page, so F4 does not apply (spec F4, R5, R11, AC25, AC26a, AC30 updated). Existing vacancies with that reason are candidates again with no migration. A card that stays unfindable takes one attempt of the 25 in each run.
- New reason `all_vacancies_failed`: a run with at least three attempts, all failed, ends *failed* and emails the owner (R15, ADR-0014). Tests: gateway, cards, search run (three shapes, three and two failures), run notification.
- **Review of #108:** the owner's A-1 snapshots (Málaga 22 cards, Madrid 25) showed the click policy refused 7 of 43 cards: the name also holds the card's badges ("Viewed", "Promoted", "Posted 2 days ago", "Easy Apply" matched the denied word "apply"). Now every text below the card element (lines and the names of nested buttons) is removed from its name before the denied words are checked (`cards.inner_texts`); other elements keep the full check; a nested "Easy Apply" button is not a card and is never clicked. Listitem cards need the same two text lines as button cards, so pagination buttons ("Page 1") are not cards.
