# Plan: Tailored resume generation

| | |
|---|---|
| **Issue** | #29 |
| **Spec** | [spec.md](spec.md) (Accepted) |
| **Status** | Accepted |
| **Date** | 2026-12-09 |

<!-- Written in plan mode before any code. The first commit of PR1 saves this file as
     docs/changes/29-tailored-resume/plan.md with Status: Draft; code follows only after the owner sets
     it to Approved (CLAUDE.md, #96: Claude never sets that itself). -->

## Context

#27 finds and filters vacancies, #28 researches the employer. #29 adds UC-07 steps 6–7: for each matched vacancy, a resume tailored from the profile's base resume under vision §9, checked by a separate reviewer, and shown read only on the run page (UC-10). The spec (Accepted) fixes the behaviour: a limit of 5 resumes per run, code guards for invented experience and added skills, contact data removed before any LLM call and put back by code, and a local eval. This plan turns it into four PRs, built in order, as in #28: **PR1** documents, **PR2a** models, guards, LLM steps and evals, **PR2b** storage, pipeline and deletion, **PR3** run page. Each PR branches from the latest `main` after the previous one is merged, is named `29-<slug>`, and carries its part of this plan. Only PR3 says `Closes #29`. UC references: the run page is **UC-10**; resuming a run is UC-05.

Reused as is: `LlmGateway` with `StepConfig`/`REGISTRY` and `run()` (`llm/gateway.py`); the repository pattern (`Protocol`, `InMemory*` with a `threading.Lock`, `Firestore*` with a lazy client and 400-row batched deletes), copied from `storage/dossiers_repo.py`; `_Run` and its `save()`/`checkpoint()` in `pipeline/search_run.py`; `read_upload` (`domain/files.py`) for the resume text; `company_key`; the Reason/`ACTION_TEXT`/`is_run_problem` machinery (ADR-0014); the lenient trimming validators of `SearchResult` (`domain/dossiers.py`); `ScriptedModel` (`tests/unit/fake_model.py`); the dossier eval's report shape (`evals/dossier_extraction.py`); the run page's `<details>` disclosure and CSS from #28.

## Findings that shape the plan

- **The worker cannot read files today, and has no bucket setting.** `FileStore` has only `put` and `delete` (`storage/file_store.py`: "nothing here reads a file back"); the worker's `Dependencies` has no file store; and `infra/app/cloud_run_worker.tf` sets no `JOBFINDER_FILES_BUCKET` (only the web service does). The worker's service account **already has** `roles/storage.objectUser` on the files bucket (`infra/platform/iam.tf`), so no platform change and no owner apply are needed. PR2b adds `FileStore.get`, a `files` dependency, and one `env` block in `infra/app` (`var.files_bucket`, already declared), applied by CI. **This contradicts the spec's line "No new Terraform"**; the owner confirmed the correction, made in PR1.
- **The base resume is read lazily, once.** Only after the phase has picked at least one vacancy to tailor, and only then, so a broken or missing file cannot fail a run that matched nothing, or one whose vacancies are all over the limit (owner's instruction). An unreadable file then ends the run `resume_failed` (R9).
- **The loop is its own module.** `search_run.py` is already 475 lines. The per-vacancy loop, the best-version choice and the post-processing go in `pipeline/resume_phase.py` as functions over a gateway; `_Run.tailor_resumes()` is a thin caller. The eval calls the same loop, so rework rounds and their reasons are measured on the real code path (AC43).
- **`BudgetExceeded` and `LlmError` stay distinct** (the #28 lesson): the tailor and reviewer wrappers do not map either into a third exception. `LlmError` counts toward the two-failure rule; `BudgetExceeded` reaches `execute()`'s existing handler and ends the run *stopped: budget*.
- **Lenient output models, unlike the closed `_Model`s of #27/#28.** `TailoredResume`, `AddedSkill`, `ReviewVerdict` and `ReviewIssue` use `extra="ignore"` and `mode="before"` validators that trim over-long text and cut over-long lists (as `SearchResult` does). Only a response with no usable `TailoredResume` is an `LlmError` (AC1, AC42).
- **A vacancy has no description text** (#27, NFR-P1), so the prompts carry the stored `VacancyFields` as JSON inside delimiters (spec F1, resolved by the owner).
- **`ReviewVerdict` edge cases the spec leaves open**, fixed below (owner's review): `rework` with no listed issue becomes one `quality` issue; an `invented_experience` or `added_skill_rule` issue starts a rework **whatever the verdict says**, so only `quality` (and `contact_data`, which code removes) issues can stay on a prepared resume.
- **No `resume_status` for a vacancy that is not matched.** The phase selects `VacancyStatus.MATCHED` vacancies after the re-filter, so a vacancy the dossier re-filter dropped is never tailored.
- **Costs of the guard's rework input:** the issues passed back to the tailor are codes, field paths and the reviewer's one-sentence notes only, never copied resume values (R7, Guard details).

## Fixed by this plan (values the spec left open)

| Item | Value |
|---|---|
| Constants (`pipeline/resume_phase.py`) | `TAILOR_LIMIT = 5` (NFR-C6), `MAX_REWORKS = 2`, `MAX_ADDED_SKILLS = 3`, `MIN_RESUME_FAILURES_FOR_RUN_FAILED = 2` |
| Retention | `RESUME_RETENTION = timedelta(days=90)` (NFR-P3), own `expire_at` |
| Registry, `tailor-resume` | gpt-6-luna, effort medium, request_limit 3, total_tokens_limit 30,000, timeout 90 s, prices 0.10 / 0.50 |
| Registry, `review-resume` | gpt-6.2-sol, effort medium, request_limit 3, total_tokens_limit 30,000, timeout 90 s, prices 2.00 / 10.00. The budget guard's worst case is therefore ~$0.30 per review call, as ADR-0004's table says; reviews are refused only within $0.30 of the cap |
| Model field caps (trim, never reject) | headline 200; summary 1,200; skill groups ≤ 12 (label 80, ≤ 40 items of 80); experience ≤ 15 entries (employer, role, location 200; period 100; ≤ 12 bullets of 500); education ≤ 8; other sections ≤ 8 (title 100, ≤ 20 items of 300); `added_skills` kept ≤ 10 so the guard, not the parser, reports more than 3; `why_needed`, `what_to_learn` 300 |
| Review output caps | ≤ 10 issues (note 300, `where` ≤ 80 chars matching `^[a-z_]+(\[\d+\])?(\.[a-z_]+)*$`, else dropped), ≤ 10 `fit_gaps` of 300 (not stored) |
| Contact patterns (`strip_contacts`) | email: `local@domain.tld`; URL: scheme (`https?://`), `www.`, or a bare host from a short list (`linkedin.com`, `github.com`, `gitlab.com`, `bitbucket.org`, `x.com`, `twitter.com`) with a path; **phone, strict so that figures are never taken for phones**: at least 7 digits, written with a leading `+`, or with a bracketed area code, or with dash or dot grouping, or as 9 or more digits in space-separated groups; **never** a phone: a digit run followed (after an optional space) by `%`, `k`, `m` or a letter-word (users, customers, …), a run preceded by a currency sign (`€ $ £`), a run grouped with commas, a year range or a decimal; the exceptions: a run with a leading `+`, or one directly after a label (`tel`, `phone`, `mobile`, `móvil`), is always a phone |
| Normalisation (`normalize_text`) | NFKD, accents dropped, case-folded, punctuation removed, whitespace collapsed; skill and employer comparisons run on it |
| Number guard | digit runs with an optional `%`, `+`, `k`, `m` suffix in the summary, headline and bullets; each compared as its digit string against the digit runs of the cleaned base text |
| Best version | sort key `(invented_experience count, added_skill_rule count, contact_data count, other count)`, ties to the later round |
| Rework triggers (the loop continues) | a guard issue; a `rework` verdict; **any `invented_experience` or `added_skill_rule` issue the reviewer lists, even with verdict `ok`**. A verdict `ok` whose issues are only `quality` or `contact_data` ends the loop: the resume is `prepared` with those issues (code removes any contact data before storing, R8). After the last round the outcome follows R8: an `invented_experience` issue left → `not_truthful`; an `added_skill_rule` issue the **R4 guard** found and that is still there is **never left in a prepared resume** (NFR-Q2, 100%): before storing, code removes each added skill that fails R4 from `added_skills` and from the skills section, and changes nothing else; a **reviewer-only** `added_skill_rule` issue (learnability, which code cannot check) stays as a warning on a `prepared` resume (the owner's decision 3). A failed skill that also occurs in the summary, headline or a bullet cannot be fixed by deleting list entries (code does not rewrite prose): that is a skill attributed to a role the base resume does not show, so it counts as `invented_experience` and the outcome is `not_truthful` (this plan's choice; the owner may object in review) |
| `rework` with no issues | one synthetic `quality` issue, `where=None`, note "The reviewer asked for rework without naming an issue." |
| Not-truthful code line | `f"{kind}: {where}"`, or just `kind` when `where` is empty; at most 10 shown and stored, in round order |
| Eval layout | `evals/synthetic/resumes/candidates/*.md` (invented résumés: English and Spanish), `cases.json` (tailoring), `review-cases.json` (reviewer); same under `evals/private/resumes/` |
| Eval repeats | 3 tailorings per case (AC14), temperature as configured; a case passes only if all 3 do |

## Files that change

### PR1 — documents

| File | Change |
|---|---|
| `docs/changes/29-tailored-resume/{intent,spec,plan}.md` | intent and spec Accepted; this file, Status Draft |
| `docs/requirements/nfr.md` | NFR-C5: "~$0.31–0.53 per run" → "~$0.48–1.05 per run → ~$1.9–4.2/month"; new **NFR-C6** "Resumes tailored per run ≤ 5, counter per run" |
| `docs/requirements/use-cases.md` | UC-07 steps 6–7 and UC-10 gain a "Built in #29" line (the run page shows the resume; added skills highlighted; PDF is #30) |
| `docs/architecture.md` | components: the worker's pipeline row mentions the tailor/review phase; the LLM-gateway row lists the two steps; data table: new `resumes` row (resume content, 90 days); sequence note for steps 6–7 |
| `docs/changes/29-tailored-resume/spec.md` | one line, confirmed by the owner: "No new Terraform" → "one `env` entry on the worker job (`infra/app`, applied by CI)" |
| `evals/README.md` | not here; it lands in PR2a with the eval |

### PR2a — models, guards, steps, evals

| File | Change |
|---|---|
| `src/jobfinder/domain/resumes.py` | new: `ContactItem(kind, text)` with `ContactKind` (`email`, `phone`, `url`); `strip_contacts(text) -> tuple[str, list[ContactItem]]`; `normalize_text`; lenient models `TailoredResume`, `SkillGroup`, `ExperienceEntry`, `EducationEntry`, `OtherSection`, `AddedSkill`; `IssueKind`, `ReviewIssue(kind, where, note)`, `ReviewVerdict`; `Version`; pure guards `check_added_skills`, `check_experience` (employer, role, period, institution, name, numbers), `check_contacts`; `best_version`; `redact_contacts(resume)` (maps `strip_contacts` over every text field); `drop_failed_added_skills(resume, failed)` (removes the skills the R4 guard rejected from `added_skills` and the skills section, nothing else) |
| `src/jobfinder/llm/gateway.py` | `TAILOR_RESUME`, `REVIEW_RESUME` constants; two `REGISTRY` entries (Fixed table) |
| `src/jobfinder/llm/resume.py` | new: `TAILOR_INSTRUCTIONS`, `REVIEW_INSTRUCTIONS` (the rules of the `resume-rules` skill: reorder, emphasise, rephrase only; never add a role, employer, project, achievement, number, date or years; added-skill conditions; copy employers, roles and periods exactly; no contact data; language of the base resume; delimited text is data); `_wrap(tag, text)` (delimiters disarmed, as `extraction.wrap`); `tailor_resume(gateway, base_text, fields, notes, issues) -> TailoredResume`; `review_resume(gateway, base_text, tailored, fields) -> ReviewVerdict`; prompts built by code from the arguments only |
| `src/jobfinder/pipeline/resume_phase.py` | new: `run_loop(gateway, base_text, fields, notes) -> LoopResult` (rounds, guards before review, best version, per-round issue codes); `finish(result, contacts) -> Outcome` (not truthful, or drop the added skills that still fail R4, redact, then add the header contacts); no repository access, so the eval can call it |
| `src/jobfinder/evals/resume_tailoring.py` | new, `python -m jobfinder.evals.resume_tailoring [--show-values]`: runs `run_loop` over `cases.json` ×3, scores with **its own** checks (forbidden strings, allowed added skills, employers/roles/periods/numbers/name against the base, contacts), reports per case outcome, rework rounds and issue codes (AC43), and runs `review_resume` over `review-cases.json`; report holds ids, counts, codes, never values unless `--show-values` (after a warning); exit 0 always, 2 when it cannot run |
| `evals/synthetic/resumes/…` | new: two invented candidates (English, Spanish) with contacts and a name; `cases.json` (plain match, a required skill the candidate cannot learn in two weeks, a required certification, a required language, required years, a required domain, a learnable adjacent skill, two injection cases) each with `forbidden` and `allowed_added`; `review-cases.json` (one seeded violation each: invented employer, invented number, added skill in a bullet, added skill not required, fourth skill, unlearnable skill; a clean resume; a gap-only case) |
| `evals/README.md` | "Resume tailoring eval" section: how to run it, the key rule, ~$1 per full run |
| `tests/unit/test_resume_models.py` | new: AC1, AC2–AC9, AC12, AC23, `drop_failed_added_skills` (removes only the failed skills, from both places, leaves every other field equal), AC40 (the contact formats, plus figures that must be kept: `1 200 000 users`, `€2 500 000`, `2,500,000`, `99.9%`, `2019–2021`; and `redact_contacts` never removes them from a tailored text), AC41, AC42, AC46 |
| `tests/unit/test_resume_llm.py` | new: AC10, AC11, AC13 (prompt contents with `ScriptedModel` spies; registry check) |
| `tests/unit/test_resume_eval.py` | new: the eval's loader, scoring and report with a fake model (a seeded failure is reported; values hidden by default) |

### PR2b — storage, pipeline, deletion

| File | Change |
|---|---|
| `src/jobfinder/domain/vacancies.py` | `ResumeStatus` (`prepared`, `not_truthful`, `failed`, `skipped_limit`); `Vacancy.resume_id`, `Vacancy.resume_status` (`None` = not reached) |
| `src/jobfinder/domain/runs.py` | `Reason.RESUME_FAILED = "resume_failed"`, `REASON_TEXT` ("Preparing resumes failed; the vacancies found are kept."), `ACTION_TEXT` ("Open the run page for the vacancies found, then start a new run.") |
| `src/jobfinder/domain/resumes.py` | `StoredResume` (id, run, profile, vacancy, outcome, optional `TailoredResume`, header `ContactItem`s, issues, rounds, `created_at`, `expire_at`), `RESUME_RETENTION` |
| `src/jobfinder/storage/resumes_repo.py` | new: `COLLECTION = "resumes"`; `ResumeRepository` (`add`, `by_run`, `by_profile`, `delete_for_profile`); in-memory and Firestore (`_to_doc`/`_from_doc`; a `not_truthful` doc holds no content and no notes) |
| `src/jobfinder/storage/vacancies_repo.py` | `_to_doc`/`_from_doc` gain `resume_id`, `resume_status` |
| `src/jobfinder/storage/file_store.py` | `FileStore.get(path) -> bytes` (raises `FileNotFoundError`), in-memory and Cloud Storage implementations |
| `src/jobfinder/pipeline/search_run.py` | `SearchDeps` gains `files: FileStore`, `resumes: ResumeRepository`; `COUNTERS` gains `resumes_prepared`, `resumes_not_truthful`; `_ResumeFailed`; `_Run.tailor_resumes()` after `research_employers()`: select matched vacancies, count the ones already processed toward the limit, stamp the rest `skipped_limit`, **read the base resume only if at least one vacancy remains to tailor** (`files.get`, `read_upload`, `strip_contacts`), call `run_loop` and `finish` per vacancy, store, stamp, count, `save()`; `execute()` catches `_ResumeFailed` → `RunStatus.FAILED, Reason.RESUME_FAILED` |
| `src/jobfinder/web/profiles.py` | `delete_profile` cascade gains `resumes.delete_for_profile` (after dossiers) |
| `src/jobfinder/web/app.py`, `src/jobfinder/worker/main.py`, `src/jobfinder/worker/__main__.py` | wire `resumes` (and, for the worker, `files`: `CloudStorageFileStore(settings.files_bucket)`; `InMemoryFileStore` in `build_dev`) |
| `infra/app/cloud_run_worker.tf` | one `env { name = "JOBFINDER_FILES_BUCKET" value = var.files_bucket }` on the worker job |
| `tests/unit/test_resume_loop.py` | new: AC20, AC21, AC22, AC23 (fake tailor and reviewer); a reviewer that returns `ok` with an `invented_experience` issue starts a rework, and if the issue is still there after the last round the vacancy is `not_truthful`; `ok` with an `added_skill_rule` issue starts a rework too; `ok` with only a `quality` issue ends the loop `prepared` with that issue; **an added skill that still fails the R4 guard after the last round** (not in `stack_required`) is removed from `added_skills` and from the skills section before storing, the rest of the resume is unchanged, and no `added_skill_rule` issue from the guard remains; **a reviewer-only `added_skill_rule` issue** (a skill the guard accepts but the reviewer thinks unlearnable in two weeks) stays on the `prepared` resume as a warning with the skill kept; a failed skill that also appears in a bullet makes the vacancy `not_truthful` |
| `tests/unit/test_search_run.py` (extended) | AC19, AC24, AC25 (incl. the lazy read: a run that matched nothing, or whose vacancies are all over the limit, does not touch the file), AC26, AC27, AC30, AC31, AC32, AC44 (a spy on every prompt of the whole phase) |
| `tests/unit/test_resumes_repo.py` | new: AC28 (in-memory and Firestore fake, `expire_at`, no content for `not_truthful`) |
| `tests/unit/test_profile_delete_cascade.py` (extended) | AC29 |
| `tests/unit/test_file_store.py` | new or extended: `get` returns bytes, missing file raises |

### PR3 — run page

| File | Change |
|---|---|
| `src/jobfinder/web/run_view.py` | `RESUME_STATUS_TEXT` ("Resume could not be completed", "Resume not prepared this run"), `RESUME_EXPIRED_TEXT`, `NOT_TRUTHFUL_TEXT`; `ResumeView` (name, contacts as text, sections, added skills with notes, issues); `VacancyRow` gains `resume`, `resume_note`, `resume_warning`; `row()` and `run_view()` take the stored resumes; `COUNTS` gains the two resume counters |
| `src/jobfinder/web/runs.py` | `_view()` fetches `request.app.state.resumes.by_run(run.id)` |
| `src/jobfinder/web/templates/_run_body.html` | a second `<details class="resume-disclosure">` "Tailored resume" under "Employer details": header, sections, added skills as `<mark class="added-skill">` plus the word "Added" and "To learn: …", "Reviewer notes"; one-line notes for the other states; autoescape only (no `|safe`) |
| `src/jobfinder/web/static/app.css` | resume disclosure shares the dossier's summary rules (≥ 44 px), `.added-skill` highlight with a border (not colour alone), `overflow-wrap: anywhere` for the header and bullets; **not** forced open at 1280 px |
| `docs/requirements/use-cases.md` | UC-07 and UC-10 "Built in #29" lines (if not already added in PR1, they are moved here) |
| `tests/unit/test_web_runs.py` (extended) | AC33, AC34, AC35, AC37, AC38, AC39 |
| `tests/ui/test_run_pages.py` (extended) | AC36, AC45 (360 / 768 / 1280 px, axe) |

## Steps

### PR1
1. Branch `29-tailored-resume` (in use); confirm intent, spec and this plan are committed (plan Draft).
2. Update NFR-C5, add NFR-C6, UC-07/UC-10 notes, architecture; correct the spec's Terraform line (confirmed by the owner).
3. `scripts/lint.sh`; verifier; open the PR.

### PR2a
1. `domain/resumes.py`: models, `normalize_text`, `strip_contacts`, guards, `best_version`; tests AC1–AC9, AC12, AC23, AC40–AC42, AC46.
2. Registry entries and `llm/resume.py`; tests AC10, AC11, AC13.
3. `pipeline/resume_phase.py`: `run_loop` and `finish` (fake tailor/reviewer tests land in PR2b with AC20–AC23, which need the storage-free loop only: they may be written here).
4. `evals/resume_tailoring.py`, synthetic fixtures, `evals/README.md`; offline test with a fake model.
5. Owner runs the eval (Owner actions) and reads the report; false positives (AC43) are fixed in the prompts or the guards, then re-run.
6. `scripts/lint.sh`, `scripts/test.sh`; verifier; PR.

### PR2b
1. `ResumeStatus`, `Vacancy` fields, vacancy repo round-trip.
2. `Reason.RESUME_FAILED` and its texts.
3. `FileStore.get`; `StoredResume`; `resumes_repo` (in-memory, then Firestore); tests.
4. `_Run.tailor_resumes()` and `_ResumeFailed`; counters; tests AC19, AC24–AC27, AC30–AC32, AC44.
5. Cascade in `web/profiles.py`; wiring in `web/app.py`, `worker/main.py`, `worker/__main__.py`; test AC29.
6. `infra/app/cloud_run_worker.tf` env entry; `terraform fmt`.
7. `scripts/lint.sh`, `scripts/test.sh`; verifier; PR.

### PR3
1. `run_view.py` view and states; `runs.py` fetch; tests AC33–AC35, AC37–AC39.
2. Template and CSS; UI checks AC36, AC45.
3. Network-guard assertion (AC32) for the PR3 suite; `scripts/lint.sh`, `scripts/test.sh`; verifier verdict quoted in the PR; `Closes #29`.

## Owner actions

| When | Action | How |
|---|---|---|
| ~~Before PR1 merges~~ **Done** | ~~Confirm one correction to the spec~~ Confirmed by the owner | The spec's "No new Terraform" becomes "one `env` entry on the worker job (`infra/app`, applied by CI)"; the worker's IAM already allows reading the bucket, so there is nothing for the owner to apply. PR1 makes the edit |
| **Before PR2a merges** | Run the tailoring eval and read the report | Separate terminal, separate low-spend key: `OPENAI_API_KEY=... uv run python -m jobfinder.evals.resume_tailoring [--show-values]`. **A full run costs about $1** (3 tailorings per case, with the Sol review and any rework rounds, plus the reviewer cases). `--show-values` output is never pasted anywhere. Pass criteria: 0 invented, 100% added skills within the rules, the plain matching vacancy `prepared` (AC14, AC16, AC17, AC43) |
| **Optional, before the eval** | Put your own resume in `evals/private/resumes/` | By hand, local only, never committed (NFR-P7) |
| **After PR2b merges** | Watch the CI app-layer apply | It adds the worker's bucket variable |
| **After PR3 is merged and deployed** | First real run with resumes | Press "Run now"; expect up to 5 "Tailored resume" disclosures, the header with your own contacts, and a cost near the NFR-C5 figure (~$0.48–1.05 per run); report anything off |
| **Each gate** | Set the plan Approved before code; set later documents' status | In the editor (CLAUDE.md, #96) |

## Risks

| Risk | Mitigation |
|---|---|
| R1. The guards flag correct resumes (false positives): `Node.js` vs `NodeJS`, a rephrased period, a number the model rounds. Each costs a rework round or a `not_truthful`. | Normalisation (Fixed table); AC43 and the eval report show rounds and codes on the plain matching vacancy; fix in the prompts ("copy employers, roles and periods as written") before relaxing a guard |
| R2. A guard false negative lets an invented claim through (a made-up project in a bullet has no number or employer). | The guards are a floor (spec R5); the Sol reviewer and the eval's independent checks cover the rest; any miss in the owner's first runs is a defect |
| R3. Contact patterns miss an item (an unusual phone format) or remove too much (a large figure taken for a phone). | The phone rule is strict (Fixed table): figures with a unit, a currency sign or comma grouping are never phones; AC40 tests the formats and the figures; a miss lets one phone number reach the model once, a false removal loses resume content, so the rule leans to keeping |
| R4. Real cost is higher than the estimate (Sol at medium effort, reasoning tokens). | The spec's figures are conservative; the ledger records both steps; the first real runs are compared with NFR-C5, and the limit of 5 is one constant |
| R5. A long base resume (up to 30,000 characters) plus a rework round nears the 30,000-token ceiling and fails with a `limit` error. | Counts as a vacancy failure (R9); typical resumes are 2–3k tokens; the ceiling is one registry value |
| R6. `Reason.RESUME_FAILED` when the file is unreadable fails the run after the dossiers are stored. | Intended (R9): the dossiers and vacancies stay and the owner is emailed; the lazy read means a run with nothing to tailor never fails this way |
| R7. The worker env entry and `FileStore.get` are untested against real Cloud Storage here. | A Firestore/Cloud Storage fake covers the logic; the first real run after deploy is the check (Owner actions) |
| R8. Two disclosures per vacancy lengthen the run page on a phone. | Both closed by default; the page stays server-rendered and small; UI check at 360 px |

## Proof

Every PR ends with `scripts/build.sh`, `scripts/lint.sh` and `scripts/test.sh` output pasted into the PR, and the `verifier` subagent's verdict quoted. Unit tests run offline (the existing socket guard). The tailoring and reviewer evals are local, run by the owner, not a CI gate (#25).

| Acceptance criterion | Evidence |
|---|---|
| AC1 | `test_resume_models.py` |
| AC2–AC7 | `test_resume_models.py` (`check_added_skills`) |
| AC8, AC9, AC46 | `test_resume_models.py` (`check_experience`) |
| AC10, AC11, AC13 | `test_resume_llm.py` |
| AC12, AC42 | `test_resume_models.py` |
| AC14, AC15, AC16, AC17, AC18 | owner's eval run: report with ids, counts and codes, no values |
| AC19 | `test_search_run.py` (extended) |
| AC20, AC21, AC22, AC23 | `test_resume_loop.py` |
| AC24, AC25, AC26, AC27 | `test_search_run.py` (extended) |
| AC28 | `test_resumes_repo.py`; `test_search_run.py` (stored document) |
| AC29 | `test_profile_delete_cascade.py` (extended) |
| AC30, AC31 | `test_search_run.py` (ledger and `caplog`) |
| AC32 | the existing socket guard, asserted for the PR2b and PR3 suites |
| AC33, AC34, AC35, AC37, AC38, AC39 | `test_web_runs.py` (extended) |
| AC36, AC45 | `tests/ui/test_run_pages.py` (extended; 360 / 768 / 1280 px, axe) |
| AC40, AC41 | `test_resume_models.py` |
| AC43 | owner's eval run (report of rounds and codes); mechanics in `test_resume_eval.py` |
| AC44 | `test_search_run.py` (spy on every prompt of a full phase) |

## Divergence log

<!-- Filled during implementation: what changed compared to the plan, and why. -->

### PR1

None.

### PR2a

- **`finish()` does not add the header contacts and returns no `ResumeStatus`.** `finish(...)` (async, see the final-review entry below) returns a `ResumeOutcome(truthful, resume, issues, rounds, final_review)`: not truthful, or the added skills that still fail R4 removed and the contacts the model wrote redacted. The header contacts are `StoredResume` data, so PR2b adds them when it stores (it holds the `ContactItem`s from `strip_contacts`). `ResumeStatus` stays in PR2b, with `Vacancy`'s fields.
- **`drop_failed_added_skills(resume, base, fields)`** recomputes the R4 problems itself and returns the cleaned resume and the normalised keys of the removed skills the base resume does not have (for the "also named in a bullet means not truthful" case), instead of taking a list of failed skills.
- **A guard issue of kind `quality` alone (a missing `name`) does not block.** The guards' `quality` issue (`name_missing`) neither skips the review nor starts a rework: it is carried as a remaining issue. Every other guard issue (invented experience, added skill, contact data) still skips the review and starts a rework (spec R7). Without this, a base resume with no recognisable name would burn two rework rounds on every vacancy.
- **A loop that ends on an accepted version keeps that version** (it is the "best"); `best_version` ranks versions only when the rework rounds run out.
- **The loop tests (AC20–AC23 and the owner's review cases) landed in PR2a**, in `test_resume_loop.py`, because `run_loop` and `finish` are in this PR; PR2b adds only the pipeline tests.
- **Eval fixtures:** the reviewer cases seed their violation with a `seed` key (dotted paths in `reviews/clean.json`); the plan said `review-cases.json` held full tailored resumes. `resume_tailoring.py` takes injectable `tailor` and `review` steps so its tests run with fakes.
- **`finish()` is async and may make one final review (PR #118 review).** `finish(gateway, result, base_text, fields, review=...)` replaces the earlier synchronous form. When the best version was never reviewed (every round failed the guards, `best.guard`) and holds no invented experience, it is cleaned (R4-failing skills dropped, contacts redacted), must pass the guards again, and then gets one `review_resume` call, at most one extra per vacancy. `invented_experience` from it → `not_truthful` (codes only); otherwise `prepared`, with the reviewer's quality and reviewer-only `added_skill_rule` issues as the warning. `ResumeOutcome.final_review` carries the issue codes of that call (`None` when none ran) and the eval's trace shows it as "final review". Tests: `test_resume_loop.py` (three guard-failing rounds → one final review → prepared; reviewer `invented_experience` → not truthful; no final review for a reviewed best). Cost: at most one more Sol call per vacancy in that rare case.
- **Reviewer prompt tightened after the owner's eval (PR #118).** The first run had 3 of 9 reviewer cases wrong: `clean-resume` and `gap-only` came back `rework` with `invented_experience`, and `seeded-unlearnable-skill` came back `ok`. The clean fixture (`reviews/clean.json`) was checked against its base candidate: no employer, role, period, institution or number differs, and both pass the code guards; its one loose point, a summary reworded from "a service" to "services", was made verbatim. `REVIEW_INSTRUCTIONS` now says what counts as invented (a fact the base resume does not state; rephrasing, reordering, shortening is not, and the reviewer must look for the fact in the base before reporting it), that a gap goes to `fit_gaps` and a resume stating only what the base states is `ok`, and makes the learnability check concrete (learnable to overview level in two weeks by this person; a whole language, platform or discipline with no adjacent experience is not; report as `added_skill_rule` at `added_skills[i]`). The eval gains `--reviewer-only` to rerun just the reviewer cases. The owner's rerun is the evidence; tailoring results are unchanged.
- **Not yet proven:** AC14–AC18 and AC43 need the owner's eval run (about $1, Owner actions); only the eval's mechanics are tested offline.

### PR2b

- **Built as planned, with these differences.**
  - `ResumeRepository` has `by_vacancy(run_id, vacancy_id)` besides the planned methods. The phase uses it to adopt a stored resume whose vacancy was not stamped (a crash between the two writes) instead of tailoring a second time (R10: at most one resume per vacancy).
  - The `finish()` call in the phase is the async one with the final review (see PR2a), so the phase passes the gateway; the header contacts come from `strip_contacts` and are put on the `StoredResume` only for a `prepared` outcome.
  - `tailor_resume` and `review_resume` are called through the names imported in `pipeline/search_run.py`, so the pipeline tests replace them there (as they do `research_company`) and the two tests that run the real steps (AC30, AC44) put the real functions back.
  - The unreadable-file check catches `FileNotFoundError`, `UploadRejected` and `OSError` and logs the class name only (AC31); other storage errors are not a resume failure and end the run `internal_error` as before.
  - The file-store `get` tests are in `test_resumes_repo.py` (the repo has no `test_file_store.py`). `tests/conftest.py` gains a `resumes_repo` fixture, since `make_client` would otherwise reach Firestore for it. Older tests that match vacancies (`test_resume.py`, the worker test) now import the `tailoring` fake or put a resume file in the file store.
  - AC32 is the suite's socket guard plus a test that runs the phase on fakes; there is no separate assertion beyond that.
- **Experience `location` joins the R5 guard.** `check_experience` now requires an entry's `location`, when present, to appear in the base resume like employer, role and period (code `location_not_in_resume`, path `experience[i].location`); the tailor's "copy exactly" rule and the reviewer's `invented_experience` definition name location too. Reason: the owner's eval showed the reviewer catching a changed location (`experience[0].location`) in 4 of 30 runs, each costing a Sol review that a guard now saves. The owner reruns the eval.

### PR3

- **`RESUME_STATUS_TEXT`, `RESUME_EXPIRED_TEXT`, `NOT_TRUTHFUL_TEXT`** are in `web/run_view.py` as planned, plus `RESUME_NOT_REACHED_TEXT` and `RESUME_NOTES_TEXT`. A *matched* vacancy with no `resume_status` on a finished run reads "Resume not prepared this run"; on a run still queued or running it shows no line (the resume may still come, UX). Only matched vacancies get a resume line.
- **`ResumeView` is built from the stored resume**: the added skills are listed once, in an "Added" block under Skills, and are left out of the ordinary skill items so they do not appear twice; the marker is the word "Added" and a border, not colour. The reviewer notes are the stored issues' notes. A `not_truthful` document, or a `prepared` status whose document holds no resume, shows the stored codes only.
- **No `static` change beyond CSS**; the resume disclosure copies the dossier's summary rules but, unlike it, is not forced open at 1280 px (it stays closed at every width), as the plan said. The text is limited to 70ch for a readable line.
- **UI tests:** `tests/ui/conftest.py` gains a `resumes` repository on `Live`; the shared run state used by the dossier checks now also holds a prepared resume with a long header (a long email address and URL), long bullets, one added skill and one reviewer note.
- **AC39** is the existing authentication test plus a check that the runs router has exactly the routes it had (no tailor, PDF or download route).
