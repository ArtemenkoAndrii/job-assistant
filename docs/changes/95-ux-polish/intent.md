# Intent: UX polish of profiles, settings and run pages

| | |
|---|---|
| **Issue** | #95 |
| **Author** | Andrii Artemenko |
| **Status** | Draft |
| **Date** | 2026-12-09 |

<!-- Captured from the owner's findings in issue #95 (review of the deployed UI, 2026-12-06, updated 2026-12-09). Mockups 1/3–3/3 in the issue comments are the visual reference; for the run page, Mockups 1/3 wins. -->

## Problem

The pages added in #26 (Profiles, New profile, Delete, Settings) and #27 (Runs, Run detail) work, but they look rough and read badly on a phone and on desktop. The run pages do not lead with the result. Pages added later (#28 dossier, #29 tailored resume, #30 PDF, #121 tool errors) were not part of the first review and do not fit the layout.

## Proposed outcome

The same pages, with colours and type close to today's `app.css` (polish, not a redesign), usable at 360 px and at 1280 px. The findings below are the owner's input; the owner may drop or reorder items.

**Bug**
- Link-buttons (New profile, Delete, Open on LinkedIn) lose vertical centring at ≥ 48rem.

**All pages**
- Times in Madrid local time, not UTC.
- Status chips with meaning and not by colour alone (NFR-U4): Completed green, Blocked amber, Failed red, Running blue; the same for vacancy states (Matched, Skipped).
- Navigation: current page as a tinted pill, other links without underline, Sign out on the right.

**Run detail** (target: Mockups 1/3)
- Summary leads with **Matched**: "2 matched of 9 opened · 2 resumes ready". Other counts in a compact strip on desktop, under "All counts" on a phone; the strip keeps *Resumes prepared* and *Resumes not made truthful*.
- The "already-seen vacancies were opened again" notice (#114) is a small info line under the status.
- Vacancies grouped by Matched / Skipped / Failed, Matched first; skipped vacancies as compact rows with the reason chip.
- A vacancy dropped by the dossier re-filter has its own wording, not the same as a hard-filter salary skip.
- Matched vacancy card: **Download PDF** and **Open on LinkedIn** right under the card header, side by side at ≥ 48rem, full-width and stacked on a phone, ≥ 44 px, never inside a disclosure.
- A resume state chip next to the vacancy status: Resume ready, Reviewer notes, Not made truthful, Not prepared this run, Could not be completed, Expired. Text plus dot.
- Disclosures in a fixed order, both closed by default on every width: *Tailored resume*, then *Employer details*.
- The tailored resume block reads like the PDF (header, English section headings, same order); the *Added* skill stays highlighted with its "why" and "to learn" lines; reviewer notes in a tinted box at the end.
- Stop polling when the worker failed to start.
- Breadcrumb back to Runs; duration of the run.

**Runs list**
- Desktop: a table (Started, Profile, Status, Matched, Opened, Skipped, Cost). Phone: compact rows with the key numbers.
- A blocked or failed run shows its reason (including the new `browser_tool_error`), with Resume where it applies.
- A running run at the top, with a link to its progress.

**Profiles**
- Desktop: actions in one row (Run now, Deactivate, Delete).
- Delete as a quiet outlined danger button, not as heavy as Run now.
- The card shows the key criteria and the last run (date, matched count) with a link.

**Settings**
- Email field and Save on one row on desktop; Save not stretched.
- Check results on a tinted background (passed / failed), with local time.

**Employer dossier**
- The "Source" link keeps a 44 px target without a tall gap before the last line of each fact.
- At ≥ 80rem and in print, where the content is always shown, the ▸ marker is hidden.

## Affected users and systems

- Users: the owner, on a phone and on desktop.
- Systems: the web app's pages, templates and stylesheet only. No change to the pipeline, storage or LLM steps.
- Use cases: UC-02, UC-04, UC-05, UC-08, UC-10 (UC-03 for the New profile page).

## Constraints

- NFR-U1 (360 px), NFR-U4 (WCAG 2.2 AA), NFR-U3 (page speed), NFR-U5 (English UI), NFR-U2 (one-tap PDF).
- Vision §9: the highlight on an *Added* skill is for the owner only.
- ADR-0005 (FastAPI + Jinja2 + htmx, one image); no new runtime dependency is assumed.
- Public repo: screenshots and fixtures with synthetic data only.
- Done when: findings fixed, NFR-U1/U4 and existing UI checks pass, before/after screenshots at 360 and 1280 px in the PR.

## Out of scope

- #125 (repeated dossier facts; a `dossier-synthesis` step change).
- Any change to the content of the resume or the dossier.
- The employer dossier block's own content (belongs to #28); only its layout here.

## Open questions

1. **Centring bug first?** Should the link-button centring bug go first as a separate bug-fix PR (the issue allows it), or stay inside this change?
2. **Tabs (Matched / Skipped / Failed).** Server-side filter in the URL (e.g. `?tab=skipped`, works without JavaScript, survives polling and reload) or client-side switching (no round-trip, needs JavaScript)? Must they work without JavaScript? The mockups draw the tabs as links.
3. **Madrid time.** Fixed Europe/Madrid, or a timezone setting on the Settings page?
4. **Polling.** Does the run page keep the htmx refresh every 3 s while a run is active with the new layout (which would have to preserve the open tab and open disclosures), or move to something else, such as a manual refresh?
