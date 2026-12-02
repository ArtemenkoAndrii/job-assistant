# Intent: Search profile management

| | |
|---|---|
| **Issue** | #26 |
| **Author** | ArtemenkoAndrii (owner); drafted by Claude |
| **Status** | Accepted |
| **Date** | 2026-12-02 |

## Problem

The user has no way to tell Job Finder what they are looking for. Without a search profile (a base resume plus a requirements file) nothing downstream can run: search, filtering and tailoring all start from it. The user also has nowhere to set where summaries and alerts are sent.

## Proposed outcome

From issue #26: "Users manage up to 3 search profiles."

When this is done, the user can:

- create a profile: give it a name (UC-03 step 1) and upload a base resume and a requirements file (.pdf / .txt / .md). The requirements cover salary range, positions, excluded companies, work permit and notice period;
- see a structured preview of what was read from each file before saving, and upload a file again if the preview is wrong (UC-03 step 4, A4);
- get a clear error, with nothing saved, when the limit of 3 profiles is reached, or a file is unsupported, empty or unreadable (e.g. a scanned PDF), or over 5 MB (UC-03 A1–A3);
- activate, deactivate and delete a profile;
- set the notification email in Settings;
- do all of this comfortably on a phone.

## Affected users and systems

- Users: the owner (single-user MVP).
- Systems: the web app, the storage of profiles and uploaded files (personal data), and the LLM provider.
- Use cases: UC-02 (settings, notification email), UC-03 (create a profile, with preview), UC-04 (activate, deactivate, delete).

## Constraints

- Vision §8 and §9: personal data stays minimal and can be deleted.
- NFR-F1 (formats), NFR-F2 (5 MB per file), NFR-F3 (preview within 30 s), NFR-U1 (360 px), NFR-U4 (accessibility), NFR-P3 (retention), NFR-P4 (deletion).
- Accepted ADRs: ADR-0004 (LLM runtime), ADR-0005 (stack), ADR-0007 (storage), ADR-0008 (authentication).
- Consequences of the LLM preview (decision 6):
  - the text of the resume and of the requirements file goes to the LLM provider (NFR-P5, ADR-0004);
  - NFR-P1: store only the extracted fields listed in decision 6, plus the files;
  - cost: one extraction per upload, within the LLM cap (NFR-C2);
  - quality: a small local eval of the extraction on synthetic files (a fictional person, committed). No CI gate, since #25 is deferred.
- The repo is public: no real resumes or personal data in tests or fixtures.

## Out of scope

- Running a profile, now or on schedule (#27, #31).
- Re-apply period in Settings (S5, #30).
- Using the extracted data (filtering is #27).
- Replacing the files of a saved profile (UC-04 A2); to change them the user deletes the profile and creates it again.
- Verifying the notification email: a wrong address is the user's responsibility.

## Decisions (owner)

1. No replacing the files of a saved profile in #26 (UC-04 A2). Re-uploading before saving is in scope.
2. The preview is structured (UC-03 step 4), not plain text.
3. Activation only stores the state; it has no effect until the scheduler (#31) picks it up.
4. Delete removes the profile and its files (NFR-P4). Runs and packages do not exist yet; #27 and #29 must extend the deletion to runs and packages, and carry that item in their checklists.
5. The notification email can be changed; no verification.
6. The preview is produced by an LLM step. On upload, the requirements file becomes structured requirements (positions, stack, seniority, salary range, work mode, locations, excluded companies, visa sponsorship, notice period, relocation, tailoring notes) and the resume becomes contact data (name, email, phone, LinkedIn, location, languages). Missing data stays empty, never guessed. The extracted data is saved with the profile, because the hard filter in #27 will use it. Nothing else is extracted from the resume.

## Open questions

None at the moment.
