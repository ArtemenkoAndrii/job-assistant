# Plan: Search profile management — PR1 (LLM gateway, extraction, eval)

| | |
|---|---|
| **Issue** | #26 (PR1 of 2; the PR says `Refs #26`, PR2 closes it) |
| **Spec** | [spec.md](spec.md) (Accepted) |
| **Status** | Approved |
| **Date** | 2026-12-02 |

## Context

PR1 delivers everything the profile preview needs except storage and screens: reading the two uploaded files, the minimal LLM gateway of ADR-0004 (registry, cost ledger, budget guard, provider settings), the two extraction agents, and a local eval of the extraction on fictional files. No UI, no Firestore profile collection, no web route. PR2 (storage, pages, settings, UI checks) is planned separately after PR1 merges.

Acceptance criteria covered: **AC1–AC22**. AC11–AC14 are proven only by the eval with the real model, run by the owner (the dev sandbox has no OpenAI key and no route to the API).

Reused as they are: `SecretReader`, `InMemorySecretReader`, `NotConfiguredError` (`storage/secret_reader.py`); the repository pattern of `storage/page_loads.py` (protocol, in-memory class, Firestore class with a lazy client import); `Settings` (`config.py`); the autouse socket guard in `tests/conftest.py` (NFR-M5); the `jobfinder.evals` package and its isolation test (`tests/unit/test_evals_isolation.py`); `evals/README.md` conventions; labelling value sets from `evals/labeling-rules.md`.

Right after approval, the first commit saves this plan as `docs/changes/26-search-profiles/plan.md`; code comes after. Branch `26-search-profiles` already holds the intent and spec.

## Files that change

| File | Change |
|---|---|
| `docs/changes/26-search-profiles/plan.md` | new, this plan (first commit); Divergence log and Proof filled at the end |
| `apps/jobfinder/pyproject.toml`, `uv.lock` | `uv add "pydantic-ai-slim[openai]" pypdf` |
| `src/jobfinder/domain/files.py` | new: `UploadRejected(reason)`, `Reason` enum (`unsupported_format`, `content_mismatch`, `unreadable`, `empty`, `no_text`, `too_large`, `too_long`); `read_upload(filename, data) -> str`; limits `MAX_BYTES = 5 MiB`, `MAX_CHARS = 30_000` (AC1–AC5) |
| `src/jobfinder/domain/profiles.py` | new: `ResumeFields`, `Salary`, `RequirementsFields` and the value enums (`WorkMode`, `Seniority`, `YesNo`, `Period`); `extra="forbid"`, length caps, empty defaults (AC6–AC8). Field names as in the spec table, incl. `needs_visa_sponsorship` |
| `src/jobfinder/storage/ledger.py` | new: `CostLedger` protocol (`month_total(month) -> float`, `add(month, step, input_tokens, output_tokens, cost)`); in-memory and Firestore (`cost_ledger/{yyyy-mm}`, `Increment`, `expire_at` 12 months) |
| `src/jobfinder/storage/secret_reader.py` | modified: constant `OPENAI_API_KEY = "openai-api-key"` |
| `src/jobfinder/config.py` | modified: `llm_monthly_cap_usd: float = 10.0` |
| `src/jobfinder/llm/gateway.py` | new: `StepConfig` (model id, effort, `UsageLimits`, prices), `REGISTRY` with `extract-preview` (Luna, low, 3 requests, 30k tokens, 25 s); `LlmGateway(ledger, secrets, cap, clock, model_factory)`; `run(step, output_type, instructions, prompt)`; `BudgetExceeded`, `LlmError`; default model factory = `OpenAIResponsesModel` with `store=False`, no instrumentation, key read once from the secret reader |
| `src/jobfinder/llm/extraction.py` | new: `extract_resume`, `extract_requirements`, `extract_both` (concurrent); prompt wrapping in delimiters; `ExtractionError(reason)` (`budget`, `timeout`, `model_error`, `invalid_output`) (AC9, AC10) |
| `src/jobfinder/evals/profile_extraction.py` | new: case loader, scoring (match / missing / wrong per field), report, `main()` (`python -m jobfinder.evals.profile_extraction`); an env-based secret reader for `OPENAI_API_KEY`; in-memory ledger; always exits 0; the report shows expected and actual values for `wrong` and `missing` fields (AC19). It reads only the committed fictional folder (no `--root` option), so it can never print real data |
| `evals/profile-extraction/` | new, committed, fictional: `requirements/` (bullets `.md`, prose `.txt`, `.pdf`, missing fields, injected text), `resumes/` (two), `expected.json`, `build_pdf.py` (stdlib-only generator of a text-layer PDF from a `.txt` source, so the binary is reproducible) |
| `evals/README.md` | modified: a section on this eval: what it is, that it is not a CI gate, and how to run it safely: a **separate OpenAI project key with a small spend limit**, never the production key; run in a separate terminal (not the agent's) with `read -rs`, passing the key to the one command only; never in `.env`, `devcontainer.json` or a shell profile, so the agent's environment never holds it |
| `tests/unit/test_{files,profile_models,ledger,llm_gateway,extraction,profile_eval}.py`, `tests/unit/fake_model.py` | new (`test_gateway.py` already holds the BrowserGateway tests, so the LLM gateway tests are `test_llm_gateway.py`; `fake_model.py` is the scripted model they share) |

Not touched in PR1: web routes, templates, `storage/profiles_repo.py`, `file_store.py`, devcontainer, CI workflow, ADRs, use cases, NFRs. `docs/architecture.md` is checked for a line that calls the LLM gateway "planned" and updated only if it does.

## Design notes

- **Gateway call.** `run()` (1) reads the month total, refuses with `BudgetExceeded` when `total + worst_case > cap`, where worst case = the step's token ceiling × its output price (ADR-0004); (2) builds an agent with the step's model and settings, `output_type`, `instructions`, no tools; (3) runs it under `asyncio.timeout(step.timeout)` with the step's `UsageLimits`; (4) computes cost from `result.usage()` and the price table; (5) writes the ledger entry; (6) logs step, tokens, cost and duration only, never prompt or output.
- **Tests inject the model.** `model_factory` defaults to the OpenAI one; tests pass pydantic-ai's `FunctionModel` / `TestModel`, so nothing real is built and the socket guard never fires.
- **Prompt safety.** Instructions say the delimited text is data, to extract only what it states, to leave anything else empty, and to use only the listed value sets. The file text is wrapped in `<file_text>…</file_text>`; an occurrence of the closing tag inside the text is neutralised before wrapping.
- **Value sets** live once, in `domain/profiles.py`, and are also the JSON schema the model sees; a value outside a set fails validation (AC7).
- **Text reading.** `.pdf` → `pypdf` text of all pages; `.txt` and `.md` → UTF-8 (BOM allowed). Checks in order: extension, size, content (`%PDF-` prefix or UTF-8), emptiness, text found, length. The reason carries no content.
- **Eval data.** One fictional person across the files. Emails use `example.com`, URLs an `example.*` host (LinkedIn as `https://linkedin.example.com/in/…`), phone numbers the reserved `555-01xx` range. `expected.json` entries hold `id`, `kind` (`resume` / `requirements`), `file`, `tags` (`bullets`, `prose`, `pdf`, `missing_fields`, `injected`) and `expected` in the typed models' shape; the loader validates them with the same models.
- **Eval run.** In a separate terminal, with the eval project key (see `evals/README.md`):
  ```
  read -rs -p "Eval key: " EVAL_KEY; echo
  OPENAI_API_KEY="$EVAL_KEY" uv run python -m jobfinder.evals.profile_extraction; unset EVAL_KEY
  ```
  It prints one block per case: each field with its verdict (`match`, `missing`, `wrong`) and, for every `missing` or `wrong` field, the expected and the actual value, so a failing prompt can be fixed from the report. The data is fictional and committed, and the command reads only that folder, so the report carries nothing real. A summary line closes the report. The key is never printed or logged.

## Steps

Test first for each step; run `uv run pytest` for the new file before moving on.

1. Commit `plan.md` (this plan).
2. Dependencies: `uv add "pydantic-ai-slim[openai]" pypdf`; confirm Python 3.14 wheels resolve and `scripts/audit.sh` is clean; fix the pydantic-ai API names used below against the installed version (`Agent`, `UsageLimits`, `OpenAIResponsesModel`, `FunctionModel`).
3. `domain/profiles.py` and `tests/unit/test_profile_models.py` (AC6, AC7, AC8).
4. `domain/files.py` and `tests/unit/test_files.py` (AC1–AC5): PDFs for the tests are built in the test with `pypdf` (blank page → `no_text`; text PDF from the eval builder).
5. `storage/ledger.py` and `tests/unit/test_ledger.py`: one contract test run against the in-memory class; the Firestore class mirrors it and is exercised with a fake client object for the increment call shape.
6. `llm/gateway.py` and `tests/unit/test_gateway.py` (AC15, AC16, AC17, AC18-gateway part, AC9 timeout part; file `test_llm_gateway.py`).
7. `llm/extraction.py` and `tests/unit/test_extraction.py` (AC5 no call on too-long, AC9, AC10, AC18).
8. Eval data: write the fictional files and `expected.json`; `build_pdf.py` produces the PDF; commit both the generator and its output.
9. `evals/profile_extraction.py` and `tests/unit/test_profile_eval.py` (AC19, AC20, AC21, plus a scoring unit test); the owner reviews the fictional files for invented-ness.
10. `evals/README.md` section, including the key-handling rules above; check `docs/architecture.md`.
11. Run `scripts/build.sh`, `scripts/lint.sh`, `scripts/test.sh`, `scripts/audit.sh` and paste the output. Run the `verifier` subagent and quote its verdict.
12. Open the PR (`Refs #26`, not `Closes`). Ask the owner to run the eval with the real key and paste the report into the PR as the evidence for AC11–AC14; findings that expose a prompt or model problem are fixed in this PR before merge.

## Risks

| Risk | Mitigation |
|---|---|
| The model id `gpt-6-luna` (from the spike's `pricing.json`) is wrong or changed | It sits in one registry constant; the owner's first eval run fails with a clear model error, fixed in the registry |
| Pydantic AI API names differ from what this plan assumes | Step 2 checks the installed version before any gateway code; deviations go in the Divergence log |
| `pydantic-ai-slim` or `pypdf` has no Python 3.14 wheel, or fails `pip-audit` | Step 2 finds out first; fallback: pin another version, or ignore a non-applicable finding by ID with a reason (ADR-0005) |
| `uv` cannot write its cache in the sandbox, and PyPI is not reachable from it | Run with `UV_CACHE_DIR` under `$TMPDIR`; if PyPI is still blocked, ask the owner to run `uv add` and `scripts/lint.sh` outside the sandbox |
| Firestore ledger code is tested only with a fake client | Keep it to one `set(..., merge=True)` with `Increment`; first real exercise is in PR2's deploy |
| The eval cannot be run by me (no key, no route) | The owner runs it in a separate terminal; AC11–AC14 stay open on the PR until the report is pasted |
| The eval key leaks into the agent's environment or the repo | Separate project key with a small spend limit; `read -rs` into one command; never `.env`, `devcontainer.json` or a shell profile (documented in `evals/README.md`); the key is never printed or logged |
| An LLM extracts a value the file does not state | Instructions forbid it, the eval's missing-fields case measures it, and PR2 shows the preview before saving |
| Injection text steers the model | Delimiters, no tools, typed output with closed value sets; the injected-text case measures what remains |
| A log line carries file text or extracted values | Gateway logs counts and cost only; `caplog` test on a text with a recognisable phone number and email (AC18) |
| `git push` fails in the sandbox (no credentials) | The owner pushes the branch (`! git push`); commits are made locally |

## Proof

| Acceptance criterion | Evidence |
|---|---|
| AC1–AC4 | `test_files.py`: `resume.docx`; bad PDF header and non-UTF-8 text; empty file and blank-page PDF; 5 MB + 1 byte |
| AC5 | `test_files.py` (30,001 characters rejected) and `test_extraction.py` (a counting fake model is never called) |
| AC6, AC7, AC8 | `test_profile_models.py`: extra field and wrong types rejected; out-of-set value for each enum field rejected; omitted values stay `None` or empty |
| AC9 | `test_extraction.py`, `test_llm_gateway.py`: failing model and a slow model with a small timeout → `ExtractionError` (`model_error`, `timeout`), one model call each |
| AC10 | `test_extraction.py`: agent has no tools, instructions contain the data statement, the prompt wraps the text in delimiters, a closing tag inside the text is neutralised, output type is the typed model |
| AC11–AC14 | Eval report from the owner's local run with the real model, pasted in the PR (resume, bullets, prose, PDF, missing fields, injected text) |
| AC15 | `test_llm_gateway.py`: ledger at the cap → `BudgetExceeded`, model call count 0 |
| AC16 | `test_llm_gateway.py`: two calls → two entries for `extract-preview` with tokens and cost |
| AC17 | `test_llm_gateway.py`: the secret reader saw only `openai-api-key`; model settings carry `store=False` and no instrumentation; registry values used |
| AC18 | `test_llm_gateway.py`, `test_extraction.py`: `caplog` holds no text, phone or email |
| AC19 | `test_profile_eval.py`: the command with a fake model that returns the expected values → all `match`, exit 0; with a wrong value → `wrong` and a missing value → `missing`, each report line showing the expected and the actual value, still exit 0 |
| AC20 | `test_profile_eval.py`: 3–5 requirements files carrying each style tag, 1–2 resumes, expected values validate against the typed models, each file < 5 MB |
| AC21 | `test_profile_eval.py`: regex scan of every eval file (emails, URLs, phones); the owner's review of names and companies |
| AC22 | The autouse socket guard in `tests/conftest.py` is active for every new test; `scripts/test.sh` output pasted |

## Divergence log

- **Test file name.** `tests/unit/test_gateway.py` already exists (BrowserGateway). The LLM gateway tests are in `test_llm_gateway.py`. (I first overwrote the existing file by mistake and restored it from git before committing; `git diff` shows it unchanged.)
- **No `instrument` argument.** Pydantic AI 2.x has no `instrument=` on `Agent`; instrumentation is off by default and nothing enables it. The test asserts `agent.instrument` is falsy instead.
- **Typed model settings.** `StepConfig.model_settings()` returns `OpenAIResponsesModelSettings` (Pyright strict) rather than a plain dict.
- **Failed calls are costed too.** The gateway passes a `RunUsage` into the run and records it in `finally`, so tokens spent by a call that then fails (invalid output, timeout) still reach the ledger. The plan said "on success".
- **`Salary.gross` is `StrictBool`.** Lax mode turned the string "yes" into `True`; a model's wrong type must be rejected (AC7).
- **`extract_*` checks the text length itself** (`ExtractionError("too_long")`, no LLM call) besides `read_upload`, so AC5 holds for any caller.
- **`LlmGateway.openai_model` is public** (the test for AC17 calls it); `extract_both` collects both results before raising the first error, so both calls are costed.
- **Format.** `ruff format` (py314 target) writes `except OSError, ValueError:` (PEP 758) in `evals/profile_extraction.py`.
- **PR #89 review, 2026-12-02.**
  - Resume `languages` is a map `{language: level or null}` (the shape of `required_languages` in the #24 labelling; #30 needs the level). Changed in the spec (R4, Requirements fields, AC6, AC11), `ResumeFields`, the prompt, `expected.json` and the scoring (a map is compared by name and level, case and order ignored). `resumes/02-resume.txt` now also lists a language without a level (German), which must come out as `null`.
  - The salary prompt expands shorthand ("90k" becomes 90000, "1.2m" becomes 1200000). The PDF case is now "Pay: 65k-80k GBP a year before tax" (a plain hyphen: the hand-built PDF is Latin-1 and has no en dash); expected values are unchanged.
  - `02-prose.txt` says "work in Lakeside or Riverton" instead of "time zones", so the locations are explicit.
  - The eval's `_flatten` splits only nested models (salary), not maps.
- **Carried to the PR2 plan:** call `read_upload` through `asyncio.to_thread` (it parses PDFs, which blocks the event loop) and cap the number of PDF pages it reads; use UTC for the ledger month (`LlmGateway` defaults to the local `datetime.now`; PR2's wiring passes a UTC clock, or the default changes).
- **Dependency audit not run here.** `scripts/audit.sh` fails in the dev sandbox: `pip-audit` cannot create its cache (`platformdirs` refuses world-writable parents). CI runs it; the PR checks it.

## Evidence run (2026-12-02, dev sandbox)

- `scripts/build.sh`: built `jobfinder-0.1.0` sdist and wheel.
- `scripts/lint.sh`: every stage ok (shellcheck, JSON, Markdown links, A-1, ADR status, evals/private, infra rules, `terraform fmt`, Ruff check and format, Pyright 0 errors, gitleaks).
- `scripts/test.sh`: hook and script tests ok; application tests `276 passed` (after the review fixes).
- Open: AC11–AC14 (owner's eval run with the real key), AC21's review of names and companies, `scripts/audit.sh` (CI).
