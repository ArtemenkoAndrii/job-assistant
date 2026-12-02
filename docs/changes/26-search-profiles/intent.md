# Intent: Search profile management

| | |
|---|---|
| **Issue** | #26 |
| **Author** | Andrii Artemenko (from issue #26; drafted by Claude) |
| **Status** | Accepted (owner's answers to the open questions, 2026-12-02) |
| **Date** | 2026-12-02 |

## Problem

The user has no way to tell Job Finder what they are looking for. Without a search profile (a base resume plus a requirements file) nothing downstream can run: search, filtering and tailoring all start from it. The user also has nowhere to set where summaries and alerts are sent.

## Proposed outcome

From issue #26: "Users manage up to 3 search profiles."

When this is done, the user can:

- create a profile by uploading a base resume and a requirements file (.pdf / .txt / .md). The requirements cover salary range, positions, excluded companies, work permit and notice period;
- see a text preview of what was read from each uploaded file before saving;
- activate, deactivate and delete a profile;
- have at most 3 profiles;
- set the notification email in Settings;
- do all of this comfortably on a phone.

The preview is structured, as in UC-03 step 4: contacts from the resume; positions, salary, location and exclusions from the requirements file.

## Affected users and systems

- Users: the owner (single-user MVP).
- Systems: the web app, and storage of profiles and uploaded files. Files hold personal data.
- Use cases: UC-02 (settings, notification email), UC-03 (create a profile, with preview), UC-04 (activate, deactivate, delete). Replacing a file (UC-04 A2) is not part of this change.

## Constraints

- Vision §8 and §9: personal data stays minimal and can be deleted.
- NFR-F1 (formats), NFR-F2 (5 MB per file), NFR-F3 (preview within 30 s), NFR-U1 (360 px), NFR-U4 (accessibility), NFR-P3 (retention).
- Accepted ADRs: ADR-0005 (stack), ADR-0007 (storage), ADR-0008 (authentication).
- The repo is public: no real resumes or personal data in tests or fixtures.

## Out of scope

- Running a profile, now or on schedule (#27, #31).
- Re-apply period in Settings (S5, #30).
- Anything that uses the profile content beyond showing a preview.
- Editing a profile or replacing its files (UC-04 A2); to change a file the user deletes the profile and creates it again.
- Verifying the notification email: a wrong address is the user's responsibility.

## Decisions (owner, 2026-12-02)

1. No editing in #26.
2. The preview is structured (UC-03 step 4), not plain text.
3. Activation only stores the state; it has no effect until the scheduler (#31) picks it up.
4. Delete removes the profile and its files only; the cascade to runs and packages comes with the runs.
5. The notification email can be changed; no verification.
