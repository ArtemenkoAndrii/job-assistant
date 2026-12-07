# Intent: Profile setting — remember already-seen vacancies

| | |
|---|---|
| **Issue** | #114 |
| **Author** | ArtemenkoAndrii (owner); drafted by Claude |
| **Status** | Accepted |
| **Date** | 2026-12-07 |

## Problem

A run does not open a vacancy its profile has already decided on (#27 R5: *matched*, *skipped by filter*, or *failed: page unreadable*); it only counts it as "already seen". That is right for normal use, but it stops the owner from re-running a profile over the same vacancies. The immediate need: try a new pipeline step, the #28 employer dossier, on real vacancies without creating a copy of the profile.

## Proposed outcome

From issue #114: "Let the owner re-run a profile over vacancies it has already decided on."

- A new profile attribute **Remember already seen**, a checkbox on the profile form, **on by default**.
- **On** (today's behaviour): a run does not open a vacancy the profile has already decided on; it is counted as *Already seen*.
- **Off**: runs ignore that history for *matched* and *skipped by filter* vacancies and open them again, within the usual limits (NFR-B2: at most 25 opened per run). A *failed: page unreadable* vacancy stays seen. Repeats of the same card within one run are still dropped.
- Existing profiles get the attribute as on, so nothing changes until the owner turns it off.
- The run page makes it visible when already-seen vacancies were opened again, for example "Already-seen vacancies were opened again (profile setting)".
- While the setting is off, the profile's card on the Profiles page shows it (for example "Re-opens already-seen vacancies"), because the setting is persistent and makes every run cost more (UC-04).
- Each run keeps its own vacancy records: a re-opened vacancy appears in the new run with its new decision; earlier runs are unchanged.

Owner decisions (from the issue):

1. The setting is persistent: it stays off until the owner turns it back on (not a one-run switch).
2. With it off, only *matched* and *skipped by filter* vacancies are opened again; *failed: page unreadable* stays seen.

## Affected users and systems

- Users: the owner (single-user MVP).
- Systems: the profile and its form, the worker's search run (the "seen" rule), the run page.
- Use cases: UC-03 and UC-04 (profile form and Profiles page), UC-07 step 2 (dedupe), UC-10 (run page). Related: #27 (R5), #28.

## Constraints

- Turning it off costs more per run: every card on the search pages is opened again (vacancy extraction, and for matched vacancies the #28 dossier, about $0.012 per employer). Still bounded by the per-run limits and the monthly budget guard (NFR-C2, NFR-C4).
- With the setting off, the same matched vacancy can appear in several runs. #30's application packages must still not be prepared twice for a vacancy already applied to (its applied-registry dedupe). Note for #30; nothing to build here.
- Browsing limits stay as they are (NFR-B2).
- Must not contradict accepted ADRs.

## Out of scope

- A one-run override ("run now, ignoring seen").
- Re-opening *failed: page unreadable* vacancies.
- Changing or deleting earlier runs' vacancy records.

## Open questions

None from the issue. Details such as the exact wording and placement of the checkbox and the run-page line belong in the spec.
