# Intent: Application packages for manual submission

| | |
|---|---|
| **Issue** | #30 |
| **Author** | ArtemenkoAndrii (owner); drafted by Claude |
| **Status** | Draft |
| **Date** | 2026-12-09 |

<!-- Captured in the originator's own words. One page at most. No solution design here — that goes to spec.md. -->

## Problem

From the vision (§2): application forms "ask the same questions again and again", and "it is easy to lose track of where and with which resume one has already applied". Today a run (#27–#29) finds vacancies, builds a dossier and a tailored resume, but the user still has to assemble everything by hand: there is no resume file to upload, no answers to screening questions, no cover note, no single page per vacancy, no email saying something is ready, and no record of what was applied to. Vacancies already applied to come back in later runs.

## Proposed outcome

From issue #30: "For every vacancy that passes all filters, prepare an application package the user submits manually (decision in spike #4)." When this is done:

- each such vacancy has a package: tailored resume PDF, employer dossier, answers to typical screening questions, a cover note, the link and the channel (UC-07 step 8);
- a package page opens from the run table and from the summary email, usable on desktop and on a phone; the resume PDF downloads and each answer copies with one tap (UC-11, NFR-U2);
- the user marks a vacancy *applied* or *skipped* (UC-13); *applied* adds it to one applied registry for all profiles (UC-15);
- runs skip vacancies in the registry within the re-apply period, for every profile (UC-07 step 2); the period is set in Settings, default 90 days (UC-02);
- after each run with packages the user gets a summary email (UC-09);
- rejecting an added skill regenerates the resume and reviews it again (UC-12);
- when the LLM budget cap is reached the run stops before the next LLM step (UC-07 A5, NFR-C4).

## Affected users and systems

- Users: the owner (single-user MVP).
- Systems: the worker (pipeline step 8, dedupe, summary), the LLM provider (answers, cover note, regeneration), the web app (package page, Settings, applied registry), storage of packages, PDFs and registry entries, the email channel.
- Use cases: UC-02, UC-07 (steps 2, 8, 9; A5), UC-09, UC-10, UC-11, UC-12, UC-13, UC-15.

## Constraints

- Vision §5 and §9: the user always applies manually; never invent experience; added skills always highlighted; the rules of the `resume-rules` skill.
- NFR-F4 (PDF ≤ 2 MB, text-selectable), NFR-U1–U5, NFR-R4–R5 (email ≤ 10 min after the run; packages stored before the email), NFR-C2–C6, NFR-Q1–Q2, NFR-P1, P3–P6.
- ADR-0004 (LLM steps), ADR-0007 (storage; the applied registry and its packages are kept until the user deletes them), ADR-0010 (email via Gmail API), ADR-0014 (a run-level problem always emails).
- Depends on #29 (tailored resume content), which is merged.
- Tests and evals use fakes and anonymised fixtures only (NFR-P7, NFR-M5).

## Out of scope

- Submitting applications on any channel (post-MVP, #32); reading the real questions of application forms.
- Editing the resume inside the app.
- Scheduler, run queue, kill switch, full run history (#31).
- Shared eval harness and CI gate (#25).

## Open questions

1. #29 prepares tailored resumes for at most 5 matched vacancies per run (NFR-C6). Should packages follow the same limit, so a vacancy beyond it gets no package?
2. A vacancy whose resume "could not be made truthful" (#29) gets no package and is not shown as prepared. Confirm?
3. Should the cover note and the answers be in the language of the base resume, like the tailored resume (NFR-U5)?
4. UC-12 A1 (reject the whole resume: regenerate once, then mark *skipped*) and UC-11 A1 (answers regenerated after the requirements file changes, without re-tailoring): in scope for #30, or only the single added-skill rejection from the issue's "Done when"?
5. UC-13 A2 (undo *applied*, which removes the registry entry) and UC-15 A1 (remove an entry): in scope? The issue lists marking and the registry only.
6. When the budget stops a run midway, vacancies that already have a tailored resume but no package: do they stay without a package and get listed in the email about the stop (ADR-0014)?
