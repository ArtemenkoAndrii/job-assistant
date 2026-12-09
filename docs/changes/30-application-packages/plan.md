# Plan: Tailored resume as a downloadable PDF

| | |
|---|---|
| **Issue** | #30 |
| **Spec** | [spec.md](spec.md) (Accepted) |
| **Status** | Approved |
| **Date** | 2026-12-09 |

<!-- Written in plan mode before any code. The first commit after approval saves this file as
     docs/changes/30-application-packages/plan.md with Status: Draft; code follows only after the owner sets
     it to Approved (CLAUDE.md, #96: Claude never sets that itself). -->

## Context

#29 stores a tailored resume per vacancy and shows it on the run page. #30 (simplified by the owner on 2026-12-09) adds one thing: a **Download PDF** action that renders that stored resume on request through the Modern template. No LLM call, no new stored data, no new collection. The spec (R1–R10, AC1–AC18) is accepted; this plan says how to build and prove it.

Reused as is:
- `StoredResume` / `ContactItem` / `normalize_text` (`domain/resumes.py`), `ResumesRepo.by_vacancy(run_id, vacancy_id)` (`storage/resumes_repo.py`), `VacanciesRepo.by_run(run_id)` (one query, filtered by id; no new repository method).
- The protected router (`web/app.py:145`: `check_origin` passes safe methods, then `authenticate`), the run-page view (`web/run_view.py`: `row()`, `VacancyRow`), `_run_body.html` and the `.button-link` style (`static/app.css:42`).
- Test helpers: `tests/unit/web_helpers.py`, the UI fixtures of `tests/ui/conftest.py` (Playwright and axe at 360/768/1280 px, as in `test_run_pages.py`), `InMemory*` repositories.
- WeasyPrint is already named in ADR-0005 and its system libraries are already in `.devcontainer/Dockerfile:45`.

## Findings that shape the plan

- **The dependency is not in the project yet** (`pyproject.toml` has `pypdf` but no `weasyprint`), so `uv add weasyprint` and a new `uv.lock` are part of the work. Inside the agent sandbox the uv cache is read-only (`scripts/lint.sh` fails there today), so this step, and running the full lint, may need the owner to run them with `!` or from a normal terminal.
- **`NoStoreMiddleware` covers only listed path prefixes** (`web/uploads.py:85`), so the PDF route sets `Cache-Control: private, no-store` itself.
- **The run page already splits added skills out of the groups** (`resume_view`), so the PDF must not reuse `ResumeView`; it builds its own context from `StoredResume` and merges added skills back (spec R4).
- **The run page reads every resume of the run without checking `expire_at`** (`web/runs.py:49`, `by_run`), and the TTL removal lags, so an expired resume can still be in the list. The button and the route must agree: one shared predicate decides both (see *Fixed by this plan*).
- **`StoredResume` has no company or title.** The company for the file name comes from the `Vacancy` found by id in `by_run(run_id)`; the route also requires `vacancy.run_id == run_id`, and the availability checks are the shared predicate below.
- **Architecture test**: `test_architecture.py` forbids `web`/`worker`/`pipeline` from importing `jobfinder.evals`. The new `pdf` package imports nothing from `evals` and nothing from `web`; `web` imports `pdf`.
- **Web memory is 512 MiB** (`infra/app/cloud_run_web.tf`); no change is planned unless the measurement says otherwise (spec flagged concern 1).

## Fixed by this plan (values the spec left open)

| Item | Value |
|---|---|
| Route | `GET /runs/{run_id}/vacancies/{vacancy_id}/resume.pdf`, plain `def` (thread pool), in a new `web/resume_pdf.py` router included in `protected` |
| Package | `src/jobfinder/pdf/`: `__init__.py`, `resume_pdf.py` (`render_resume_pdf(stored) -> bytes`, context builder, `url_fetcher`), `filename.py` (`download_name(stored, company) -> str`, `content_disposition(name) -> str`), `availability.py`, `smoke.py`, `resume.html.j2`, `modern.css`, `fonts/` |
| Templating | a dedicated Jinja2 `Environment(autoescape=True)` over the package directory; the stylesheet is passed to WeasyPrint as a `CSS` object (not inlined), `base_url` = the `pdf/` directory |
| `url_fetcher` | allows only `file:` URLs whose resolved path is inside `pdf/`; anything else raises, so no stored string can trigger a fetch; links stay annotations |
| Labels | `LABELS = {"summary": "Summary", "skills": "Skills", "experience": "Experience", "education": "Education"}`; `lang="en"` |
| Contacts | `build_contacts(items) -> list[Contact(text, href|None)]`: `EMAIL` → `mailto:` + text; `URL` → text if it starts with `http://`/`https://`, else `https://` + text; `PHONE` → no href |
| Skills | stored groups with empty item lists dropped; each added skill whose `normalize_text` is not in any group item is appended as one unlabelled group, in `added_skills` order |
| File name | parts stripped of control characters and `/ \ : * ? " < > |`, whitespace collapsed; join with ` - `, drop empty parts; the stem cut to 150 chars; `Resume` used when the name is missing; date = `stored.created_at.astimezone(UTC):%Y-%m-%d`. Header: `attachment; filename="<ascii fold or resume.pdf>"; filename*=UTF-8''<percent-encoded>` |
| Response headers | `Content-Type: application/pdf`, `Content-Disposition`, `Cache-Control: private, no-store`, `X-Content-Type-Options: nosniff` |
| Errors | missing or mismatched run, vacancy or resume, not prepared, expired: `404` plain text "Not found". Render error: `500` plain text; log line `resume pdf failed run=<id> vacancy=<id> error=<ExceptionType>` only |
| Availability predicate | `pdf_available(vacancy, stored, now) -> bool` in `pdf/availability.py` (pure, no web import): `vacancy.resume_status == PREPARED` and `stored is not None` and `stored.truthful` and `stored.resume is not None` and `stored.expire_at > now`. Used by `row()` (via `_resume_parts`, which passes the current time) and by the route, so the button and the download never disagree. An expired-but-present resume shows the existing "Tailored resume expired" line and no button |
| Lazy import | `weasyprint` is imported inside `render_resume_pdf`, not at module top |
| Run page | `VacancyRow.resume_pdf_link: str | None`, set only when `pdf_available(...)` is true; button "Download PDF" with the vacancy title in a `visually-hidden` span, `class="button button-link secondary"`, `download` attribute, placed before "Open on LinkedIn" |
| Smoke | `python -m jobfinder.pdf.smoke` renders a synthetic resume, checks `%PDF`, size ≤ 2 MB, extracted text with `pypdf`, embedded fonts, and prints render seconds and peak RSS; the CI step runs it in the built image |
| Image | runtime stage: `apt-get install -y --no-install-recommends libpango-1.0-0 libpangoft2-1.0-0 libharfbuzz-subset0`, then `apt-get clean` and remove `/var/lib/apt/lists/*`, before `USER app` |

## Files that change

### PR1 — documents (this branch, first)

| File | Change |
|---|---|
| `docs/changes/30-application-packages/{intent,spec,plan}.md` | intent and spec Accepted; this file, Status Draft |
| `docs/requirements/{use-cases,nfr}.md` | already updated in the intent commits (deferred parts, NFR-U5, NFR-U2); no further change |

### PR2 — code (after the owner sets the plan Approved)

| File | Change |
|---|---|
| `apps/jobfinder/pyproject.toml`, `uv.lock` | `uv add weasyprint`; lock committed |
| `apps/jobfinder/Dockerfile` | runtime-stage Pango and HarfBuzz subset libraries |
| `src/jobfinder/pdf/*` | new package as listed above |
| `src/jobfinder/pdf/fonts/Inter-{Regular,Medium,SemiBold,Bold}.otf`, `OFL.txt` | **owner step**: downloaded on the host from the Inter 4.x release (rsms/inter): the `.otf` files are under `extras/otf/` in the archive and the licence is its `LICENSE.txt`, committed as `pdf/fonts/OFL.txt` (the file is the SIL OFL 1.1 text; the stylesheet's comment says so); the version and SHA-256 of each file are written into the *Divergence log* of this plan |
| `src/jobfinder/web/resume_pdf.py` | the route |
| `src/jobfinder/web/app.py` | `protected.include_router(resume_pdf_router)` |
| `src/jobfinder/web/run_view.py` | `VacancyRow.resume_pdf_link`, set in `row()` through `pdf_available`; an expired resume gives the "Tailored resume expired" note and no link, as a removed one does |
| `src/jobfinder/web/templates/_run_body.html`, `static/app.css` | the button (a small rule only if the existing `.button-link` wraps badly at 360 px) |
| `.github/workflows/ci.yml` | new step under the real limits: `docker run --rm --memory=512m --cpus=1 -e JOBFINDER_ENVIRONMENT=dev jobfinder:ci python -m jobfinder.pdf.smoke` (an out-of-memory kill fails the step); the existing smoke step also logs the seconds from `docker run` to the first successful `/health` |
| `tests/unit/test_resume_pdf.py`, `test_pdf_filename.py`, `test_resume_pdf_route.py`, `test_images.py` | new and extended, see *Proof* |
| `tests/ui/test_run_pages.py` | AC15 at 360 and 1280 px with axe |
| `docs/architecture.md` | one line in the component list: `pdf` package; no new container |

## Steps

PR1:
1. Commit this plan as `docs/changes/30-application-packages/plan.md`, Status Draft; open the PR with `Closes`-free text (the code PR closes #30). Stop; the owner sets Approved.

PR2 (each step ends green: tests, Ruff, Pyright):
1. **Owner:** from the Inter 4.x release archive take `extras/otf/Inter-{Regular,Medium,SemiBold,Bold}.otf` and `LICENSE.txt` (commit it as `OFL.txt`), commit them under `pdf/fonts/`, and tell me the version and checksums.
2. `uv add weasyprint` (owner or outside the sandbox if the uv cache is read-only); commit `pyproject.toml` and `uv.lock`; `scripts/audit.sh` clean.
3. `pdf/filename.py` and `pdf/availability.py` with their unit tests (AC12, AC2).
4. `pdf/resume.html.j2`, `pdf/modern.css` (the issue's reference, with the four pitfalls: no letter-spacing, `nowrap` contacts, stylesheet as a separate file, `base_url`), `render_resume_pdf`, `build_contacts`, the skill merge, `url_fetcher`; unit tests on synthetic resumes with `pypdf` (AC3–AC11).
5. The route (using `pdf_available`), router wiring and header handling; route tests (AC13, AC14, AC17, AC4, AC18).
6. `VacancyRow.resume_pdf_link` (via `pdf_available`), the template button; view and UI tests (AC1, AC2, AC15).
7. `Dockerfile` libraries, `pdf/smoke.py`, CI smoke step, `test_images.py` check (AC16).
8. Docs: `architecture.md` line; verify the use-case and NFR notes still match.
9. Run `scripts/build.sh`, `scripts/lint.sh`, `scripts/test.sh`, `scripts/audit.sh`; paste the output; run the `verifier` subagent and quote its verdict in the PR.
10. After deploy (owner): download one real PDF on a phone and on a laptop; read the render time and peak memory from the CI smoke log, and the first start from the Cloud Run logs (NFR-A1 ≤ 10 s); report against the risks below.

## Risks

| Risk | Mitigation |
|---|---|
| Render time or memory too high on the 512 MiB web service (flagged concern 1) | the CI step runs under the real limits (`--memory=512m --cpus=1`) and prints seconds and peak RSS; one download renders one document at a time (the route is single-owner); if peak RSS > ~300 MiB or a download > 5 s, raise the web service memory in `infra/app` in a separate change the owner approves |
| Cold start grows (ADR-0005 negative consequence) | lazy import of WeasyPrint; CI logs the seconds from `docker run` to the first successful `/health` (threshold NFR-A1, ≤ 10 s; a longer time is reported in the PR, not silently accepted); after deploy the owner reads the first start from the Cloud Run logs against the same threshold |
| The image lacks a library the dev container has (tests green, prod broken) | same three libraries as `.devcontainer/Dockerfile`; a test compares the two lists; the CI smoke step renders a PDF in the built image (AC16) |
| A pitfall from the proof of concept returns (split words, lost hyphen, silent font fallback) | the four pitfalls are asserted directly (AC7, AC8, AC10): extracted text, link annotations and embedded font names |
| A stored string makes WeasyPrint fetch something (SSRF) | `url_fetcher` refuses all but package files; a test feeds a resume containing `https://`, `file:///etc/passwd` and `<img src=...>` text and asserts nothing is fetched and the text stays literal |
| Personal data in logs or the URL | the file name is built only in the response header; a log-capture test (AC13) asserts no name, company or resume text appears |
| `uv add` or lint cannot run in the sandbox (read-only uv cache) | owner runs `uv add` and the lint with `!` if needed; I report which command failed and why |
| Large binary fonts in the repo | accepted by the owner (intent decision 3); only four files and the licence |

## Proof

| Acceptance criterion | Evidence |
|---|---|
| AC1 | `test_run_view`: a prepared resume gives `resume_pdf_link == /runs/<run>/vacancies/<vac>/resume.pdf`; template test finds the "Download PDF" link |
| AC2 | same test over not-truthful, failed, skipped-by-limit, not reached, expired and removed, **and expired but still in the list** (`expire_at` in the past, resume present): no link; the expired ones show "Tailored resume expired", the others keep their note. `test_pdf_availability` covers the predicate case by case, and a test asserts the route and `row()` give the same answer for each case |
| AC3 | `test_resume_pdf_route`: 200, `application/pdf`, `%PDF` prefix, `len ≤ 2 MB` |
| AC4 | route test over a `StoredResume` built exactly as `resumes_repo._from_doc` returns it from a stored document in the #29 shape |
| AC5 | `test_resume_pdf`: `pypdf` text of a full synthetic resume contains every expected string; after removing page numbers it contains no other text |
| AC6 | resume with `why_needed`, `what_to_learn`, reviewer notes and an "Added integration tests…" bullet: notes and "Added:" absent, bullet present, added skills present, a missing one appended unlabelled |
| AC7 | heading order and whole words; empty sections absent; no `S U MMARY` |
| AC8 | contacts whole and ordered; link annotations (`/Annots` `/URI`) are exactly the expected `mailto:` and `https://` set; a hyphenated address survives extraction |
| AC9 | no contacts: renders, header text is name and headline |
| AC10 | Spanish and Cyrillic synthetic resumes: text unchanged, English headings, embedded fonts named `Inter` in the PDF font descriptors |
| AC11 | page size 595 × 842 pt (±1), no `/XObject` images, `n / N` on every page, a two-page fixture whose page ends never hold a bare heading |
| AC12 | `test_pdf_filename`: the example name, hostile characters, 150-char cut, missing name, missing company, two calls equal, header parses with `email.message`/RFC 6266 rules |
| AC13 | route test: path holds only ids; headers `Cache-Control`, `X-Content-Type-Options`; `caplog` has no name, company or resume text |
| AC14 | route tests: no session refused as in `test_auth`; unknown run, vacancy of another run, not prepared, expired-but-present: 404 with no resume content (same predicate as the button) |
| AC15 | `tests/ui/test_run_pages.py`: at 360 and 1280 px the link is visible with the disclosure closed, ≥ 44 × 44 px, no horizontal scroll, accessible name includes the title, axe clean |
| AC16 | `test_images`: runtime stage lists the three libraries; CI step `python -m jobfinder.pdf.smoke` in the built image under `--memory=512m --cpus=1`; `scripts/test.sh` run with the network blocked |
| AC17 | route test with `render_resume_pdf` forced to raise: 500, plain text, one log line with ids and exception type only |
| AC18 | existing `test_profile_delete_cascade` plus a route test: after `delete_for_profile`, the PDF route returns 404 |

Plus the done checklist of CLAUDE.md: build, tests and lint output pasted, `verifier` PASS quoted in the PR.

## Divergence log

- **Fonts (owner step 1, done):** Inter 4.1 (`https://github.com/rsms/inter/releases/download/v4.1/Inter-4.1.zip`), `extras/otf/Inter-{Regular,Medium,SemiBold,Bold}.otf`, and the archive's `LICENSE.txt` as `OFL.txt` (SIL OFL 1.1). SHA-256, computed with `sha256sum` on the committed files (the list in the owner's message was empty):

  | File | SHA-256 |
  |---|---|
  | `Inter-Regular.otf` | `d4f2b9e148059a15f014cb0f0b8fea8cd11bfa447dd483bedf1b0adc0e2ba799` |
  | `Inter-Medium.otf` | `6c222ed2c3660524dd0c14fb745e00fee65c5361ab28f60fba6730bf4e648763` |
  | `Inter-SemiBold.otf` | `0a4d30778fa2dc239368d90fd854b88b27e7ede737450da72686a90eca66f02c` |
  | `Inter-Bold.otf` | `9fc6261e817d0b1b2bf1953d8799bb1c837d11aeebbf83ae352e7b4d6de6425d` |
  | `OFL.txt` | `262481e844521b326f5ecd053e59b98c8b2da78c8ee1bdbb6e8174305e54935a` |
- **Fifth pitfall, found once the fonts were there** (after the issue's four): the same `FontConfiguration` must go to both `CSS(...)` and `write_pdf(...)`. WeasyPrint ignores `@font-face` unless one `FontConfiguration` is passed to both `CSS(...)` and `write_pdf(...)`; without it the PDF silently fell back to DejaVu. Fixed in `render_resume_pdf`; AC10 has a negative test that fails when a system font is embedded and one that reproduces the missing-configuration bug. The PDF names the fonts after the stylesheet's family (`Resume`), not `Inter`, so AC10 and `pdf.smoke` check that each embedded font program is Inter (`inter_fonts`), not the font name.
- **`uv add weasyprint` ran in the agent sandbox** with PyPI allowed for that one command (weasyprint 70.0, lock committed). `scripts/lint.sh` and `scripts/test.sh` also run with `UV_CACHE_DIR` and `XDG_CACHE_HOME` pointed at the temp directory; no `!` run was needed.
- **`NoStoreMiddleware` changed** (`web/uploads.py`): it overwrote every `/runs…` response's `Cache-Control` with `no-store`, which would have replaced the route's `private, no-store` that the spec (AC13) asks for. It now keeps an existing value that already contains `no-store`; every other route is unchanged (`test_web_security` still passes).
- **`modern.css`: `hyphens: none`** instead of the reference's `-weasy-hyphens: none`, which WeasyPrint 70 logs as deprecated. Same effect.
- **Template: `g['items']`** (the reference's form) because `g.items` on a dict resolves to the dict method; the header, role line and sections also skip empty parts (no name, no contacts, no employer) so nothing renders `None` or a stray comma.
- **File name:** the 150-character cut is applied to `<Name> - <Company>` so the date always stays; the ASCII fallback drops leading separators (`2026-12-09.pdf` when the name has no ASCII letters).
- **Existing tests updated for #30:** `test_web_runs.py::test_ac38_…` (#29: "no pdf control" became "the disclosure has no control; one PDF link outside it") and `tests/ui/test_run_pages.py::test_ac62_…` (a card link may be "Download PDF" as well as "Open on LinkedIn").
- **Run page:** an expired-but-still-stored resume now shows "Tailored resume expired" (no disclosure, no link), as the plan's shared predicate requires; before, it was still shown until the TTL removed it.
- **First local measurement (not the CI measurement under `--memory=512m --cpus=1`):** one render in the dev container took 2.5 s cold with the fallback font, peak RSS 172 MiB.
- **`pdf.smoke` prints** `import_seconds`, `first_render_seconds`, `second_render_seconds` and `peak_rss_mib`, so the CI log shows what a first download is made of (import, cold render) and what later ones cost.
- **CI:** the cold-start line uses shell arithmetic (`date +%s%3N`, milliseconds), not `bc`; unverified until the first CI run.
- **PR review #123, fetcher bypass fixed.** `_PackageFetcher` checked the raw URL path while urllib's `FileHandler` decodes it, so `file://<PACKAGE_DIR>/%2e%2e/…/etc/hostname` (and the `%2F` form) passed the check and read a real file outside the package (reproduced). The check now judges the path the file system sees (`_inside_package`): `urlsplit`, scheme `file`, no query or fragment, host empty or `localhost`, `url2pathname(path)`, `resolve()`, `is_relative_to(PACKAGE_DIR)`; a NUL byte or an unreadable path is refused. `test_the_fetcher_reads_package_files_only` gained the `%2e%2e`, `%2F`, mixed, `%00`, other-host, query and fragment URLs and the `localhost` host as an allowed case.
- **CI test job installs `libpango-1.0-0 libpangoft2-1.0-0 libharfbuzz-subset0`** before `scripts/test.sh` (as the runtime image and the dev container do), so pytest no longer logs WeasyPrint's HarfBuzz-Subset deprecation warning. This changes `ci.yml`, so the owner pushes it from the host (the agent token has no `workflow` scope).
- **CI measurements (PR #123, owner's report):** import 0.30 s, first render 0.10 s, peak RSS 105 MiB under `--memory=512m --cpus=1`, cold start 2.2 s from `docker run` to the first successful `/health` (NFR-A1: 10 s), `scripts/audit.sh` clean. They are far under the plan's thresholds (> 5 s a download, > ~300 MiB peak, 10 s cold start), so no memory change in `infra/app`; the 4 s import seen in the dev container was a cold disk cache.
