# Plan: Profile setting — remember already-seen vacancies

| | |
|---|---|
| **Issue** | #114 |
| **Spec** | [spec.md](spec.md) |
| **Status** | Approved |
| **Date** | 2026-12-07 |

Context: the owner needs to re-run a profile over vacancies it already decided on (first use: try the #28 dossier on real matched vacancies). The spec adds a persistent per-profile setting, **Remember already seen** (default on). One PR, `Closes #114`. After approval the first commit saves this text as `docs/changes/114-remember-seen/plan.md` with Status: Draft; code follows only after the owner sets Approved.

## Files that change

All paths under `apps/jobfinder/` unless noted.

| File | Change |
|---|---|
| `src/jobfinder/domain/profiles.py` | `Profile.remember_seen: bool = True` (R1). |
| `src/jobfinder/domain/runs.py` | `Run.remember_seen: bool = True` (R7). |
| `src/jobfinder/storage/profiles_repo.py` | `set_remember_seen(profile_id, value) -> bool` in the Protocol, the in-memory repo (like `set_active`, `model_copy`) and the Firestore repo (`update`, `NotFound` → False). Documents without the field load as on via the model default. |
| `src/jobfinder/storage/runs_repo.py` | `create_search_run(profile_id, now, *, remember_seen: bool)` (required keyword, no default, so a future caller such as the #31 scheduler must pass the profile's value) in the Protocol and both repos; `_new_run` sets it; Firestore create writes `remember_seen`; `_to_run` reads `data.get("remember_seen", True)`. |
| `src/jobfinder/web/runs.py` | `run_now` passes `profile.remember_seen` to `create_search_run`. `_view` unchanged. |
| `src/jobfinder/web/profiles.py` | `create_profile` takes `remember_seen: str = Form("")` and stores `bool(remember_seen)`; new `POST /profiles/{id}/remember-seen` (form field `value` = `on`/`off`, anything else → 400, unknown profile → 404, 303 to `/profiles`), next to `activate`/`deactivate`, same CSRF/Origin middleware (no new auth code). |
| `src/jobfinder/web/templates/profile_new.html` | Labelled checkbox `remember_seen`, checked by default, with the one-line cost hint (UX). Re-render on error keeps the user's choice (pass it into `_form_page`). |
| `src/jobfinder/web/templates/profiles.html` | Hint "Re-opens already-seen vacancies" when off; form + secondary button: "Re-open seen vacancies" (on) / "Stop re-opening" (off), hidden profile name, min 44 px (reuse `button secondary`, `hint`). |
| `src/jobfinder/web/run_view.py`, `web/templates/_run_body.html` | `RunView.remember_seen`; notice "Already-seen vacancies were opened again (profile setting)" when false (R8). |
| `src/jobfinder/pipeline/search_run.py` | `load_history` (R4, R7): when `self.run.remember_seen` is false, filter `seen` to `v.run_id == self.run.id or v.status == FAILED` before building `known_ids`/`known_titles`. Own-run records and `page_unreadable` stay seen; matched/skipped records of other runs are ignored. `deduplicate`, `again_by_*`, `new_vacancy` unchanged. |
| `docs/requirements/use-cases.md` | UC-03/UC-04 one line each: the setting; UC-07 step 2 "already seen" mention. |
| `docs/changes/114-remember-seen/plan.md` | This plan. |
| `tests/unit/test_web_profiles.py`, `test_runs_repo.py`, `test_search_run.py`, `test_web_runs.py`; `tests/ui/test_profile_pages.py`, `test_run_pages.py` | See Proof. |

No new dependency, route family, ADR or infra change.

## Steps

1. Branch `114-remember-seen` (exists); commit this plan as `plan.md`, Draft; wait for the owner to set Approved.
2. Domain: add the two fields. Test AC1 (load without field → on).
3. Repos: `set_remember_seen`; `create_search_run(..., remember_seen)`; Firestore read/write defaults. Repo tests.
4. Pipeline: the `load_history` filter; tests AC5–AC14, AC17 with the existing fakes in `test_search_run.py` (fake browser, fake model, in-memory repos).
5. Web: create form checkbox, toggle route, `run_now` wiring; route tests AC2–AC4.
6. Templates: Profiles card, run notice; AC15, AC16.
7. UI checks at 360/1280 px with axe (existing Playwright fixtures): AC2, AC15, AC18.
8. Docs touch-ups (use cases); run `scripts/build.sh`, `lint.sh`, `test.sh`; verifier subagent; PR with `Closes #114`.

## Risks

| Risk | Mitigation |
|---|---|
| The history set includes the current run, so a naive "ignore all matched/skipped" would re-open vacancies on resume (duplicate records). | Filter by `run_id`, not by status alone; AC17 covers matched and skipped in a blocked-then-resumed run. |
| Toggle changed between `run_now` reading the profile and the run being created. | Accepted: the value on the run is what the run uses; at worst one run uses the old value. |
| Old run/profile documents lack the field. | Defaults on read (`True`); AC1, AC15. |
| Off setting raises cost per run. | Bounded by NFR-B3 (25 opened) and the ADR-0016 employer limit (20); budget guard unchanged; cost line in spec (~$0.27 worst case). |
| HTML checkbox absent on non-browser post means off. | Intended (spec Design); the form always renders the checkbox. |

## Proof

| Acceptance criterion | Evidence |
|---|---|
| AC1 | `test_web_profiles.py`/domain test: profile document without the field loads with `remember_seen is True` |
| AC2 | route test (form shows checked box; post without it stores off); UI check on the form |
| AC3 | route test: POST on/off flips, card hint appears/disappears, persists on reload |
| AC4 | route tests: no session / foreign Origin rejected, setting unchanged; unknown id 404; bad `value` 400 |
| AC5 | `test_search_run.py`: setting on, three seen kinds not opened, counted |
| AC6 | `test_search_run.py`: setting off, matched and skipped re-opened, not counted as seen |
| AC7 | `test_search_run.py`: off, `page_unreadable` stays seen |
| AC8 | `test_search_run.py`: off, excluded company stored as new skipped record, no page opened |
| AC9 | `test_search_run.py`: off, 30 old cards → 25 opened, 5 *found* `limit` |
| AC10 | `test_search_run.py`: off, duplicate by job id and by company+title in one run opened once |
| AC11 | `test_search_run.py`: run A matched, run B skipped; A's record unchanged |
| AC12 | `test_search_run.py`: off, matched re-opened gets its own dossier status in run B |
| AC13 | `test_search_run.py`: toggle mid-run; run keeps its start value |
| AC14 | `test_search_run.py`: blocked off-run resumed after toggle on still re-opens, line shown |
| AC15 | `test_web_runs.py` (notice present/absent, old run) + UI check |
| AC16 | `test_web_profiles.py`: only the off profile's card has the hint |
| AC17 | `test_search_run.py`: off, blocked after X matched (and after Y skipped), resume → not opened again, one record |
| AC18 | `tests/ui` Playwright + axe at 360 px: no horizontal scroll, targets ≥ 44 px, no violations |

Commands: `scripts/build.sh`, `scripts/lint.sh`, `scripts/test.sh` (output pasted in the PR); `verifier` subagent verdict quoted in the PR.

## Divergence log

- AC17: a resumed run continues with the pages it has not read (`pages_read` is kept), so the card of a vacancy decided in the blocked execution is normally not read again and *Already seen* does not count it. The test checks the part that matters: the vacancy is not opened again and the run holds one record. The own-run filter in `load_history` stays as the guard for any card that is read again.
