# Intent: Tailored resume as a downloadable PDF

| | |
|---|---|
| **Issue** | #30 |
| **Author** | ArtemenkoAndrii (owner); drafted by Claude |
| **Status** | Draft |
| **Date** | 2026-12-09 |

<!-- Captured in the originator's own words. One page at most. No solution design here — that goes to spec.md. -->

## Problem

From the vision (§2): "a generic resume performs worse than one adapted to the vacancy, but adapting it every time is tedious." Since #29 a run produces a tailored resume per vacancy, but it exists only as text on the run page. To apply, the user needs a file to upload, and today they would have to copy and format it by hand.

## Proposed outcome

From issue #30 (simplified by the owner on 2026-12-09): "the MVP is run (button or weekly schedule) → tailored resume PDF per vacancy that passed the filters → the user applies by hand." When this is done:

- each vacancy with a *prepared* tailored resume has a **Download PDF** action on the run page, usable on desktop and on a phone; the user then applies through the existing "Open on LinkedIn" button;
- the PDF is rendered on download from the stored tailored resume; nothing extra is stored. It uses the **Modern** template the owner chose: A4, single column, no background or images, open-licensed fonts shipped in the image;
- the PDF holds exactly the tailored resume shown on the page: the header with name and contacts inserted by code verbatim, the sections in the same order, no other text. Added skills appear as ordinary skills, with no "Added" mark (the highlight is for the owner on the run page, vision §9, not for the employer), no "what to learn" notes and no reviewer notes;
- the PDF is ≤ 2 MB with selectable text (NFR-F4), renders the characters of the base resume's language (Latin including Spanish, Cyrillic), and its extracted text keeps the reading order with every word intact (headings, contacts and URLs not split or merged);
- it is available as long as the tailored resume is stored (90 days, NFR-P3); only the owner can download it (NFR-S1);
- tests use synthetic resumes only (NFR-P7).

## Affected users and systems

- Users: the owner (single-user MVP).
- Systems: the web app (run page, a download route), a PDF renderer and its template and fonts in the image, the stored tailored resume (#29, read only).
- Use cases: UC-10 (run page), UC-07 step 8 (reduced to the PDF).

## Constraints

- Vision §9 (never invent experience; added skills highlighted to the owner) and the `resume-rules` skill: the PDF adds no text of its own.
- NFR-F4, NFR-U1 and NFR-U2 (download with one tap on a phone), NFR-U4, NFR-U5 (resume in the base resume's language), NFR-S1, NFR-P1, P3, P5, P6 (resume text is personal data, not logged), NFR-P7.
- ADR-0005 (one image, Python stack); ADR-0007 (retention); no new LLM call is expected (NFR-C2).
- Depends on #29, which is merged.

## Out of scope (deferred after the MVP, by the owner, 2026-12-09)

To be ticketed separately when needed; the use cases and NFRs that describe them are marked deferred in the same PR:

- answers to typical screening questions and a cover note; a separate package page (UC-11);
- the summary email after a run (UC-09);
- marking a vacancy applied or skipped (UC-13), the applied registry and the re-apply period (UC-15, UC-02, UC-07 step 2);
- rejecting an added skill and regenerating (UC-12).

The budget stop (UC-07 A5) is already built in #27.

## Open questions

Carried from the issue's "Open points for the spec", for the owner to decide or hand to the spec:

1. **Section headings** (Summary, Skills, Experience, Education) must be in the resume's language: a Spanish resume gets Spanish headings. Where do they come from: a fixed table per language, or the tailoring output?
2. **Contacts** are items with text and an optional link (email as `mailto:`, URLs as `https://`), built by code from the contacts `strip_contacts` returned in #29, never by the model. Confirm that this is the only source, and what happens when the stored resume has no contacts.
3. **Fonts and licence in the image:** 4 Inter files (~2.4 MB together; only the used glyphs are embedded in each PDF) plus the OFL licence text. Confirm, including the image-size effect and where the licence text is shown.
4. The file name must hold no personal data beyond what the owner chooses. What should it be (for example company and position only)?
5. The renderer library is the spec's choice; the issue's proof of concept used WeasyPrint. Is a library with system packages in the image acceptable, or must the image stay as it is?
