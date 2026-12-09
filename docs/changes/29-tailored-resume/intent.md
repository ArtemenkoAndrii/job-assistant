# Intent: Tailored resume generation

| | |
|---|---|
| **Issue** | #29 |
| **Author** | ArtemenkoAndrii (owner); drafted by Claude |
| **Status** | Accepted |
| **Date** | 2026-12-09 |

<!-- Captured in the originator's own words. One page at most. No solution design here — that goes to spec.md. -->

## Problem

From the vision (§2): "a generic resume performs worse than one adapted to the vacancy, but adapting it every time is tedious." Today a run (#27) finds vacancies, drops mismatches and builds an employer dossier (#28), but the user still has to adapt the base resume by hand for every vacancy that survives, and nothing checks that the adapted resume stays truthful.

## Proposed outcome

From issue #29: "Generate a resume per vacancy with an AI review loop." When this is done:

- for each vacancy that passes the filters and the dossier re-filter, the system builds a tailored resume from the profile's base resume and the rules of vision §9: reorder, emphasise and rephrase; never invent experience; a missing skill is added only under the learnable-skills rule, only in the skills section, highlighted, with a "what to learn" note (UC-07 step 6);
- a separate reviewer agent checks each tailored resume and sends it back for rework when a rule is broken, at most 2 rounds; then the best version is kept with the reviewer's remaining issues attached (UC-07 step 7);
- the tailored resume is content only: structured text or Markdown, in the base resume's language, added skills highlighted each with a "what to learn" note. PDF rendering and download are #30;
- each matched vacancy on the run page has a read-only "Tailored resume" disclosure, like "Employer details" (#28): the text, the added skills highlighted, and the reviewer's remaining issues. No editing;
- after 2 rework rounds the best version is kept as *prepared* with a warning and its remaining issues. If one of the remaining issues is invented experience (NFR-Q1), the vacancy is marked "Resume could not be made truthful" and is not shown as prepared;
- a per-run limit on tailored resumes: the spec proposes the number and what the vacancies beyond it show;
- no resume contains invented skills or experience: evals prove it (NFR-Q1 = 0). The NFR-Q1 eval uses a synthetic candidate with trap vacancies that tempt invented experience; the owner's real resume is used only in `evals/private`;
- deleting a profile already removes its runs, vacancies (#27) and dossiers (#28); #29 only adds its tailored resumes to that cascade (NFR-P4). This is not a separate item.

## Affected users and systems

- Users: the owner (single-user MVP).
- Systems: the worker (pipeline, UC-07 steps 6–7), the LLM provider (tailor and review steps), the web app (run page), storage of tailored resumes, the profile-deletion cascade.
- Use cases: UC-07 steps 6–7; UC-04 (delete a profile, its cascade extended to tailored resumes); the run page of UC-05.

## Constraints

- Vision §9 (never invent experience; learnable skills only, always highlighted; everything traceable; personal data stays minimal) and the `resume-rules` skill.
- NFR-Q1 (invented experience = 0, checked by evals on every prompt or model change); NFR-U5 (the tailored resume is in the language of the base resume); NFR-U1 (360 px) for the disclosure.
- NFR-C2, C3, C5 (LLM cost cap, per-step cost recorded, per-run cost); ADR-0004 lists the models per step, to be confirmed by evals.
- NFR-P1, P3, P4, P5, P6 (resume text is personal data: stored minimally, kept 90 days when not applied to, deleted with the profile within 24 h, sent to the LLM only as far as a step needs, never logged).
- Accepted ADRs: ADR-0004 (Pydantic AI, OpenAI, tailor and review steps, max 2 rework rounds counted by the orchestrator), ADR-0007 (storage, retention).
- Tests and evals use fakes and anonymised fixtures only; the repo is public (NFR-P7, NFR-M5).

## Out of scope

- The application package page, answers, cover note, summary email, applied registry, and rejecting an added skill (UC-11–UC-13, UC-15): all #30.
- The shared eval harness and the CI gate (#25); this change ships its own local eval, as #26–#28 did.
- PDF rendering and download (#30).
- Editing a tailored resume inside the app (vision §8).

## Decisions (owner)

1. PDF is #30; #29 stops at the resume content.
2. The resume is shown read-only on the run page, as a "Tailored resume" disclosure per matched vacancy.
3. Remaining issues after 2 rounds: *prepared* with a warning, except invented experience, which is "Resume could not be made truthful".
4. Cost: the owner accepts the figure the spec computes with `cost-guard`, as in #28 decision 11.
5. Profile deletion needs only the tailored resumes added to the existing cascade.

## Open questions

None at the moment. The per-run limit number is for the spec to propose.
