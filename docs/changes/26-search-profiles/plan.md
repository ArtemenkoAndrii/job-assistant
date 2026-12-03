# Plan: Search profile management — PR2 (storage, pages, settings, UI checks)

| | |
|---|---|
| **Issue** | #26 (PR2 of 2; this PR says `Closes #26`) |
| **Spec** | [spec.md](spec.md) (Accepted) |
| **Status** | Approved |
| **Date** | 2026-12-02 |

## Context

PR1 (#89) is merged; its plan is in git history (`docs/changes/26-search-profiles/plan.md` at `68f56a1`): file rules, typed models, cost ledger, LLM gateway, extraction, eval. PR2 adds the part the user sees: profile storage (Firestore + Cloud Storage), the Profiles, New profile, Delete and Settings pages, and the Playwright/axe checks. It covers **AC23–AC55** and the items carried in plan.md's Divergence log. Branch `26-search-profiles` has `main` merged (`9f1dfd4`).

Carried items (owner's list):
1. `read_upload` runs through `asyncio.to_thread`, and PDF reading is capped.
2. The ledger month uses UTC.
3. `PYDANTIC_AI_NO_BANNER=1` in the image, so the banner does not reach Cloud Run logs.
4. Chromium installed at image build (F8); the owner rebuilds the container.

Reused as is: `create_app` and `app.state` wiring, the `protected` router (`check_origin`, `authenticate`), `_page`, `NAV`, `base.html`, `app.css`; the repository pattern (protocol, `InMemory*` with a lock, `Firestore*` with a lazy client and `@firestore.transactional`, as in `storage/page_loads.py` and `runs_repo.py`); `read_upload`, `UploadRejected`, `Reason`; `extract_both`, `ExtractionError`; `LlmGateway`; `FirestoreCostLedger`; `SecretManagerReader`; `ScriptedModel` in `tests/unit/fake_model.py`; the `make_client` fixture and the socket guard in `tests/conftest.py`; the `checks.py` htmx pattern (fragment when `hx-request`, else 303 redirect; forms work without JS).

## Findings that shape the plan

- **Pico is not in the repo.** ADR-0005 says "Pico, vendored", but `web/static/` has only a hand-written `app.css` (mobile-first, 44 px targets) and `htmx.min.js`. PR2 extends `app.css` with form, card and badge styles. No new CSS framework (simplest, no new asset). Flagged in Decisions below.
- **`python-multipart`, `google-cloud-storage`, Playwright and an axe runner are not installed.**
- **`test_pages.py` asserts that htmx is the only `<script>`**, and `test_routes.py` lists the known routes. So the UI is built with htmx attributes only (no inline JS), and both tests are updated.
- **Profiles are not in the Firestore TTL list** (kept until deleted, NFR-P3); the bucket has no lifecycle rule on `profiles/`; the `web` service account already has `datastore.user`, `storage.objectUser` on the files bucket and `secretAccessor` on `openai-api-key`. Infra needs one change: the `JOBFINDER_FILES_BUCKET` env var on the web service.
- Listing at most 3 profiles needs no Firestore composite index.

## Files that change

| File | Change |
|---|---|
| `docs/changes/26-search-profiles/plan.md` | new in the PR2 first commit: this plan (replaces the PR1 plan text under a "PR2" heading; PR1 plan stays in history); Divergence log and Proof filled at the end |
| `apps/jobfinder/pyproject.toml`, `uv.lock` | `uv add python-multipart google-cloud-storage`; dev group: `playwright==X`, `axe-playwright-python`; register pytest marker `ui` |
| `src/jobfinder/domain/files.py` | modified: PDF page cap (`MAX_PDF_PAGES = 30`); pages are read one by one and reading stops once the text passes `MAX_CHARS`; over either limit → `Reason.TOO_LONG` (no new reason, so the spec's wording holds) |
| `src/jobfinder/llm/gateway.py` | modified: default clock is `datetime.now(UTC)`; the ledger month and `expire_at` follow it |
| `src/jobfinder/domain/profiles.py` | modified: `Profile` model (`id`, `name`, `active`, `created_at`, `resume_path`, `requirements_path`, `resume`, `requirements`) and `validate_name` (1–60 characters after trimming) |
| `src/jobfinder/domain/email_address.py` | new: `validate_email(value) -> str` (one `@`, non-empty local part, domain with a dot, no whitespace or control characters, ≤ 254 characters); raises `ValueError(reason)` (AC47) |
| `src/jobfinder/storage/profiles_repo.py` | new: `ProfileRepository` (`list`, `get`, `create`, `set_active`, `delete`), `ProfileLimitReached`; `InMemory…` (lock) and `Firestore…` (collection `profiles`; `create` runs in a transaction that counts the documents and refuses at `MAX_PROFILES = 3`) (AC25, AC26) |
| `src/jobfinder/storage/file_store.py` | new: `FileStore` (`put(path, data)`, `delete(path)`, delete is idempotent); `InMemory…` and `CloudStorage…` (lazy `google.cloud.storage` import, the only one) |
| `src/jobfinder/storage/settings_repo.py` | modified: `set_notification_email` on the protocol and both classes; `notification_email()` stays the notifier's lookup (AC46) |
| `src/jobfinder/config.py` | modified: `files_bucket: str = ""` (`JOBFINDER_FILES_BUCKET`) |
| `src/jobfinder/web/app.py` | modified: `create_app(..., profiles=None, files=None, gateway=None)`; production builds Firestore/Cloud Storage/`LlmGateway(FirestoreCostLedger(), SecretManagerReader(project), cap)`, dev and tests get in-memory ones; includes the two new routers into `protected`; the `/profiles` and `/settings` stub routes move into the new modules; adds the upload size limit and `no-store` (below) |
| `src/jobfinder/web/profiles.py` | new: routes of the create flow, activate/deactivate, delete (below) |
| `src/jobfinder/web/settings_routes.py` | new: `GET /settings`, `POST /settings/email` |
| `src/jobfinder/web/uploads.py` | new: `BodyLimitMiddleware` (pure ASGI, scoped to the two upload paths) and the `no_store` router dependency |
| `src/jobfinder/web/templates/` | `profiles.html`, `profile_new.html`, `_preview.html`, `profile_delete.html`, `settings.html` (rewritten); `base.html` unchanged |
| `src/jobfinder/web/static/app.css` | modified: form fields and labels, `.card` grid, `.badge`, `.button.danger`, `.notice`/`.error`, preview label/value lists; 360 px first, grid at ≥ 48 rem |
| `apps/jobfinder/Dockerfile` | modified: `ENV PYDANTIC_AI_NO_BANNER=1` in the runtime stage |
| `.devcontainer/Dockerfile` | modified: install Playwright at the version pinned in `uv.lock` and run `playwright install --with-deps chromium` at build, with `PLAYWRIGHT_BROWSERS_PATH=/opt/pw-browsers` readable by the `node` user; `allowed-domains.txt` unchanged |
| `.github/workflows/ci.yml` | modified: a step before `scripts/test.sh` runs `uv run playwright install --with-deps chromium`, with `~/.cache/ms-playwright` cached by the Playwright version; the timeout stays 10 min unless the step needs more (then raise to 15 and say so) |
| `infra/app/cloud_run_web.tf` | modified: env `JOBFINDER_FILES_BUCKET` from the platform layer's bucket variable (check `app/variables.tf` for how it is exposed) |
| `docs/architecture.md`, `docs/requirements/use-cases.md` | checked; updated only where they call profiles or settings "planned" |
| `tests/unit/test_{profile_repo,email_address,images,web_profiles,web_preview,web_settings,web_security}.py` | new (`FileStore` is tested in `test_profile_repo.py`); `test_files.py`, `test_llm_gateway.py`, `test_routes.py`, `test_pages.py`, `test_csrf.py` updated; `conftest.py` `make_client` takes the new overrides |
| `tests/ui/` | new: `conftest.py` (app on `127.0.0.1` in a thread, dev mode, fakes; Playwright/Chromium version check), `test_profile_pages.py` (AC52–AC55) |

Not touched: ADRs (the Pico divergence is flagged for the owner, not decided here), the worker, `evals/`, `infra/platform`.

## Design

**Cloud and data**
- `profiles/{id}` (id = `uuid4().hex`): `name`, `active`, `created_at`, `resume_path`, `requirements_path`, `resume`, `requirements`. Files at `profiles/{id}/resume.<ext>` and `profiles/{id}/requirements.<ext>`; the extension comes from the checked list `.pdf/.txt/.md`, never from the client's name as a path. No `expire_at`.
- `create` pre-allocates the id; the route stores both files first, then creates the document in the count transaction. On any failure after the first `put` it deletes the files it stored (AC40). Delete removes both files first (idempotent), then the document, so a failed attempt leaves a retryable profile (AC44).
- `created_at` and the ledger month use UTC.

**Create flow** (spec Design, decision F4: files posted twice, no staging)
- One `<form id="profile-form" method="post" action="/profiles" enctype="multipart/form-data">`: name, resume, requirements.
- The "Preview" button carries `hx-post="/profiles/preview" hx-target="#preview" hx-encoding="multipart"` and `hx-disabled-elt`/`hx-indicator` ("Reading files…").
- `POST /profiles/preview`: refuse at 3 profiles; validate the name only for display; for each file `await asyncio.to_thread(read_upload, name, data)`; `extract_both` (the budget guard runs inside the gateway). Success → `_preview.html`: two labelled lists ("From your resume", "From your requirements"), "Not found" and a warning per empty field except positions, a hidden `fields` input holding JSON of both models plus the SHA-256 of each file's text, and "Save profile" (`form="profile-form"`, so it posts the form with the files again). No positions → the button is disabled with the AC31 text. `ExtractionError` and `UploadRejected` → an error fragment with the reason next to the file name and "Try again"; `budget` → "Previews are unavailable until next month" (AC36). Values are autoescaped; LinkedIn is plain text (AC35).
- Changing a file clears the preview with htmx only: each file input has `hx-get="/profiles/preview/clear" hx-trigger="change" hx-target="#preview"`, returning an empty fragment (AC34). No inline JS, so `test_pages.py` keeps its single-script rule.
- `POST /profiles`: repeat the file checks, parse `fields` with the typed models (AC38), **compare the digests with the saved files' text** (so a preview can only be saved with the files it was made from — R6 — even without the htmx clearing), refuse empty `positions` (AC31), validate the name (AC39), refuse at 3 (AC25/AC26), store, 303 to `/profiles`. Errors re-render `profile_new.html` with the name kept and nothing stored (AC28). The digest is a small addition to the spec's hidden JSON; it adds no stored data.
- **Upload limit (AC27):** `BodyLimitMiddleware` on `POST /profiles` and `/profiles/preview` counts body bytes as they arrive (and checks `Content-Length` up front) and answers 413 beyond `2 × MAX_BYTES + 64 KiB`, before Starlette spools the rest. The per-file 5 MB rule still applies after parsing. The test sends an oversize body and asserts the request is refused, nothing is stored, and the receive loop stopped early.

**Other routes** (all on `protected`, so IAP, owner and Origin checks apply — AC48)
- `GET /profiles` list, `GET /profiles/new` (303 back with the explanation at 3), `POST /profiles/{id}/activate|deactivate` (303), `GET|POST /profiles/{id}/delete` (confirmation names the profile; unknown id → 404).
- `GET /settings`, `POST /settings/email` (validated; error under the field; saved note; the system-checks card stays).
- **`Cache-Control: no-store`** through one router dependency on every new router (AC49).
- **Logging:** routes log only ids, counts and reason codes; a test captures logs through the full flow with a recognisable phone number and email (AC50).

**Gateway and wiring**
- Production: `LlmGateway(FirestoreCostLedger(), SecretManagerReader(project), settings.llm_monthly_cap_usd)`; the default clock becomes UTC in the gateway itself, so no caller can forget it.
- Dev and tests: in-memory ledger, secrets and stores; tests inject a gateway with `ScriptedModel`. No fake-model mode for dev (the UI checks inject their own); without a key, dev previews show the "try again" error.
- `PYDANTIC_AI_NO_BANNER=1` is set in the runtime image; a unit test reads the Dockerfile and asserts the line, and the image smoke test in CI starts the worker, so a regression shows in logs.

**UI checks** (`tests/ui/`, marker `ui`)
- Fixture starts the dev-mode app with uvicorn on `127.0.0.1:0` in a thread; Playwright (sync API, Chromium) opens Profiles (empty, three profiles), New profile (empty, error, preview), Delete confirmation and Settings at 360, 768 and 1280 px.
- AC52: `scrollWidth <= clientWidth`. AC53: axe with WCAG 2.2 AA tags, zero violations. AC54: every button and link ≥ 44×44, every input has a label. AC55: "Activate or Deactivate" and "Delete" are visible buttons on a card at 360 px, one tap each.
- Version guard: the fixture compares the installed Playwright version with the one the image was built with (`PLAYWRIGHT_VERSION` build arg also written to an env var) and fails with "rebuild the dev container" on a mismatch. A missing browser fails, it does not skip.
- The tests run under `scripts/test.sh` with the rest, in CI after the Chromium step. The socket guard still applies (only `127.0.0.1`).

## Steps

Test first for each step; run the new test file before moving on. `UV_CACHE_DIR=$TMPDIR/uv` in the sandbox.

1. First commit: save this plan as `docs/changes/26-search-profiles/plan.md` (PR2 section; Status Draft until approved).
2. Dependencies: `uv add python-multipart google-cloud-storage`, dev `playwright axe-playwright-python`; confirm Python 3.14 wheels and pin the Playwright version; register the `ui` marker.
3. Carried items in PR1 code: PDF page cap and early stop in `domain/files.py`; UTC default clock in the gateway (extend `test_files.py`, `test_llm_gateway.py`).
4. `domain/email_address.py`, `Profile` and `validate_name` (AC39, AC47 rules).
5. `storage/file_store.py` and `storage/profiles_repo.py` with in-memory classes first: contract tests (limit 3, two concurrent creates → one wins, activate, delete), Firestore classes against fake clients for the call shape (AC25, AC26).
6. `settings_repo.set_notification_email` (AC46).
7. `web/uploads.py` (body limit, `no-store`), then `web/settings_routes.py` + `settings.html` (AC45–AC47).
8. `web/profiles.py` and templates: list and limit (AC23–AC26), then preview (AC27–AC36), then save (AC37–AC40), then activate/deactivate/delete (AC41–AC44).
9. Security tests: foreign `Origin`, no identity, non-owner on every new route; `no-store`; the log capture; update `test_routes.py` (AC48–AC51).
10. `app.css` form and card styles; update `test_pages.py`.
11. `apps/jobfinder/Dockerfile` banner env; `.devcontainer/Dockerfile` Chromium; `ci.yml` Chromium step; `infra/app/cloud_run_web.tf` env; `terraform fmt`/`validate` where available.
12. **Pause:** ask the owner to rebuild the dev container. Until then the UI checks cannot run in the sandbox.
13. `tests/ui/` (AC52–AC55); fix layout and accessibility findings.
14. `scripts/build.sh`, `lint.sh`, `test.sh`, `audit.sh` (CI if the sandbox cannot); paste the output; docs checks; the `verifier` subagent, quoting its verdict.
15. Open the PR `Closes #26`, with the PR1 eval-report status noted; the owner adds the `openai-api-key` value before merge (F5).

## Decisions for the owner

1. **Pico:** the repo has no Pico; PR2 uses extended hand-written CSS. Option: vendor Pico instead (larger diff, restyles existing pages). Default: hand-written; ADR-0005's wording would be corrected in a follow-up.
2. **Digest of the files inside the preview payload** (above): kept unless you object.
3. **PDF page cap of 30** under the existing "too long" reason, so the spec text is unchanged.
4. **axe runner:** `axe-playwright-python` (bundles axe-core). If it fails the audit or has no 3.14 build, fall back to vendoring `axe.min.js` under `tests/ui/`.

## Risks

| Risk | Mitigation |
|---|---|
| UI checks cannot run until the container is rebuilt | Step 12; everything else is proven by unit tests first; AC52–AC55 stay open until the rebuild |
| Playwright version in the image differs from `uv.lock` | Pin in both; the fixture fails with a clear message |
| Chromium download makes CI exceed 10 min | Cache the browser; raise the timeout to 15 min if needed and note it |
| Starlette parses the whole multipart body before the route sees it | The body-limit middleware aborts early; the test proves it |
| Concurrent creates exceed 3 | Firestore transaction counts and creates; in-memory lock; concurrent test (AC26); real Firestore is first exercised on deploy |
| A failed file or document write leaves orphans | Files first then document, cleanup on failure, idempotent delete; tests AC40, AC44 |
| An axe or 44 px failure needs CSS rework | UI tests come after the CSS step; fixes are part of step 13 |
| `uv`/PyPI access in the sandbox (as in PR1) | `UV_CACHE_DIR`; the owner runs `uv add` outside if blocked |
| `git push` has no credentials in the sandbox | The owner pushes (`! git push`) |
| Personal data in logs or pages | `no-store`, log-capture test, fictional fixtures only (NFR-P6, P7) |

## Proof

| Acceptance criterion | Evidence |
|---|---|
| AC23, AC24 | `test_web_profiles.py`: empty state with enabled action; two profiles show name, state, date |
| AC25, AC26 | `test_web_profiles.py` (disabled action, refused POST) and `test_profile_repo.py` (two concurrent creates at two profiles → one wins) |
| AC27 | `test_web_security.py`: oversize body refused early, nothing stored |
| AC28, AC33, AC36 | `test_web_preview.py`: refused file reason beside its name with the name kept; failing and timing-out models → error with "Try again"; ledger at the cap → unavailable message |
| AC29, AC30, AC31, AC32, AC34, AC35 | `test_web_preview.py`: field lists and salary display; "Not found" and warnings; disabled save and refused POST; save with positions only; new files → new preview and digest mismatch refused; escaped HTML, LinkedIn as text |
| AC37–AC40 | `test_web_profiles.py`: stored document and file paths; bad or missing payload; name rules; failing second `put` or document write leaves nothing |
| AC41–AC44 | `test_web_profiles.py`: state after reload; confirmation, delete, cancel; failing file delete keeps the document, retry completes |
| AC45–AC47 | `test_web_settings.py`, `test_email_address.py`: shown, stored, returned by `notification_email()`, invalid forms refused with the stored value unchanged |
| AC48, AC49 | `test_web_security.py` and `test_routes.py`: 401/403 and foreign `Origin` on every new route; `no-store` on pages and fragments |
| AC50 | `test_web_security.py`: `caplog` across preview, save, delete |
| AC51 | The autouse socket guard; fakes only; `scripts/test.sh` output |
| AC52–AC55 | `tests/ui/test_profile_pages.py` at 360, 768, 1280 px; Playwright output pasted |
| Carried items | `test_files.py` (page cap), `test_llm_gateway.py` (UTC month), Dockerfile test (banner), Chromium build step and version guard |

## Divergence log

- **`JOBFINDER_FILES_BUCKET` needed a new variable in `infra/app`.** The app layer had no `files_bucket` variable, so it now has one (`var.files_bucket`, passed to the web service as `JOBFINDER_FILES_BUCKET`), fed by the Environment variable `FILES_BUCKET` (set by the owner in `production` and `plan`) through `TF_VAR_files_bucket` in `app-plan.yml`, `deploy.yml` and `drift.yml`. Each of those steps masks the name in the public logs first. The runbook's variable table lists it; the bootstrap guard still checks only the six original variables, so an empty `FILES_BUCKET` shows up as a failing plan, not a guard message.
- **No browser cache in CI.** The Chromium step runs `uv run --locked playwright install --with-deps chromium` on every run. `actions/cache` would need a pinned commit SHA like the other actions, which I cannot verify offline. Revisit if the job nears the 10 minute limit.
- **Routes split.** `web/pages.py` holds the template environment, navigation and `page()` so the new routers can render pages without importing `web/app.py`; `uploads.py` holds two ASGI middlewares (body limit, `no-store`) instead of a router dependency, because a dependency's headers are not applied to a response object a route returns.
- **Dev has no fake model.** As planned; dev previews end in "Try again" without a key.
- **UI checks run after the rebuild:** `tests/ui` 57 passed (Chromium 159, Playwright 1.65.3). One fix: the "Back to profiles" link was 19 px high, now a 44 px target.
- **Evidence (sandbox, before the rebuild):** build ok; lint ok (Ruff, Pyright 0 errors, gitleaks); `364 passed` without `tests/ui`; `scripts/audit.sh` not run here (CI).
