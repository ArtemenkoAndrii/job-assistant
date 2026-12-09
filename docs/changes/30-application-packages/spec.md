# Spec: Tailored resume as a downloadable PDF

| | |
|---|---|
| **Issue** | #30 |
| **Intent** | [intent.md](intent.md) |
| **Status** | Accepted |
| **Date** | 2026-12-09 |

<!-- Written with the writing-specs skill; policy skills: security-privacy, cost-guard, mobile-first-ux, resume-rules. -->

## Related ADRs

- ADR-0005 (application stack): names **WeasyPrint** for the tailored resume PDF and lists its system libraries (Pango) in the runtime image; the spec follows it. Its own negative consequence (larger image, slower cold start) is handled in *Design* (lazy import) and checked in the plan.
- ADR-0007 (data and file storage): the resume stays in Firestore with its 90-day expiry; the PDF is not stored, so no new collection, bucket path or TTL.
- ADR-0008 (user authentication): the download route is behind the same IAP and owner check as every page (NFR-S1).
- ADR-0013 (origin check): applies to unsafe methods; the download is a `GET` that changes nothing, so no new check.
- ADR-0004 (agent runtime): no new LLM step.

No contradiction with an accepted ADR was found.

## Requirements

### Functional

| ID | Requirement | Use case |
|---|---|---|
| R1 | A vacancy whose tailored resume is *prepared* (truthful, stored, not expired) has a **Download PDF** action on the run page; a vacancy in any other state has none. | UC-10 |
| R2 | The PDF is rendered on each download from the stored resume (`StoredResume.resume` and `.contacts`); nothing new is stored. It works for every stored prepared resume, including those made before #30. | UC-07 step 8 |
| R3 | The PDF holds exactly the tailored resume: header (name, headline, contacts), then Summary, Skills, Experience, Education and the resume's other sections, in that order, each only when it has content. No other text: no "Added" mark, no "what to learn" notes, no reviewer notes, no vacancy or employer data, no generated-by line. | UC-07 step 8 |
| R4 | Added skills appear in the Skills section as ordinary skills. The skills section of the PDF is the stored groups in order; an added skill that is not in any group is appended, unlabelled, after the groups. Nothing marks which skills were added. | UC-07 step 6 |
| R5 | Contacts come only from `StoredResume.contacts`, inserted by code verbatim and in stored order, never from the model. An email is linked with `mailto:`, a URL with its own address (`https://` added when it has no scheme), a phone is plain text. With no contacts the header shows the name and headline only; that is not an error. | UC-07 step 8 |
| R6 | The four fixed section headings are English (Summary, Skills, Experience, Education), whatever the resume's language; the resume text, and the titles of its other sections, stay in the base resume's language. | UC-07 step 8 |
| R7 | The layout is the **Modern** template chosen by the owner (issue #30): A4, one column, no background, no images, contacts in the body (not in page headers or footers), no tables or icons, Inter fonts embedded, one accent colour, dates and location right-aligned on the role line, page number `n / N` bottom right. | UC-07 step 8 |
| R8 | The response is an attachment named `<Name> - <Company> - <YYYY-MM-DD>.pdf`, the date being the UTC day the resume was prepared (`created_at`), so repeated downloads give the same name. The name goes only into `Content-Disposition`, never into the URL or a log. A missing name or company is left out with its separator; with neither, the name is `Resume - <YYYY-MM-DD>.pdf`. | UC-10 |
| R9 | Only the owner can download. A run, vacancy or resume that does not exist, does not match, is not *prepared* or has expired gets a plain 404 with no resume content. | UC-10 |
| R10 | The text of the PDF keeps the reading order and every word intact: headings, contacts and URLs are not split or merged. The renderer produces no letter-spacing on headings, no line wrap inside a contact, and loads its fonts from the shipped files. | UC-07 step 8 |

### Non-functional

- NFR-F4: ≤ 2 MB, text-selectable; characters of Latin (including Spanish) and Cyrillic render (Inter covers them).
- NFR-U1, NFR-U2: the action is usable at 360 px and downloads with one tap; NFR-U4: accessible name and contrast; NFR-U5 (updated by the intent PR): text in the base resume's language, fixed headings English.
- NFR-S1: authenticated route; NFR-P1, P3, P5, P6: no new stored data, the PDF lives as long as the resume (90 days), nothing is sent to the LLM, no resume text or file name in logs; NFR-P7: synthetic resumes in tests.
- NFR-S7: the new dependency is audited by `scripts/audit.sh`. NFR-C1, C2: no new cost beyond the image size (see *Cost*).

## Acceptance criteria

- **AC1** — Given a run page with a vacancy whose resume is *prepared*, when the page renders, then the vacancy shows a "Download PDF" link to its PDF.
- **AC2** — Given vacancies whose resume is *not truthful*, *failed*, *skipped by limit*, not reached, or expired and removed, when the page renders, then none shows a "Download PDF" link and each keeps its existing one-line note.
- **AC3** — Given a prepared resume, when the owner requests its PDF, then the response is `200`, `application/pdf`, starts with `%PDF`, and is ≤ 2 MB (R1, R2).
- **AC4** — Given a prepared resume stored in the shape #29 wrote (a stored document that predates this change), when its PDF is requested, then it renders without any migration (R2).
- **AC5** — Given a synthetic resume with every section, when the PDF text is extracted with `pypdf`, then it contains the name, headline, every contact, the four English headings, and every role, employer, period, bullet, skill, education entry and other-section item of the stored resume, and nothing else except the page numbers (`n / N`) (R3).
- **AC6** — Given a resume with added skills, reviewer issues and "what to learn" notes, when the PDF text is extracted, then none of the stored `why_needed`, `what_to_learn` or reviewer issue notes appears, no "Added:" label appears (ordinary words such as "Added" in a bullet are allowed), and each added skill appears in the Skills section; an added skill missing from the groups is appended unlabelled (R3, R4).
- **AC7** — Given the extracted text, then the headings appear in the order Summary, Skills, Experience, Education, each word whole (no `S U MMARY`), and the sections that are empty are absent (R3, R10).
- **AC8** — Given contacts including an email, a phone and URLs with a hyphen in the address and one without a scheme, when the PDF is made, then each contact text is extracted whole and in stored order, the email links to `mailto:`, the schemeless URL to `https://…`, the phone has no link; and the PDF's links are exactly these (R5, R10).
- **AC9** — Given a stored resume with no contacts, when the PDF is made, then it succeeds and its header holds the name and headline only (R5).
- **AC10** — Given a Spanish resume and a Cyrillic resume, when their PDFs are made, then the body text is extracted unchanged, the headings are the English ones, and the fonts are embedded (R6, NFR-F4).
- **AC11** — Given the PDF, then it is A4 (595 × 842 pt), has no images, the page number reads `n / N` on every page, and a resume long enough for two pages gives two pages with no heading as the last line of a page (R7).
- **AC12** — Given a resume prepared on 2026-12-09 for the company "Acme" with name "Alex Sample", when it is downloaded on any day, then `Content-Disposition` is `attachment` with the filename `Alex Sample - Acme - 2026-12-09.pdf` (as `filename*=UTF-8''…` with an ASCII `filename` fallback); a name or company with `/ \ " : * ? < >`, newlines or control characters gives a safe name with those removed and at most 150 characters; a missing name gives `Resume - Acme - 2026-12-09.pdf`; two downloads give the same name (R8).
- **AC13** — Given a download, then the URL holds only the run and vacancy ids, the response has `Cache-Control: private, no-store` and `X-Content-Type-Options: nosniff`, and no log record of the request holds the name, the company or any resume text (R8, NFR-P6).
- **AC14** — Given a request without a valid session, when any PDF is requested, then it is refused as every other route (NFR-S1); given an unknown run, a vacancy of another run, a resume that is not *prepared*, or one past `expire_at` still present in storage, then the response is `404` with no resume content (R9).
- **AC15** — Given the run page at 360 px and at 1280 px, then the "Download PDF" link is visible with the disclosure closed, needs no horizontal scrolling, is at least 44 × 44 px, has an accessible name that includes the vacancy title, and passes the automated accessibility check (NFR-U1, U2, U4).
- **AC16** — Given the built image, when the CI smoke test runs, then the image renders a PDF from a synthetic resume (fonts and system libraries present) and `scripts/test.sh` makes no network call (NFR-M5).
- **AC17** — Given a failure while rendering, when a download is requested, then the owner gets a plain error page with no resume content and the log holds only the run id, the vacancy id and the exception type.
- **AC18** — Given a profile deleted, then its resumes are gone (existing cascade) and its PDFs can no longer be downloaded; no extra data needs deleting (NFR-P4).

## Design

**Components** (new code in `apps/jobfinder/src/jobfinder/`):

- `pdf/resume_pdf.py` — `render_resume_pdf(stored: StoredResume) -> bytes`: builds a plain template context, renders `resume.html.j2` and `modern.css` with WeasyPrint, returns the bytes. `pdf/filename.py` — `download_name(stored, company) -> str`. Both are pure and tested without the web layer.
- `pdf/resume.html.j2`, `pdf/modern.css`, `pdf/fonts/Inter-{Regular,Medium,SemiBold,Bold}.otf` and `pdf/fonts/OFL.txt` (the licence next to the fonts). The template and stylesheet are the issue's reference source; the stylesheet is a separate file, loaded with `base_url` set to `pdf/`, so autoescape never touches it. They ship inside the package.
- `web/runs.py` (or a small `web/resume_pdf.py` router) — `GET /runs/{run_id}/vacancies/{vacancy_id}/resume.pdf`, a plain `def` route (rendering is CPU work and runs in the thread pool).
- `web/run_view.py` and `_run_body.html` — `VacancyRow.resume_pdf_link` (set only with a prepared resume), the button.

**Template context.** `lang` is `en` (the default; text language is not detected). `labels` is a fixed English table. `r` is built from `StoredResume.resume`: skill groups with empty item lists dropped, added skills merged by R4 (compared with `normalize_text`, as the run page does), the education line from qualification and institution. `contacts` is a list of `{text, href}` built by code from `StoredResume.contacts`: `EMAIL` → `mailto:`, `URL` → the address, `https://` prefixed when it has no scheme (only `http` and `https` can occur: the contact patterns match nothing else), `PHONE` → no link. `other_sections` keep their stored titles.

**Download flow.** Look up the run, then the vacancy (`vacancy.run_id` must equal the run), then `StoredResume` by `vacancy.resume_id`; require `vacancy.resume_status == PREPARED`, `stored.truthful`, `stored.resume` not `None`, and `expire_at` in the future (the TTL removal lags, so the check is explicit). Otherwise 404. Render, then respond with `Content-Type: application/pdf`, `Content-Disposition` (R8), `Cache-Control: private, no-store`, `X-Content-Type-Options: nosniff`. The company comes from the vacancy; the date from `stored.created_at` in UTC.

**File name.** `<Name> - <Company> - <YYYY-MM-DD>.pdf`; each part is stripped of control characters and `/ \ : * ? " < > |`, whitespace collapsed, the whole name cut to 150 characters before the extension; an empty part is dropped with its separator. The header uses RFC 6266 `filename*` plus an ASCII-folded `filename`.

**Pitfalls from the proof of concept, each with a test:** no `letter-spacing` on headings (AC7); `white-space: nowrap` on each contact (AC8); the stylesheet passed unescaped or loaded as a file (AC10: a font that silently fell back would show as a missing embedded font); `base_url` set so the `@font-face` files load (AC10, AC16).

**Image.** The runtime stage installs the same WeasyPrint libraries as the dev container (`.devcontainer/Dockerfile`: `libpango-1.0-0 libpangoft2-1.0-0 libharfbuzz-subset0`; HarfBuzz subsetting embeds only the used glyphs of each font), with `--no-install-recommends` and apt lists removed; `weasyprint` is added with `uv add` and `uv.lock` committed. WeasyPrint is imported on the first download, not at start-up, so the cold start is unaffected. The four Inter files (~2.4 MB) are committed with the OFL text; their source release and checksums are recorded in the plan. The owner downloads the fonts on the host and commits them (the dev container firewall blocks GitHub releases, ADR-0005); the plan makes this an explicit owner step.

**Not stored, not cached.** No PDF is written to disk or to the bucket, and none is cached in memory between requests.

## Security, privacy and cost

- **Security:** one new route, a `GET` behind the existing IAP and owner check (NFR-S1); the ids in the path are looked up, never used as paths. All text goes through Jinja2 autoescape; the stylesheet and fonts are fixed files, not built from data. The template never fetches anything: no remote fonts, images or URLs are loaded while rendering (links are annotations only); `url_fetcher` is set to refuse everything except the shipped files, so a stored string can never make the server fetch an address. No LLM tool, no secret, no outbound domain; the dev container needs no new domain (the Pango libraries and the Python package install at image build, the fonts come in with the repo). New dependency: WeasyPrint and its pure-Python dependencies, BSD-licensed and audited by `scripts/audit.sh` (NFR-S7); Pango is a system package of the base image's distribution.
- **Privacy:** no new stored field. The PDF is generated on request from data already held (name, contacts, resume text), returned to the owner and discarded; it lives only as long as the stored resume (90 days, NFR-P3) and goes with the profile (NFR-P4, AC18). Nothing goes to the LLM (NFR-P5). The file name carries the owner's name and the company, only in a response header (AC12, AC13); no log holds it or any resume text (NFR-P6). The PDF's own metadata (title and author) holds the name only. Tests use synthetic resumes (NFR-P7); the fonts and template contain no personal data.
- **Cost:** no LLM call: +$0 per run (≈ $0/month on the weekly schedule). Cloud: the image grows by about 2.4 MB of fonts plus the Pango and WeasyPrint libraries (tens of MB, ADR-0005); a download is a few seconds of CPU on the existing Cloud Run service, far inside the free tier, and Artifact Registry storage grows by cents at most. NFR-C1 and C2 are unaffected.

## UX

- **Where:** in each matched vacancy that has a prepared resume, a **Download PDF** button sits with the other vacancy actions, visible with the *Tailored resume* disclosure closed, next to "Open on LinkedIn". It is a link to the PDF route with the `download` attribute, styled as a secondary button, at least 44 × 44 px, with the vacancy title in its hidden accessible name, as "Open on LinkedIn" already does.
- **360 px:** the two buttons wrap onto separate lines inside the vacancy card; no horizontal scrolling. **1280 px:** they sit side by side. One tap downloads (NFR-U2); on a phone the browser's own download or viewer opens the file.
- **States:** a vacancy without a prepared resume shows no button, only its existing one-line note (not truthful, failed, not prepared this run, expired). An expired or missing resume at request time gives a plain "Not found" page. A rendering failure gives the error page, with no content; the user can retry. No loading state: the file is made in a few seconds, and the browser shows its own download progress.
- **PDF:** English headings (Summary, Skills, Experience, Education); resume text as stored. No preview on the page: the disclosure already shows the same text.

## Flagged concerns

1. **Rendering time and memory on Cloud Run.** WeasyPrint on a two-page resume took a fraction of a second in the proof of concept on a developer machine, but the Cloud Run instance's memory and CPU are small. Proposed: the plan measures the render time and peak memory in the built image under the real limits and raises the limit in `infra/app` only if needed (the owner approves any cost change). Decides: owner.
2. **Image size and cold start** (ADR-0005 negative consequence). Proposed: lazy import (above) and the plan measures the cold start against NFR-A1 (≤ 10 s). Decides: owner if it fails.
3. **Resume language is not stored** (owner accepted as stated). `lang` is fixed to `en`, so a Cyrillic or Spanish PDF is not tagged with its language (affects screen readers and ATS language hints, not the text). Proposed: accept for the MVP; detecting or storing the language is a later change. Decides: owner.
4. **Other sections' titles** (owner accepted as stated) come from the resume, so they are in its language (for example "Idiomas") next to the four English headings. This follows the decision "fixed headings English"; stated here so it is not read as an omission. Decides: owner, if unwanted.
5. **Font files in the repo** (~2.4 MB binary, licence OFL) were accepted by the owner in the intent; the plan records the exact release and checksums.

## Out of scope

- Answers to screening questions, cover note, a package page, the summary email, applied / skipped marks, the applied registry and the re-apply period, rejecting an added skill and regenerating (UC-09, UC-11–UC-13, UC-15, UC-12): deferred after the MVP.
- Storing or caching the PDF; a preview on the page; choosing another template; editing the resume.
- Language detection and other languages' headings.
- Anything about the vacancy or the employer inside the PDF.
