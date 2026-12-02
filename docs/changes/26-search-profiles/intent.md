# Intent: Search profile management

| | |
|---|---|
| **Issue** | #26 |
| **Author** | Andrii Artemenko (from issue #26; drafted by Claude) |
| **Status** | Draft |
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

## Affected users and systems

- Users: the owner (single-user MVP).
- Systems: the web app, and storage of profiles and uploaded files. Files hold personal data.
- Use cases: UC-02 (settings, notification email), UC-03 (create a profile, with preview), UC-04 (activate, deactivate, delete). The issue does not list editing, so whether replacing a file belongs here is an open question.

## Constraints

- Vision §8 and §9: personal data stays minimal and can be deleted.
- NFR-F1 (formats), NFR-F2 (5 MB per file), NFR-F3 (preview within 30 s), NFR-U1 (360 px), NFR-U4 (accessibility), NFR-P3 (retention).
- Accepted ADRs: ADR-0005 (stack), ADR-0007 (storage), ADR-0008 (authentication).
- The repo is public: no real resumes or personal data in tests or fixtures.

## Out of scope

- Running a profile, now or on schedule (#27, #31).
- Re-apply period in Settings (S5, #30).
- Anything that uses the profile content beyond showing a preview.

## Open questions

1. Editing: the issue lists activate, deactivate and delete but not replacing a file, although UC-04 A2 describes it. Is replacing a file in scope for #26?
2. The preview: UC-03 step 4 shows extracted contacts, positions, salary and exclusions, which needs an LLM extraction. Issue #26 says "text preview of uploaded files". Is a plain text preview of each file enough for this issue, with structured extraction later?
3. Activating a profile has no effect until the scheduler exists (#31). Should activation be allowed now, with only the state stored?
4. Deleting a profile removes its runs and packages (UC-04 A3), but none exist yet. Is only the profile and its files deleted for now, with the cascade added when runs arrive?
5. Notification email: UC-01 sets it from the sign-in email on first sign-in. Does #26 only add changing it, and must a changed address be verified?
