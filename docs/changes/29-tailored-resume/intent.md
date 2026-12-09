# Intent: Tailored resume generation

| | |
|---|---|
| **Issue** | #29 |
| **Author** | ArtemenkoAndrii (owner); drafted by Claude |
| **Status** | Draft |
| **Date** | 2026-12-09 |

<!-- Captured in the originator's own words. One page at most. No solution design here — that goes to spec.md. -->

## Problem

From the vision (§2): "a generic resume performs worse than one adapted to the vacancy, but adapting it every time is tedious." Today a run (#27) finds vacancies, drops mismatches and builds an employer dossier (#28), but the user still has to adapt the base resume by hand for every vacancy that survives, and nothing checks that the adapted resume stays truthful.

## Proposed outcome

From issue #29: "Generate a resume per vacancy with an AI review loop." When this is done:

- for each vacancy that passes the filters and the dossier re-filter, the system builds a tailored resume from the profile's base resume and the rules of vision §9: reorder, emphasise and rephrase; never invent experience; a missing skill is added only under the learnable-skills rule, only in the skills section, highlighted, with a "what to learn" note (UC-07 step 6);
- a separate reviewer agent checks each tailored resume and sends it back for rework when a rule is broken, at most 2 rounds; then the best version is kept with the reviewer's remaining issues attached (UC-07 step 7);
- no resume contains invented skills or experience: evals prove it (NFR-Q1 = 0);
- deleting a profile also deletes its runs and packages (NFR-P4). Issue #29 notes that #26 deletes only the profile and its files.

## Affected users and systems

- Users: the owner (single-user MVP).
- Systems: the worker (pipeline, UC-07 steps 6–7), the LLM provider (tailor and review steps), storage of tailored resumes, the profile-deletion path.
- Use cases: UC-07 steps 6–7; UC-04 (delete a profile, extended to runs and packages).

## Constraints

- Vision §9 (never invent experience; learnable skills only, always highlighted; everything traceable; personal data stays minimal) and the `resume-rules` skill.
- NFR-Q1 (invented experience = 0, checked by evals on every prompt or model change); NFR-U5 (the tailored resume is in the language of the base resume); NFR-F4 (resume PDF ≤ 2 MB, text-selectable, if the PDF falls in this change).
- NFR-C2, C3, C5 (LLM cost cap, per-step cost recorded, per-run cost); ADR-0004 lists the models per step, to be confirmed by evals.
- NFR-P1, P3, P4, P5, P6 (resume text is personal data: stored minimally, kept 90 days when not applied to, deleted with the profile within 24 h, sent to the LLM only as far as a step needs, never logged).
- Accepted ADRs: ADR-0004 (Pydantic AI, OpenAI, tailor and review steps, max 2 rework rounds counted by the orchestrator), ADR-0007 (storage, retention).
- Tests and evals use fakes and anonymised fixtures only; the repo is public (NFR-P7, NFR-M5).

## Out of scope

- The application package page, answers, cover note, summary email, applied registry, and rejecting an added skill (UC-11, UC-12, UC-13, UC-15): all #30.
- The shared eval harness and the CI gate (#25); this change ships its own local eval, as #26–#28 did.
- Editing a tailored resume inside the app (vision §8).

## Open questions

1. **PDF:** the vision lists a "tailored resume (PDF)" in the package, and #30 lists the PDF download, but #29 says only "per-vacancy resume built". Does #29 stop at the resume content (text or structured form), with the PDF rendering and download left to #30, or does it include the PDF?
2. **Where it shows:** #29 has no screen in its issue. Should the tailored resume be visible anywhere in this change (for example on the vacancy page, with added skills highlighted), or only stored until #30 builds the package page?
3. **Reviewer's remaining issues:** after 2 rounds the best version is kept with the reviewer's issues attached (UC-07 step 7). Is a vacancy whose resume still has issues treated as *prepared* with a warning, or held back from preparation until #30 decides?
4. **Cost:** tailor plus review add to the per-run cost of #28 (~$0.31–0.53 at 20 employers). ADR-0004 estimates ~$0.0013 for tailoring and ~$0.013 for review per vacancy, before rework. Should the owner accept the combined figure the spec computes with `cost-guard`, as in #28 decision 11?
5. **Profile deletion:** #29 says deletion also removes runs and packages. Is it in scope for this change as an item of its own, even though it does not belong to the tailoring flow?
