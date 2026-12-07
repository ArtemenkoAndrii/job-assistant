# Spec: Profile setting — remember already-seen vacancies

| | |
|---|---|
| **Issue** | #114 |
| **Intent** | [intent.md](intent.md) |
| **Status** | Accepted |
| **Date** | 2026-12-07 |

<!-- Written with the writing-specs skill; policy skills: security-privacy, cost-guard, mobile-first-ux. resume-rules does not apply: nothing here generates, edits or shows resumes, added skills, answers or cover notes. -->

One PR expected, carrying `Closes #114`. Proof tags: **unit** (offline pytest, fakes) or **UI check** (Playwright and axe against the local app).

## Related ADRs

- ADR-0007 Data and file storage — the new field lives on the profile document (`profiles/{id}`) and on the run document; both are small booleans. Deleting a profile already removes both (NFR-P4).
- ADR-0008 User authentication, ADR-0013 Origin check — the new route is a POST behind IAP and the CSRF/Origin check like `activate` and `deactivate`.
- ADR-0011 Browser automation policy, ADR-0015 Code-driven navigation — unchanged: the same search pages and the same per-run limits; only the set of cards that are dropped before opening changes.
- ADR-0016 Employer research limit — unchanged: the employer limit (20) and one dossier per company per run still apply to re-opened matched vacancies.

No ADR is contradicted.

## Requirements

### Functional

| ID | Requirement | Use case |
|---|---|---|
| R1 | **Attribute.** A profile has a boolean **Remember already seen**, default **on**. A profile stored without the field reads as on. | UC-03, UC-04 |
| R2 | **Set it.** The owner can set it when creating a profile (a checkbox, checked by default) and change it on an existing profile at any time, including while a run of that profile is active. The value persists until changed. | UC-03, UC-04 |
| R3 | **On = today's rule.** With it on, a run drops a card the profile already decided on (#27 R5: *matched*, *skipped by filter*, *failed* with `page_unreadable`) and counts it as *Already seen*. Nothing changes. | UC-07 step 2 |
| R4 | **Off.** With it off, a run does not treat *matched* and *skipped by filter* vacancies of earlier runs as seen: their cards are processed like new ones (an excluded company is stored as *skipped by filter* again; any other card is opened, within NFR-B2 and NFR-B3). A vacancy whose earlier record is *failed* with `page_unreadable` stays seen and is counted as *Already seen*. Only records of **other** runs are ignored: the run's own *matched* and *skipped by filter* records stay seen whatever the setting, so a resumed run does not open again a vacancy it already decided. | UC-07 step 2 |
| R5 | **Repeats in one run.** With it off, a second card for the same vacancy within the same run (same job id, or same normalised company and title) is still dropped and counted as *Already seen*. | UC-07 step 2 |
| R6 | **New record per run.** A re-opened vacancy gets a new vacancy record in the new run with its own decision, dossier status and reason. Records of earlier runs are not changed, and within a run a vacancy has one record, also after a resume. (A *found* or retried-*failed* vacancy keeps today's behaviour: it is taken into the new run, R5 of #27.) | UC-07, UC-10 |
| R7 | **Value fixed for the run.** The setting is read once when a run starts and stored on the run. Changing it later affects the next run only; a resumed run keeps the value it started with. | UC-07 |
| R8 | **Run page.** A run that started with the setting off shows the line "Already-seen vacancies were opened again (profile setting)". The line is not shown for a run that started with it on, nor changed by a later change of the setting. Runs stored before this change read as on. | UC-10 |
| R9 | **Profiles page.** While the setting is off, the profile's card shows "Re-opens already-seen vacancies"; while on, nothing is shown for it. The card has a control to change the setting. | UC-04 |

### Non-functional

- NFR-B2, NFR-B3: unchanged limits; with the setting off they are what bounds a run.
- NFR-C2, NFR-C4: the budget guard still stops a run (*stopped: budget*); see Security, privacy and cost.
- NFR-S1: the new route requires the owner session. NFR-P4: profile deletion removes the field with the profile; runs and vacancies are deleted as today.
- NFR-U1, NFR-U4: the checkbox, the toggle control and both lines work at 360 px and meet WCAG 2.2 AA.
- NFR-M5: tests use fakes only; no job board is reached.

## Acceptance criteria

- **AC1** (R1) — Given a profile document stored without the field, when it is loaded, then the setting is on. *(unit)*
- **AC2** (R2) — Given the new-profile form, when it is shown, then the "Remember already seen" checkbox is present and checked; when the owner clears it and saves, then the profile is stored with the setting off. *(unit, UI check)*
- **AC3** (R2, R9) — Given a profile with the setting on, when the owner uses the control on its Profiles-page card, then the setting is off after the request and the card shows "Re-opens already-seen vacancies"; using the control again turns it on and the line disappears. The change persists after a reload. *(unit)*
- **AC4** (R2) — Given a request to change the setting without a valid owner session or with a foreign Origin, when it is made, then it is rejected and the setting is unchanged. Given an unknown profile id, then the answer is 404. *(unit)*
- **AC5** (R3) — Given the setting on and earlier vacancies *matched*, *skipped by filter* and *failed: page unreadable*, when a run reads their cards, then none is opened, none gets a new record and *Already seen* counts all three. *(unit)*
- **AC6** (R4) — Given the setting off and earlier *matched* and *skipped by filter* vacancies, when a run reads their cards, then each is processed again: opened, extracted, filtered and (if matched) researched, and *Already seen* does not count them. *(unit)*
- **AC7** (R4) — Given the setting off, an earlier vacancy *failed: page unreadable*, when a run reads its card, then it is not opened and *Already seen* counts it. *(unit)*
- **AC8** (R4) — Given the setting off and an earlier vacancy skipped because its company is excluded, when the card appears again, then a new *skipped by filter* record is stored in the new run without opening the page. *(unit)*
- **AC9** (R4) — Given the setting off and 30 cards that were all decided before, when a run reads them, then at most 25 are opened and the rest are *found* with reason `limit`. *(unit)*
- **AC10** (R5) — Given the setting off and the same vacancy on two cards in one run (same job id; and separately, no job id but the same company and title), when the run deduplicates, then it is opened once and the second card counts as *Already seen*. *(unit)*
- **AC11** (R6) — Given the setting off and a vacancy *matched* in run A, when run B re-opens it and it is now *skipped by filter*, then run B shows the vacancy as skipped with its reason, and run A's record is unchanged. *(unit)*
- **AC12** (R6) — Given the setting off and a *matched* vacancy re-opened in a new run, when employers are researched, then the new vacancy record has its own dossier status for this run (one dossier per company per run, ADR-0016). *(unit)*
- **AC13** (R7) — Given a run started with the setting on, when the owner turns it off during the run, then the run still drops seen cards and its page shows no re-open line; the next run re-opens. *(unit)*
- **AC14** (R7) — Given a run started with the setting off that was blocked and is resumed after the owner turned it on, then the resumed run still re-opens and shows the line. *(unit)*
- **AC15** (R8) — Given a run that started with the setting off, when its page is shown, then it contains "Already-seen vacancies were opened again (profile setting)"; a run that started with it on, or a run stored without the field, does not. *(unit, UI check)*
- **AC16** (R9) — Given two profiles, one with the setting off, when the Profiles page is shown, then only the card of the one with it off contains "Re-opens already-seen vacancies". *(unit)*
- **AC17** (R4, R6) — Given the setting off and a run blocked after vacancy X was *matched* in it, when the run is resumed, then X is not opened again, *Already seen* counts its card, and the run holds exactly one record of X. The same holds for a vacancy *skipped by filter* in the blocked run. *(unit)*
- **AC18** (NFR-U1, NFR-U4) — Given the Profiles page with an off profile and the new-profile form, when shown at 360 px, then there is no horizontal scrolling, the control and the checkbox are at least 44 × 44 px, are labelled and keyboard reachable, and axe reports no violation. *(UI check)*

## Design

**Data.** `Profile.remember_seen: bool = True` (`domain/profiles.py`; `extra="forbid"` stays, the default covers stored documents). `Run.remember_seen: bool = True`, stored with the run document (`storage/runs_repo.py`, read with a default so old runs read as on).

**Profile repository.** `set_remember_seen(profile_id, value) -> bool` beside `set_active` in the Protocol, the in-memory and the Firestore repository (single-field `update`, `NotFound` → False).

**Web.**
- `POST /profiles/{id}/remember-seen` with a form field `value` (`on`/`off`), redirect back to `/profiles` like `activate`; same session and Origin checks (ADR-0008, ADR-0013). Unknown id → 404.
- `profile_new.html`: a labelled checkbox `remember_seen`, checked by default; the create handler stores `"remember_seen" in form`. A missing field on a non-browser post means off, as for any HTML checkbox.
- `profiles.html`: on a card whose profile has the setting off, a hint line "Re-opens already-seen vacancies"; a small secondary button named for the action, not the state: "Re-open seen vacancies" while the setting is on, "Stop re-opening" while it is off, with a visually hidden profile name like the other buttons. No new JavaScript.
- Run page: `_run_body.html` gets a notice when `run.remember_seen` is false.

**Pipeline** (`pipeline/search_run.py`). When a search run is created it copies `profile.remember_seen` to `Run.remember_seen` (R7). `load_history` reads the run's value: with it on, as today; the `seen` list covers every run of the profile, **including the current one**, which is what stops a resumed run from opening again a vacancy it already decided. With it off, only records of **other** runs are narrowed: a record is dropped from `seen` when its `run_id` differs from this run's and its status is not *failed* (`Vacancy.seen` admits *failed* only for `page_unreadable`). This run's own *matched* and *skipped by filter* records stay in `known_ids` and `known_titles` whatever the setting, so a resume does not open them again and the run keeps one record per vacancy. The rest of `deduplicate` is unchanged: it adds each card's keys to the sets, so repeats in one run are dropped (R5). A card whose earlier record is *matched* or *skipped by filter* is therefore treated as new: `new_vacancy` and `add` create a record in the new run, never touching the old one (R6). The `again_by_*` path (found and retried-failed vacancies) is untouched.

**Not changed.** Retention (a vacancy lives 12 months, a dossier 90 days), the dossier phase, the limits, the run email and the cost ledger.

## Security, privacy and cost

- Security: one new owner-only POST route under the existing IAP, session and Origin checks (NFR-S1, ADR-0013); the only input is an `on`/`off` value, validated, the profile id looked up in storage. No new secret, tool, browser capability or outbound domain; browsing stays read only (NFR-B1). No new prompt input, so no new injection exposure (NFR-S6).
- Privacy: two booleans (profile, run), no personal data (NFR-P1). Deleting the profile deletes the field with it (NFR-P4); nothing new goes to the LLM or to logs (NFR-P5, NFR-P6).
- Cost: with it on, +$0. With it off, a run re-processes every card up to NFR-B3: at most 25 opened per run. Per opened vacancy, extraction is the existing Luna step (~8k in / 0.5k out ≈ $0.001); per matched vacancy, one dossier at ~$0.012 per employer (one per company, at most 20 per run, ADR-0016). Worst case a run is ≈ 25 × $0.001 + 20 × $0.012 ≈ **$0.27**, about the same as a run over new vacancies (NFR-C5 expects $0.15–0.25), because the limits bound it, not the history. Only the owner turns it off, deliberately; a weekly schedule with it left off is ≈ $1.2/month, under the $5 alert (NFR-C2). The budget guard still ends a run (*stopped: budget*, NFR-C4); the ledger already records each step (NFR-C3). Cloud: +$0 (a boolean on existing documents).

## UX

- **Profiles page.** Each card keeps its layout: name, badge, Run now, Activate, Delete. With the setting off, a hint line (like the existing "no position" hint) says "Re-opens already-seen vacancies", next to a secondary button "Stop re-opening" that turns it back on. With it on, the button reads "Re-open seen vacancies", turns it off, and no hint is shown. At 360 px cards are one column and the buttons stack at full width (at least 44 px high); on desktop they follow the existing card grid. Nothing is hover-only.
- **New-profile form.** A labelled checkbox "Remember already seen", checked, with a one-line hint "Off: runs open vacancies this profile has already decided on again, which costs more." Error and loading states are unchanged.
- **Run page.** A notice line at the top, under the status: "Already-seen vacancies were opened again (profile setting)". It wraps on a phone; the *Already seen* count still appears in the counts list.
- Text is in English, with no use-case or NFR IDs shown to the user.

## Flagged concerns

1. **Resolved by the owner.** **There is no profile edit form today.** The issue says "checkbox on the profile form", but profiles have only a create form (name and two files) and activate / deactivate / delete; UC-04's "replace a file" is not built. To make the persistent setting changeable (owner decision 1) without building a whole edit screen, this spec adds the checkbox to the create form **and** a one-button control on the Profiles-page card (R2, R9). *Resolution (owner):* the checkbox on the create form plus a control on the Profiles card; no edit page.
2. **#30 dedupe (note, nothing built here).** With the setting off, the same matched vacancy can appear in several runs. #30 must keep its applied-registry dedupe so a package is not prepared twice for a vacancy already applied to (intent, Constraints).
3. **Resolved by the owner.** **Run-level value.** The spec stores the setting on the run (R7, R8) rather than reading the profile when showing the page, so the page tells the truth about the run after a later change. This adds a field to the run document. *Resolution (owner):* the value is stored on the run; no ADR needed.

## Out of scope

- A one-run override ("run now, ignoring seen").
- Re-opening *failed: page unreadable* vacancies.
- Changing, merging or deleting earlier runs' vacancy records, or de-duplicating the same vacancy across runs on the run pages.
- A full profile edit page, and replacing a profile's files (UC-04 A2).
- Any change to limits, retention, the dossier or the cost ledger.
