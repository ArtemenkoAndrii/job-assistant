# Spec: UX polish of profiles, settings and run pages

| | |
|---|---|
| **Issue** | #95 |
| **Intent** | [intent.md](intent.md) |
| **Status** | Draft |
| **Date** | 2026-12-09 |

<!-- Written with the writing-specs skill; policy skills applied: security-privacy, cost-guard, mobile-first-ux, resume-rules. -->

Visual reference: Mockups 1/3–3/3 in the comments of #95 (colours, spacing, order, states; not code to copy). For the run page, Mockups 1/3 wins. The link-button centring bug is **not** in this spec: it shipped separately (#126).

## Related ADRs

- ADR-0005 Application stack: server-rendered Jinja2 + htmx, one image. Everything here is templates, CSS and view code; no new framework, no client-side state. The only dependency to add is `tzdata` (see Design §1).
- ADR-0008 / ADR-0013 User authentication, origin check: the new fragment routes sit on the protected router like `/runs/{id}` today. No new unauthenticated route.
- ADR-0014 Every run-level problem notifies the owner: unchanged. The list shows reasons; it sends nothing.
- ADR-0007 Data and file storage: no new stored field, no retention change.
- ADR-0015 / ADR-0016 (search and dossier): not touched. Only the *display* of a re-filter skip changes.

No contradiction found.

## Requirements

### Functional

| ID | Requirement | Use case |
|---|---|---|
| R1 | Every time the UI shows is in Europe/Madrid, defined in one place, with "Madrid" shown next to it. No timezone setting. | UC-02, UC-10 |
| R2 | Status chips: a dot plus text, colour as a second cue. Run: Completed green, Blocked amber, Failed red, Running blue; Waiting for the worker blue; Stopped amber. Profile: Active green, Inactive muted. Vacancy: Matched green, Skipped muted, Failed red, Not opened muted. | UC-10 |
| R3 | Navigation: the current page is a tinted pill, other links have no underline, Sign out is on the right. | UC-01 |
| R4 | Run page header: breadcrumb back to Runs, profile name, status chip, start time and duration ("took 7 min"; "running for N min" while active; nothing when there is no start time). | UC-10 |
| R5 | Run summary headline leads with the matched count: "N matched of M opened · K resumes ready" (M = *Opened*, K = *Resumes prepared*). The other counts follow as a strip: always visible at ≥ 48rem, under a closed "All counts" disclosure below that. The strip keeps *Resumes prepared*, *Resumes not made truthful* and *Cost*. | UC-10 |
| R6 | The "Already-seen vacancies were opened again" notice (#114) is one small info line under the status, not a full-width notice. | UC-10 |
| R7 | Vacancies are split by tabs **Matched / Skipped / Failed** with counts, Matched first and the default. A tab is a link `?tab=matched\|skipped\|failed` carrying `aria-current="page"`. It works without JavaScript and survives reload and polling. An unknown value shows Matched. | UC-10 |
| R8 | Skipped and Failed vacancies are compact rows: title, company, reason chip. Matched vacancies are cards (R9–R12). | UC-10 |
| R9 | Vacancies found but not opened (stale card, stopped, not on the list on resume, over the limit, blocked) are a collapsed block under the tabs, with its count and the existing reason of each. Not a tab. | UC-10 |
| R10 | A Matched card, in order: header (title, company · location, status chip, resume chip); actions row; disclosure *Tailored resume*; disclosure *Employer details*. Both disclosures are closed by default (see Flagged concern 1). | UC-10 |
| R11 | The actions row is directly under the header and outside every disclosure: **Download PDF** (only when the resume PDF is available, #30) and **Open on LinkedIn** (only when the link is valid). Side by side at ≥ 48rem, full width and stacked below it, each ≥ 44 px. | UC-10, NFR-U2 |
| R12 | Resume chip, text plus dot: *Resume ready* (green), *Reviewer notes* (amber; the notes are in the disclosure), *Not made truthful* (amber; the issue codes in a small line under the header, no disclosure), *Not prepared this run*, *Could not be completed*, *Expired* (muted). It replaces today's one-line resume note and the closed-state warning. | UC-10 |
| R13 | The *Tailored resume* block reads like the PDF: name and contacts header, headline, then Summary, Skills, Experience, Education with English headings in that order, other sections after. An *Added* skill stays highlighted with its "why" and "to learn" lines; the highlight is for the owner only. Reviewer notes sit last, in a tinted box. Contacts are text, not links. The text itself does not change. | UC-10 |
| R14 | Polling: while a run is active the page refreshes only its status part (chip, duration, headline, counts, reason, action, Resume) every 3 s. The vacancy part is not polled. Once, when the run ends, it is re-rendered with the same tab, so an open disclosure is never collapsed while the owner reads. Polling stops when the run is not active, and when the worker failed to start (the page then shows the error and Run now, not "Waiting for the worker"). | UC-05, UC-10 |
| R15 | A vacancy skipped by the dossier re-filter reads "Estimated pay below your minimum (employer research)", not "Salary below your minimum". | UC-10 |
| R16 | Runs list: at ≥ 48rem a table (Started, Profile, Status, Matched, Opened, Skipped, Cost); on a phone compact rows with the same key numbers. A run that is blocked, failed or stopped shows its reason (e.g. "A-1 did not answer", including `browser_tool_error`), and a blocked run has Resume. A running or waiting run is shown first, in its own block, with a link to its progress. | UC-08, UC-10 |
| R17 | Profile card: name, status chip, created date; key criteria (positions, work mode, locations, minimum salary; empty ones omitted); last run (date, status chip, matched count, link to it). At ≥ 48rem the actions are one row: Run now (or View run), Activate/Deactivate, Delete. Delete is an outlined danger button, lighter than Run now. The "re-open seen vacancies" toggle stays on the card as a secondary line under the row. | UC-04, UC-05 |
| R18 | Settings: at ≥ 48rem the email field and Save are on one row and Save is not stretched. Check results are on a tinted background (passed green, failed red, otherwise neutral) with the local time (R1). | UC-02 |
| R19 | Employer dossier: the *Source* link keeps a 44 px target using padding, without a tall gap before the next line; where the content is forced open (print) the ▸ marker is hidden. | UC-10 |

### Non-functional

- NFR-U1: every page usable at 360 px; no horizontal scrolling at 360, 768, 1280 px.
- NFR-U2: **Download PDF** is one tap from the card header on a phone.
- NFR-U3: the new views add no JavaScript and no request except the existing 3 s poll (smaller now).
- NFR-U4: WCAG 2.2 AA: chip text and tinted backgrounds meet 4.5:1; state is never colour alone; tabs and disclosures work with the keyboard.
- NFR-U5: UI text in English; no use-case or NFR IDs, no reason codes shown (except resume issue codes, as today).
- NFR-P6: nothing new is logged.

## Acceptance criteria

**Time and chrome**
- **AC1** — Given a run created at 2026-12-09 14:14 UTC, when its page, the runs list, a profile card and a Settings check show a time, then each reads 15:14 with "Madrid" next to it; and for 2026-07-09 14:14 UTC it reads 16:14 (summer time).
- **AC2** — Given the code base, when the Madrid zone is searched, then it is defined in one module and no template or view formats a time as UTC.
- **AC3** — Given a run in each status, when the chip is shown, then it carries a dot and the status text, and the chip class is green for Completed, amber for Blocked and Stopped, red for Failed, blue for Running and Waiting.
- **AC4** — Given any page, when it renders, then the current nav link is a pill with `aria-current="page"`, other links have no underline, and Sign out is the last item in the header.

**Run detail**
- **AC5** — Given a completed run with 3 matched, 9 opened and 2 resumes prepared, when its page opens, then the headline reads "3 matched of 9 opened · 2 resumes ready", and the counts strip holds the other counts including *Resumes prepared*, *Resumes not made truthful* and *Cost*.
- **AC6** — Given the run page at 1280 px, when it opens, then the counts strip is visible; at 360 px it is inside a closed "All counts" disclosure that opens by tap.
- **AC7** — Given a run created with *remember seen* off, when its page opens, then one info line sits under the status and no full-width notice is shown.
- **AC8** — Given a finished run with a start and an end time 7 minutes apart, when its page opens, then it reads "took 7 min"; for an active run it reads "running for N min"; for a queued run no duration is shown; a breadcrumb "Runs" links to `/runs`.
- **AC9** — Given a run with matched, skipped, failed and not-opened vacancies, when `/runs/{id}` opens, then the Matched tab is selected, shows only matched vacancies, and each tab shows its count; when `?tab=skipped` is requested, then only skipped vacancies show, the Skipped link has `aria-current="page"`, and no JavaScript ran; an unknown `?tab=` shows Matched.
- **AC10** — Given the Skipped tab, when it shows a vacancy, then it is a compact row with title, company and a reason chip, and no actions or disclosures.
- **AC11** — Given vacancies with the reasons stale card, stopped and not on the list, when the page opens, then they appear only in a collapsed "Not opened" block with their count and their reasons, on every tab, and there is no fourth tab.
- **AC12** — Given a matched vacancy with a prepared resume and a LinkedIn link, when its card renders, then its header is followed directly by *Download PDF* and *Open on LinkedIn*, both outside any `<details>`; at 1280 px they are side by side, at 360 px full width and stacked, and each is ≥ 44 px high.
- **AC13** — Given matched vacancies in each resume state, when cards render, then the chip reads *Resume ready*, *Reviewer notes*, *Not made truthful* (with the issue codes in a line), *Not prepared this run*, *Could not be completed* or *Expired*, with the colours of R12 and a dot; *Download PDF* appears only for *Resume ready* and *Reviewer notes*.
- **AC14** — Given a matched vacancy with a resume and a dossier, when its card renders, then *Tailored resume* comes before *Employer details*, and both are closed at 360, 768 and 1280 px.
- **AC15** — Given a prepared resume with an added skill and reviewer notes, when the disclosure is open, then the order is name and contacts, headline, Summary, Skills, Experience, Education (English headings); the added skill is marked "Added" with its why and to-learn lines; the notes are in a tinted box as the last element; contacts are not links; and the PDF still contains no "Added" mark.
- **AC16** — Given an active run, when its page is open, then the status part is requested every 3 s from `/runs/{id}/status` and the vacancy part is not; when a `<details>` in the vacancy part is open and a poll returns, then it stays open.
- **AC17** — Given an active run that finishes, when the next poll returns, then polling stops, the vacancy part is fetched exactly once more with the current tab, and the page shows the final list.
- **AC18** — Given a queued run whose worker failed to start, when the page opens, then it has no polling attribute, shows "The worker could not be started." and Run now, and the status does not claim it is waiting.
- **AC19** — Given a vacancy skipped by the re-filter (reason `salary`, no salary of its own) and one skipped by the hard salary filter (own salary stated), when the Skipped tab shows them, then the first reads "Estimated pay below your minimum (employer research)" and the second "Salary below your minimum".

**Runs list**
- **AC20** — Given runs, when `/runs` opens at 1280 px, then a table has the columns Started, Profile, Status, Matched, Opened, Skipped, Cost; at 360 px the same numbers show as compact rows and no table is visible.
- **AC21** — Given runs blocked by `browser_tool_error`, `a1_unreachable` and `login_wall`, and a failed run, when `/runs` opens, then each row shows its reason text from the existing reason texts; the blocked rows have *Resume* (a POST form to the existing route) and the failed one does not.
- **AC22** — Given one running and several finished runs, when `/runs` opens, then the running run is in a block above the list with a link to its page, and it is not repeated in the list.

**Profiles and settings**
- **AC23** — Given a profile with positions, work mode, locations and a minimum salary and a finished run, when `/profiles` opens, then its card shows those criteria, and the last run's Madrid date, status chip and matched count with a link to it; a profile without a run shows "No runs yet".
- **AC24** — Given the profiles page at 1280 px, when a card renders, then Run now, Deactivate and Delete are in one row; Delete is outlined (no filled red) and Run now is filled; at 360 px they stack at full width, each ≥ 44 px.
- **AC25** — Given Settings at 1280 px, when it opens, then the email field and Save are on one row and Save's width is its content; at 360 px they stack.
- **AC26** — Given a passed and a failed check, when Settings shows them, then each result is on a tinted background with text (not colour alone) and its Madrid time.

**Dossier**
- **AC27** — Given an open dossier, when a fact has a *Source* link, then the link's box is ≥ 44 px high and the gap before the next line is no taller than the normal line gap (padding, not line height).
- **AC28** — Given the page printed (print media), when a dossier or resume disclosure is closed, then its content shows and the ▸ marker is not displayed.

**Cross-cutting**
- **AC29** — Given every changed page in each state (run running, blocked, finished, finished with remember-seen off, start error; runs list with and without a running run; profiles with and without runs; settings with passed and failed checks), when opened at 360, 768 and 1280 px, then there is no horizontal scrolling and axe (WCAG 2.2 AA) reports no violation.
- **AC30** — Given the changed pages, when they are opened with JavaScript disabled, then tabs, disclosures and links work; only the live refresh does not.
- **AC31** — Given the matched card of an owner-only resume, when the page source is read, then no resume text, contact or email appears in logs or in a URL (tab and run id only).

Before/after screenshots at 360 and 1280 px (synthetic data) go in the PR (issue "Done when").

## Design

Templates, CSS and view code under `apps/jobfinder/src/jobfinder/web/`. No domain, storage, pipeline or LLM change.

1. **Madrid time.** New `web/localtime.py`: `MADRID = ZoneInfo("Europe/Madrid")`, `local(moment)` and the two formats (long "9 Dec 2026, 15:14 Madrid", short "9 Dec, 15:14 Madrid"). `run_view.when`, `checks._when` and the profile created date use it. Add `tzdata` with `uv add` so the zone exists in the slim image; check in the plan that the image has it (no network in tests, so the test uses the zone from `tzdata`).
2. **Chips.** One Jinja macro `chip(kind, text)` (a `<span class="chip chip-ok|warn|bad|info|muted"><span class="dot" aria-hidden="true"></span>text</span>`) in a shared `_macros.html`, with colours from the existing `--ok`, `--warn`, `--danger`, `--accent`, `--muted` and tinted backgrounds checked for 4.5:1. `run_view` maps status, vacancy status and resume state to a kind; the template never decides colour.
3. **Navigation.** CSS only: `nav a[aria-current]` is a tinted pill; links lose `text-decoration`; Sign out keeps its place at the right (already the last item).
4. **Run page split.** Routes: `GET /runs/{id}` (full page, `?tab=`), `GET /runs/{id}/status` (status fragment: chip, duration, headline, counts, reason, action, Resume), `GET /runs/{id}/vacancies?tab=` (vacancy fragment: tabs, list, Not opened block). Today's single `hx-request` branch is replaced. The status fragment polls `hx-trigger="every 3s"` only while `run.active and not run.start_error`. When the status response shows the run is no longer active it sends the header `HX-Trigger: run-finished`; the vacancy region has `hx-get` with its current tab and `hx-trigger="run-finished from:body"`, so it is swapped once. Because the vacancy part is never swapped while running, an open disclosure cannot collapse (AC16). Tabs are plain `<a href="?tab=…">`; with htmx absent they do a normal page load. Both fragments reuse the same view model, so the full page and the fragments cannot disagree.
5. **View model.** `RunView` gains: duration text, headline, `strip` (counts without Matched, plus Cost), `tab`, `tab_counts`, `matched`, `skipped`, `failed`, `not_opened` rows. `VacancyRow` gains: `resume_chip` (kind, text), `resume_codes`, `compact` reason chip; `resume_note` and `resume_warning` go away. The re-filter wording (R15) is derived, not stored: `skipped_by_filter` with reason `salary` and no salary of its own in `vacancy.fields` can only come from the re-filter, because a hard salary filter needs a stated salary (`domain/filters.py`). The plan must confirm this with a test over both paths.
6. **Matched card.** Header, actions row (`.card-actions`: flex row ≥ 48rem, grid below), then the two disclosures in the order of R10. The existing `.dossier-disclosure` and `.resume-disclosure` markup stays; the resume block's CSS is reordered to the PDF order and the notes become a tinted box. Resume text is produced by the same `resume_view`; only layout changes.
7. **Counts disclosure.** A `<details class="counts-disclosure">`; at ≥ 48rem the content is forced visible with `::details-content` and the summary hidden, as the dossier does today.
8. **Dossier.** `.dossier a` becomes `display: inline-block; padding-block: 0.75rem` (44 px target without `min-height` line growth). Marker rule: see Flagged concern 1.
9. **Runs list.** `runs.py` builds rows with matched, opened, skipped (counters `matched`, `opened`, `filtered`), cost, reason text (statuses other than completed, using `REASON_TEXT`) and `can_resume`. The page renders a `<table>` at ≥ 48rem and a list below it; the unused one is `display: none`, so assistive technology reads one. Active runs go to a "Running" block above. The list keeps `LIST_LIMIT`.
10. **Profiles.** `profiles.py` adds each profile's last run from the existing `list_recent(50)` query that `active_runs` already uses (no new query; a profile whose last run is older than the 50 most recent shows "No runs yet"). Criteria text comes from `profile.requirements`. Actions CSS: `.card-actions`, `.button.danger-outline`.
11. **Settings.** CSS for `.form-row` (flex ≥ 48rem); `_checks.html` result gets a tinted `.check-result.ok|bad` wrapper with the text symbol that exists today.
12. **Tests.** Unit tests of `localtime`, chip mapping, tab selection, the re-filter wording and the status/vacancy fragments; UI tests (Playwright, existing fixtures) at 360/768/1280 for AC29 and the layout ACs, plus a no-JavaScript context for AC30. Existing UI tests are updated for the new markup.

## Security, privacy and cost

- **Security:** two new GET routes (`/runs/{id}/status`, `/runs/{id}/vacancies`) on the protected router: IAP token and owner check (NFR-S1), same 404 for an unknown run. `?tab=` is matched against a fixed set, never echoed. All values stay escaped by Jinja; contacts remain text (resume AC45 of #29). No new secret, tool, agent, outbound domain or form. The Resume button on the list posts to the existing route with the existing Origin check (ADR-0013). The only new dependency is `tzdata` (data-only, maintained; check with `scripts/audit.sh`, NFR-S7).
- **Privacy:** no new stored field and no new data sent anywhere. The list and profile cards show names, dates, counts and criteria the owner already stored. Resume text stays in the page behind a disclosure, as today; nothing new is logged or put in a URL (NFR-P6). Screenshots and test fixtures use synthetic data (NFR-P7).
- **Cost:** no LLM call and no cloud resource. The poll moves from the whole run body to a smaller fragment, so Firestore reads per poll drop (no vacancy, dossier or resume reads while polling); the one re-render at the end costs one list read. Effect on NFR-C1/C2: +$0 per run.

## UX

Mobile-first (360 px), then widened. Language English; no UC/NFR IDs or reason codes shown.

- **Run detail.** Phone: breadcrumb, profile name, chip with Madrid time and duration, info line, headline, a line of the main numbers, "All counts" closed, tabs full-width at 44 px, cards stacked. Desktop: counts strip visible, tabs left-aligned, actions side by side. Empty: "No matched vacancies in this run." (or "None yet." while active); error: the existing start-error block. Long titles wrap (`overflow-wrap`).
- **Runs list.** Phone: compact rows (date, chip, profile, key numbers, reason, "tap to resume"); desktop: the table. Empty: "No runs yet. Your search runs will appear here." The running block is on top.
- **Profiles.** Phone: stacked full-width actions; desktop: one row, Delete outlined. Empty and full-list states keep today's text.
- **Settings.** Phone: stacked; desktop: field and Save on one row. Check states: not run, running (busy), passed, failed.
- **One-tap actions:** Download PDF, Open on LinkedIn, Resume run, Run now. Targets ≥ 44 px, nothing hover-only, focus rings kept.
- **Speed:** no new JavaScript, no heavy content; disclosures load nothing on demand because the content is already in the page.

## Resume rules (resume-rules)

This change shows resumes but never generates or edits them; no prompt, model or eval changes (NFR-Q1, NFR-Q2, NFR-Q4 not triggered).
- Never invent experience: the displayed text is exactly what `resume_view` builds from the stored resume (AC15).
- Added skills stay highlighted for the owner, with "why" and "to learn", and rejectable status is unchanged (UC-12 is deferred); the PDF still carries no mark (AC15).
- *Not made truthful* shows no resume text, only the issue codes (AC13).

## Flagged concerns

1. **Dossier and resume disclosures: closed everywhere, or forced open at ≥ 80rem?** Two lines in the issue conflict. The dossier finding keeps "content always shown at ≥ 80rem and in print" and only hides the ▸ marker; the added run-page lines (2026-12-09) say both disclosures are "closed by default on every width". **Proposed resolution:** closed on every width on screen (the newer lines and Mockups 1/3 win; it also keeps the actions and the resume the first thing seen on a wide screen), and the forced display stays **only for print**, with the marker hidden there (AC14, AC28). The owner decides.
2. **Mockup details not in the intent.** The mockups show things the issue does not list: a vacancy salary chip and stack tags on the card, summary hints ("6 sources", "partial", "1 note"), "what the PDF holds" on the resume summary, a "Times in Madrid" caption, and run progress text ("reading search results", "started 2 min ago"). The last needs data the run does not store. **Proposed resolution:** none are built; add any of them to the intent if wanted. The owner decides.
3. **Last run on a profile card** comes from the 50 most recent runs; a profile whose last run is older shows "No runs yet". With three profiles and a weekly schedule this is practical; a per-profile query would add reads. The owner may accept it.
4. **Re-filter wording is derived**, not stored (Design §5). If the plan finds a path that breaks the derivation, a new stored reason would be needed; that touches ADR-0007's data shape and would come back to the owner first.

## Out of scope

- #125 (repeated dossier facts; `dossier-synthesis` step) and any change to resume or dossier content or to the PDF.
- The link-button centring bug (#126, merged).
- Anything not in the intent: see Flagged concern 2.
- A timezone setting, a client-side tab switcher, server push or websockets for the run page.
- Editing, rejecting or copying from a resume; the applied registry (deferred, UC-11 to UC-15).
