# Plan: UX polish of profiles, settings and run pages

| | |
|---|---|
| **Issue** | #95 |
| **Spec** | [spec.md](spec.md) |
| **Status** | Approved |
| **Date** | 2026-12-09 |


## Context

#26/#27 pages work but look rough, and the run page does not lead with the result; #28–#30 and #121 added content that never got a layout. The spec (accepted) defines 19 requirements and 31 ACs; the intent's decisions fix tabs as `?tab=` links, Madrid time in one place, and polling that refreshes only status and counts. This plan delivers it in **four PRs, each green on its own** (lint, tests, build, verifier PASS, screenshots at 360 and 1280 px). Every PR says `Refs #95`; the last one says `Closes #95`. Branch per PR from the latest `main`: `95-chrome`, `95-run-page`, `95-runs-list`, `95-profiles-settings` (the spec/plan PR comes first, from `95-ux-polish`). All paths are under `apps/jobfinder/` unless stated.

Findings from reading the code that shape the plan:
- Time is formatted in three places as UTC: `web/run_view.py:when`, `web/checks.py:_when`, and the profile card (`profiles.html`, `strftime`).
- `tzdata` is not in `pyproject.toml`/`uv.lock` and `python:3.14.6-slim` has no system zone files, so `ZoneInfo("Europe/Madrid")` would fail in the container; it works in the dev container only because the system has tzdata. `uv add tzdata`.
- The run page is one template `_run_body.html` that polls itself (`hx-get="/runs/{id}"`, `hx-swap="outerHTML"`) and the `hx-request` branch of `show_run` returns it.
- `.badge` is the only chip today; there is no shared macro file; `pages.TEMPLATES` is the one Jinja environment (use `TEMPLATES.env.globals`/filters for helpers).
- `active_runs()` in `web/runs.py` already reads `list_recent(50)`; profile cards reuse that query for the last run.

## PR 1 — Chrome: Madrid time, chip macro, navigation (R1, R2, R3; AC1–AC4)

| File | Change |
|---|---|
| `pyproject.toml`, `uv.lock` | `uv add tzdata` |
| `src/jobfinder/web/localtime.py` | new: `MADRID = ZoneInfo("Europe/Madrid")`; `local(moment)`; `long(moment)` → "9 Dec 2026, 15:14 Madrid"; `short(moment)` → "9 Dec, 15:14 Madrid" |
| `src/jobfinder/web/run_view.py` | `when()` uses `localtime.long`; add `status_kind()` mapping `RunStatus` → chip kind (Completed ok; Blocked, Stopped warn; Failed bad; Running, Queued info) and `VACANCY_KIND` (Matched ok, Skipped muted, Failed bad, Not opened muted) |
| `src/jobfinder/web/checks.py` | `_when` uses `localtime.long` |
| `src/jobfinder/web/pages.py` | register `chip` helpers; `NAV` unchanged |
| `src/jobfinder/web/templates/_macros.html` | new: `chip(kind, text)` → `<span class="chip chip-KIND"><span class="dot" aria-hidden="true"></span>text</span>` |
| `src/jobfinder/web/templates/{run,_run_body,runs,profiles}.html`, `base.html` | replace `.badge` with `chip`; profile created date through `localtime`; Active/Inactive chips |
| `src/jobfinder/web/static/app.css` | `.chip*` (dot + tinted background, 4.5:1 checked), nav pill via `nav a[aria-current]`, no underline on nav links, Sign out stays right; drop `.badge` |
| `tests/unit/test_localtime.py` | new (AC1, AC2) |
| `.github/workflows/ci.yml` | new step after "Smoke test the image", run in the built image: `docker run --rm jobfinder:ci python -c "from datetime import datetime, UTC; from zoneinfo import ZoneInfo; t = datetime(2026, 7, 9, 14, 14, tzinfo=UTC).astimezone(ZoneInfo('Europe/Madrid')); assert (t.hour, t.minute) == (16, 14), t"`. The agent token has no `workflow` scope, so the owner pushes this file from the host (as in #30); the PR body carries the exact step |
| `tests/unit/test_chip_contrast.py` | new: reads the text and background colour of each chip kind (`ok`, `warn`, `bad`, `info`, `muted`) from `app.css` and asserts a WCAG contrast ratio ≥ 4.5:1, so a kind that no UI state renders is still checked (axe stays as well) |
| `tests/unit/test_chips.py`, `tests/unit/test_pages.py` | chip mapping and nav (AC3, AC4); update `.badge` and "UTC" assertions in `test_checks_routes.py`, `test_page_loads.py`, `tests/ui/test_run_pages.py` |

Steps: (1) `uv add tzdata`, run `scripts/audit.sh` offline-skip note; (2) `localtime.py` + unit tests incl. summer time; (3) switch the three call sites; (4) macro + CSS; (5) contrast test against the chip colours in `app.css` (fix colours until ≥ 4.5:1); (6) swap badges; (7) fix existing tests; (8) lint/test/build, screenshots; (9) give the owner the `ci.yml` step to push from the host.

## PR 2 — Run page: fragments, polling, tabs, matched card, Not opened (R4–R15; AC5–AC19, AC30)

| File | Change |
|---|---|
| `src/jobfinder/web/run_view.py` | `RunView` gains `duration`, `headline`, `strip` (counts minus Matched, plus Cost), `tab`, `tab_counts`, `rows` for the selected tab, `not_opened`, `polling = active and not start_error`. `VacancyRow` gains `resume_chip`, `resume_codes`, `reason_chip`; drop `resume_note`/`resume_warning`. `select_tab()` whitelists `matched|skipped|failed`. Re-filter wording: `skipped_by_filter` + reason `salary` + no `fields.salary.min/max` → "Estimated pay below your minimum (employer research)". `duration_text()` from `started_at`/`finished_at` (running: now − started) |
| `src/jobfinder/web/runs.py` | routes: `GET /runs/{id}` (full page, `?tab=`), `GET /runs/{id}/status` (fragment; sets `HX-Trigger: run-finished` when not active), `GET /runs/{id}/vacancies?tab=` (fragment). Remove the `hx-request` branch. Unknown run → same 404 |
| `src/jobfinder/web/templates/run.html` | breadcrumb "Runs / date", heading, two regions |
| `src/jobfinder/web/templates/_run_status.html` | new: chip, Madrid start + duration, info line (#114), headline, "All counts" `<details>` (open-on-wide), reason/action, Resume, start-error block; polls `every 3s` only if `polling` |
| `src/jobfinder/web/templates/_run_vacancies.html` | new: tab links (`aria-current="page"`, counts), Matched cards, compact Skipped/Failed rows, empty states, collapsed "Not opened" block; `hx-get` with current tab on `run-finished from:body`; never polled |
| `src/jobfinder/web/templates/_run_body.html` | deleted (replaced by the two fragments) |
| `src/jobfinder/web/templates/_vacancy_card.html` | new: header, actions row (Download PDF, Open on LinkedIn, outside `<details>`), *Tailored resume* then *Employer details*, both closed; resume block in PDF order, notes in a tinted box |
| `src/jobfinder/web/static/app.css` | tabs, headline, strip + counts disclosure (visible ≥ 48rem), `.card-actions` (flex ≥ 48rem, grid below, 44 px), compact rows, notes box; `@media (min-width: 80rem), print` becomes `@media print` with ▸ hidden (R19 print part) |
| `tests/unit/test_run_page.py`, `test_web_runs.py` | new/updated: tab selection and unknown tab, headline, duration, chips per resume state, re-filter vs hard-filter wording over both paths, fragments and `HX-Trigger`, no polling on start error, 404, no resume text in the URL or the request log (AC5, AC7–AC13, AC16–AC19, AC31) |
| `tests/ui/test_run_pages.py` | updated states + no-JS context (`java_script_enabled=False`) for tabs and disclosures; open disclosure survives a status poll; layout at 360/768/1280 (AC6, AC12, AC14, AC15, AC16, AC28 print, AC29, AC30) |

Steps: (1) view model + unit tests first; (2) routes + fragment tests; (3) templates and CSS; (4) UI tests incl. open-`details`-survives-poll and print emulation; (5) lint/test/build, screenshots of every run state.

## PR 3 — Runs list (R16; AC20–AC22)

| File | Change |
|---|---|
| `src/jobfinder/web/runs.py` | `run_list` builds rows: Madrid start, profile, status chip, matched/opened/skipped (`counters` `matched`, `opened`, `filtered`), cost, reason text for statuses other than completed (`REASON_TEXT`, so `browser_tool_error` is covered), `can_resume` for blocked; splits active runs into the "Running" block |
| `src/jobfinder/web/templates/runs.html` | `<table>` ≥ 48rem and compact list below it (the other `display: none`); Resume as POST form to `/runs/{id}/resume`; Running block with link |
| `src/jobfinder/web/static/app.css` | table, compact rows |
| `tests/unit/test_run_page.py`, `tests/unit/test_web_runs.py`, `tests/ui/test_run_pages.py` | list rows, reasons, Resume only on blocked, running block not repeated; axe and no scrolling for the list (AC20–AC22, AC29) |

## PR 4 — Profiles, Settings, dossier CSS (R17, R18, R19; AC23–AC27)

| File | Change |
|---|---|
| `src/jobfinder/web/profiles.py` | `profiles_page` adds per-profile `last_run` from the same `list_recent(50)` read (`active_by_profile()` and `last_by_profile()` in `runs.py`), and `criteria` text from `profile.requirements` (positions, work mode, locations, minimum salary; empty ones omitted) |
| `src/jobfinder/web/templates/profiles.html` | criteria, last run (Madrid date, chip, matched, link; "No runs yet"), `.card-actions` row (Run now or View run, Activate/Deactivate, Delete outlined `danger-outline`), re-open toggle as a secondary line |
| `src/jobfinder/web/templates/settings.html`, `_checks.html` | `.form-row` (email + Save on one row ≥ 48rem); tinted `.check-result` with `.check-ok` / `.check-bad` keeping the symbol and text |
| `src/jobfinder/web/static/app.css` | `.form-row`, `.check-result`, `.danger-outline`; `.dossier a { display: inline; padding: 0.9rem 0.75rem }` replacing `min-height` on the inline-flex |
| `tests/unit/test_profiles_page.py`, `tests/ui/test_profile_pages.py` | criteria/last run/"No runs yet", actions row at 1280 and stacked at 360, settings row, check tint, source-link box ≥ 44 px without a tall gap (AC23–AC27, AC29) |

## Risks

| Risk | Mitigation |
|---|---|
| `tzdata` missing in the slim image breaks every page that shows a time | Dependency added in PR 1; a unit test fails if `Europe/Madrid` cannot load; a CI step runs in the built image (the web container has no `JOBFINDER_ENVIRONMENT=dev` and no Firestore, so `/runs` and Settings answer 401 or a storage error there and cannot show a time) and asserts that 2026-07-09 14:14 UTC converts to 16:14 |
| Splitting the run page loses the final state (run ends between load and first poll) | The status fragment sends `HX-Trigger: run-finished` on the first response that shows a non-active run; AC17 test covers a run that finishes before the first poll |
| htmx swap of the vacancy region resets an open disclosure | The list is swapped only on `run-finished`; AC16 UI test opens a `<details>`, forces a poll, asserts it stays open |
| A chip colour fails contrast in a state no UI test renders | `tests/unit/test_chip_contrast.py` checks all five kinds from `app.css`; axe covers the rendered ones |
| Layout breaks at 360 px (long titles, 4 numbers per row, table duplicates) | Compact list is a separate block; UI tests at 360/768/1280 with no-scroll and axe on every state |
| Existing tests assert `.badge`, "UTC", `Counts`, `Not opened` headings | Updated in the PR that changes the markup, listed per PR above |
| Re-filter wording derived from `fields.salary` mislabels a skip | Spec confirmed the invariant; test covers both paths and fails if a hard-filter skip has no own salary |
| A 5th "last run" edge: older than the 50 most recent | Accepted in the spec; shows "No runs yet" |

## Proof

Per PR: `scripts/build.sh`, `scripts/lint.sh`, `scripts/test.sh` pasted in the PR body; `scripts/audit.sh` in PR 1 (new dependency); before/after screenshots at 360 and 1280 px with synthetic data; the verifier subagent's verdict quoted.

| Acceptance criterion | Evidence |
|---|---|
| AC1, AC2 | `tests/unit/test_localtime.py` (winter and summer; grep-style test that no view formats UTC) |
| AC3, AC4 | `tests/unit/test_chips.py`, `tests/unit/test_pages.py`; contrast ≥ 4.5:1 of every chip kind: `tests/unit/test_chip_contrast.py` |
| AC1 (in the image) | the new `ci.yml` step: 2026-07-09 14:14 UTC → 16:14 Madrid in `jobfinder:ci` |
| AC5, AC7, AC8, AC13 | `tests/unit/test_run_page.py` |
| AC6, AC12, AC14, AC15, AC28 | `tests/ui/test_run_pages.py` (viewport sizes, print media, element boxes) |
| AC9–AC11, AC19 | `tests/unit/test_run_page.py` + `test_web_runs.py` |
| AC16, AC17, AC18 | unit (headers, attributes) + UI (open `details` survives a poll) |
| AC20–AC22 | `tests/unit/test_run_page.py`, `tests/unit/test_web_runs.py`, `tests/ui/test_run_pages.py` |
| AC23–AC27 | `tests/unit/test_profiles_page.py`, `tests/ui/test_profile_pages.py` |
| AC29 | existing no-scroll and axe tests extended to every new state |
| AC30 | UI test with JavaScript disabled |
| AC31 | route test reading the URLs and captured request log |

Docs touched: `docs/requirements/use-cases.md` UC-10 ("Built in #95" line), `docs/changes/95-ux-polish/plan.md` kept in step; no ADR change.

## Divergence log

- **PR 2, counts outside the polled region.** The "All counts" `<details>` sits between the status part and the vacancy part, in the page only; `_run_counts.html` holds the `<dl id="run-counts">`. The status response carries the same `<dl>` with `hx-swap-oob="true"`, so a poll updates the numbers but never collapses a disclosure the owner opened on a phone. New files: `_run_counts.html`; `_run_status.html` no longer holds the counts.
- **PR 2, re-filter wording.** A `salary` skip is the re-filter when the vacancy has no own salary, and a vacancy with no stored `fields` counts as having none (a hard skip always has fields). This is the spec's rule plus the `fields is None` case, which the existing test fixture uses.
- **PR 2, tab labels.** Tab links use a smaller font and tighter padding below 48rem so three tabs with counts fit the 360 px column (a UI test checks it).
- **PR 2, tests.** Unit tests of the new view and fragments are in the new `tests/unit/test_run_page.py` (not `test_run_view.py` / `test_run_routes.py`) and in the updated `tests/unit/test_web_runs.py`; the UI states gain `run-start-error`, so AC29 covers it.
- **PR 2, buttons.** *Download PDF* is the filled primary button of the card, *Open on LinkedIn* the outlined one. Not opened rows are compact rows without actions.
- **PR 2, review fix: the poll reads the run alone.** `/runs/{id}/status` no longer goes through `_found`/`_view`, which also read the vacancies, dossiers and resumes of the run on every 3 s poll. `run_view.py` has `StatusView` (what the status part and the counts need) built by `status_view(run)`; `RunView` extends it. A unit test makes `by_run` of the three repositories fail and polls the route; a UI test ends a run (completed in the store, one matched vacancy added) while the page is open and asserts the card appears after the next poll with exactly one request to `/runs/{id}/vacancies?tab=matched` and no further status polls.
- **PR 3, where the code is.** Run rows are built by `run_row()` in `run_view.py` (not inline in `runs.py`); tests are in `tests/unit/test_run_page.py`, `tests/unit/test_web_runs.py` (list test updated) and `tests/ui/test_run_pages.py`. The Running block shows the chip, the start time and a "View progress" link; no progress text (resolved in the spec: not built). PR 3 is stacked on PR 2's branch because both append to `app.css` and `runs.py`.
- **PR 4, helpers.** `profiles_page` reads `list_recent(50)` once and derives both the active run and the last run of each profile with `active_by_profile()` and `last_by_profile()` in `runs.py` (the old `active_runs()` stays for its other callers); the card's criteria come from `criteria()` in `profiles.py`. `CheckView` gains a `tone` (ok, bad, neutral) for the tint.
- **PR 4, Source link.** `.dossier a` is an inline link with vertical padding (about 48 px target), not `inline-block`: an inline-block would have made the line itself 48 px high, which is the gap the finding is about. The test asserts every fact is a whole number of 24 px text lines high.
- **PR 4, card layout.** The "re-open seen vacancies" toggle and the "no position" hint sit under the action row; the row itself holds only Run now (or View run), Activate/Deactivate and Delete. The email error moved under the form row so Save stays aligned with the field.
