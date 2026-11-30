# Labeling rules

Source of truth for the labels in `expected.json` (private and synthetic). The private labels were made under **rules v3** (the owner's «Rules» sheet).

> **TODO (owner):** the full text of rules v3 lives in the owner's «Rules» sheet and was not available when this file was written. Paste it below the field reference, then remove this note. Nothing in the loader depends on it.

## Field reference (what the format holds)

| Field | Values |
|---|---|
| `board` | `linkedin`, `glassdoor` |
| `job_id`, `link`, `title`, `company`, `location` | as shown on the page; `location`, `company_page_url` may be `null` |
| `work_mode` | `remote`, `hybrid`, `on_site`, `null` |
| `salary` | `{min, max, currency, period}`; each part `null` when the page does not state it; `period` is `year`, `month`, `day`, `hour` |
| `stack_required`, `stack_nice` | list of OR-groups, all of which must hold: `[["Python"], ["AWS", "GCP"]]`; `null` when none |
| `experience_years_min` | integer or `null` |
| `seniority` | `junior`, `mid`, `senior`, `lead`, `staff`, `principal`, `null` |
| `visa_sponsorship` | `yes`, `no`, `null` (not stated) |
| `required_languages` | map language code → level as written, or `null` |
| `channel` | `employer_site`, `linkedin_easy_apply`, `glassdoor_quick_apply` |
| `apply_url`, `ats_vendor` | `null` when not on the page |
| `dedup_group` | same id for records that are the same vacancy (at least two members) or `null` |
| `tags` | lower-case snake_case labels of the traps a record contains |
| `labeling` | `method`, `reviewer`, `reviewed_at`, `comment` |

A value the page does not state is `null` (`n/a` in the sheet), never guessed.
