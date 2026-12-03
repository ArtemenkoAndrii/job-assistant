# Labeling rules

Source of truth for the labels in `expected.json` (private and synthetic). **Version: v4** — v3 is the rules the owner reviewed the 30 private vacancies under (2026-11-30); v4 (2026-12-03, #27) changes rule 7 only, so private records are relabelled where a posting asks for AI-first development. Change a rule here first, then relabel every affected record.

Labels were made in a review sheet and exported to `expected.json`. In the sheet a missing value is written `n/a`; in `expected.json` it is `null`. In the sheet a stack is one string (`A / B; C`); in `expected.json` it is a list of alternative groups (`[["A", "B"], ["C"]]`).

## General

1. Label only what is in the snapshot (the JSON file). The live page may have changed; if they differ, the snapshot wins. Do not infer and do not use other sites.
2. `n/a` (`null`) means the page gives nothing to fill the field with. Indirect hints are not enough: they also get `n/a`. No field is left blank.
3. The board header wins over the description. If the body contradicts the header, keep the header value, quote the conflict in `evidence` and add a `*_conflict` tag.
4. Title, company and location: exactly as in the header, not normalised.

## Filter fields

5. **Work mode:** `hybrid` / `remote` / `on_site` only when stated outright — a header chip, or the words remote / hybrid / on-site / remoto / híbrido / presencial in the body. «2 days from home» or «hybrid when possible» → `n/a`.
6. **Salary:** only when given by the employer. Glassdoor «Proporcionado por la empresa» counts; «Estimación de Glassdoor» does not. Currency and period only when stated.
7. **Stack:** named technologies only — languages, frameworks, databases, clouds, tools, and AI development tools such as Claude Code, Cursor, GitHub Copilot. **"AI-first development" and "AI SDLC" are stack items** when the posting asks for that way of working (AI as the main way code is written and delivered, not a passing mention of using Copilot); the same two names are used when the requirements file of a profile asks for it (#26, #27). Generic words (microservices, CI/CD, DevOps, cloud-native) are not technologies. Canonical names: Node.js, PostgreSQL, Kubernetes (not K8s), Spring Boot.
8. **Stack required** = technologies in the requirements section («What you bring», «Requirements», «Qué buscamos», «About your skills»). **Stack nice** = items marked nice-to-have / preferred / plus / se valorará, and team-stack lists («Our tech stack», «Con qué trabajamos») that are not in the requirements. If the posting has no split, everything named goes to required.
9. **Alternatives** («AWS, Azure or GCP», «Kotlin, Java, or Node.js») are one item joined by ` / `; separate items are joined by `; `. There is no notation for technologies that are needed together inside an alternative: keep the alternatives flat.
10. **Experience years min:** the smallest total years required for the role («5+ years» → 5, «6-8 years» → 6). Years for a sub-skill («2 years leading teams») only if no total is given.
11. **Seniority:** the highest level word in the title — `junior` / `mid` / `senior` / `lead` (incl. tech lead, team leader) / `staff` / `principal` / `manager`. No level word → `n/a`.
12. **Visa sponsorship:** `yes` / `no` only when the page says so. Relocation help alone is not visa sponsorship.
13. **Required languages:** only languages stated as required, with the level as written (`en: C1`, `es: native`). «Preferred» languages are not required.

## Apply and company fields

14. **Channel:** `linkedin_easy_apply` / `glassdoor_quick_apply` / `employer_site` / `email`. **Apply URL:** the employer URL behind the Apply button (unwrapped from `linkedin.com/safety/go`); `n/a` when the snapshot has none (Glassdoor). **ATS vendor:** from the Apply URL host (Greenhouse, Ashby, Workable, Taleo, Oracle HCM…); `n/a` for a plain careers site or an unknown host.
15. **Job ID and link:** LinkedIn `/jobs/view/<id>`; Glassdoor `jl=<id>`. **Company page URL:** the company link in the header.
16. **Company fields:** from the company block on the vacancy page (LinkedIn «About the company», Glassdoor «Resumen de la empresa»), as written. If the block lacks a value, take it from the vacancy text (e.g. «Founded in 1984», «headquarters in Stockholm»).
17. **Description and company description:** the text cut verbatim from the snapshot. Check only the boundaries: nothing missing at the start or end, no UI text (buttons, «… more», Premium, «Tus cualificaciones») inside.

## Set fields

18. **Dedup group:** the same vacancy under different IDs or boards gets one shared name; otherwise `n/a`.
19. **Tags and evidence** are annotations for analysing results, not fields the model extracts. Fix them only if clearly wrong.

## Search result lists

20. One item per job card, in the order of the snapshot — promoted cards, repeated cards and the cards after «We found more results related to your search…» included.
21. **Job ID:** from the card's job link (Glassdoor `jl=<id>`). LinkedIn cards carry no link, so `n/a` (`null`) — except the selected card, whose id is the `currentJobId` in the page URL of the snapshot.
22. **Title, company and location:** as shown on the card. A title's accessibility suffix such as «(Verified job)» is not part of the title.

## Review

A record becomes ground truth only after a human review: fix wrong values, add a comment if useful, and mark it reviewed (`labeling.method` `llm_draft+human_review` or `human`, with `reviewer` and `reviewed_at`). A disagreement with a rule changes the rule here, for all records.

## Field reference (what the format holds)

| Field | Values |
|---|---|
| `board` | `linkedin`, `glassdoor` |
| `job_id`, `link`, `title`, `company`, `location` | as shown on the page; `location`, `company_page_url` may be `null` |
| `work_mode` | `remote`, `hybrid`, `on_site`, `null` |
| `salary` | `{min, max, currency, period}`; each part `null` when the page does not state it; `period` is `year`, `month`, `day`, `hour` |
| `stack_required`, `stack_nice` | list of OR-groups, all of which must hold: `[["Python"], ["AWS", "GCP"]]`; `null` when none |
| `experience_years_min` | integer or `null` |
| `seniority` | `junior`, `mid`, `senior`, `lead`, `staff`, `principal`, `manager`, `null` |
| `visa_sponsorship` | `yes`, `no`, `null` (not stated) |
| `required_languages` | map language code → level as written, or `null` |
| `channel` | `employer_site`, `linkedin_easy_apply`, `glassdoor_quick_apply`, `email` |
| `apply_url`, `ats_vendor` | `null` when not on the page |
| `dedup_group` | same id for records that are the same vacancy (at least two members) or `null` |
| `tags` | lower-case snake_case labels of the traps a record contains |
| `items` (search records) | list of `{job_id, title, company, location}`, one per card; `job_id` `null` when the card has no job link (rule 21) |
| `labeling` | `method`, `reviewer`, `reviewed_at`, `comment` |

A value the page does not state is `null` (`n/a` in the sheet), never guessed.
