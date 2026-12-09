# Architecture

| | |
|---|---|
| **Status** | v1: consolidates ADR-0004 to ADR-0016 and the learnings from the walking skeleton (#22, §10) |
| **Date** | 2026-11-28 |
| **Issues** | #14 (draft), #23 (v1) |
| **Inputs** | [Vision](vision.md), [use cases](requirements/use-cases.md), [NFR](requirements/nfr.md), [ADRs](adr/README.md); spikes: [browser flows](spikes/browser-flows.md), [LLM cost](spikes/llm-cost.md), [application channels](spikes/application-channels.md) |

This page shows how the pieces fit. The decisions and their reasons are in the ADRs it links to. If this page and an ADR disagree, the ADR wins, and this page is fixed.

## 1. Context (C4 level 1)

```mermaid
flowchart LR
    user(["User<br/>laptop or phone"])
    jf["<b>Job Finder</b><br/>finds vacancies, researches employers,<br/>prepares application packages"]
    google["<b>Google sign-in</b><br/>(IAP)"]
    a1["<b>Browser MCP (A-1)</b><br/>Playwright MCP on the home server,<br/>logged in to LinkedIn and Glassdoor,<br/>behind Cloudflare Access"]
    boards["<b>LinkedIn, Glassdoor,<br/>company websites</b>"]
    llm["<b>OpenAI</b><br/>models and web search"]
    gmail["<b>Gmail API</b><br/>dedicated sender account"]

    user -- "signs in" --> google
    google -- "verified identity" --> jf
    user -- "profiles, packages, marks applied" --> jf
    jf -- "read-only tool calls<br/>(MCP over HTTPS, service token)" --> a1
    a1 -- "pages, as the user" --> boards
    jf -- "prompts, extracted data, resume" --> llm
    llm -. "web search: dossier facts, never A-1" .-> boards
    jf -- "summary and alerts" --> gmail
    gmail --> user
    user -. "applies manually;<br/>logs in to A-1 manually" .-> boards
```

| External system | Job Finder uses it for | Trust | ADR |
|---|---|---|---|
| Google sign-in via Identity-Aware Proxy | Owner-only access to the web app | Identity verified twice: by IAP, and by the app checking IAP's signed JWT | [0008](adr/0008-user-authentication.md) |
| A-1 Browser MCP | Reading job boards with the owner's sessions | Its output is **untrusted** (prompt injection). The token allows code execution in A-1's browser, so only `worker` holds it | [0011](adr/0011-browser-automation-policy.md) |
| LinkedIn, Glassdoor | Vacancies, read only, through A-1 | Never contacted directly | [0011](adr/0011-browser-automation-policy.md) |
| LinkedIn, Glassdoor, company sites, news, salary and review sites | Employer signals for the dossier, read only, through OpenAI's hosted web search — never through A-1 | Never contacted directly | [0016](adr/0016-employer-research-web-search.md) |
| OpenAI | Models for browsing tasks and text steps; web search for the dossier | Receives the resume only in steps that need it; `store=false` | [0004](adr/0004-agent-runtime.md), [0016](adr/0016-employer-research-web-search.md) |
| Gmail API (dedicated sender account) | Summary and alert emails | A token that can only send; no resume content in messages | [0010](adr/0010-email-delivery.md) |

Out of scope:
- operating A-1 and logging in to job boards (the owner does both on A-1);
- submitting applications (#32).

## 2. Containers (C4 level 2)

All of this runs in the GCP project `job-finder`, `us-central1`. Web app and worker share **one container image** with two entry points ([ADR-0005](adr/0005-application-stack.md), [ADR-0006](adr/0006-hosting.md)).

```mermaid
flowchart TB
    user(["User"])

    subgraph gcp["GCP project job-finder (us-central1)"]
        web["<b>jobfinder-web</b><br/>Cloud Run service, IAP<br/>UI + API, interactive LLM steps"]
        sched["<b>Cloud Scheduler</b><br/>hourly tick at :30"]
        worker["<b>jobfinder-worker</b><br/>Cloud Run job, ≤ 2 h, no retries<br/>one run per execution"]
        fs[("<b>Firestore</b><br/>settings, profiles, runs, vacancies,<br/>dossiers, packages, applied,<br/>cost ledger, counters, run lease")]
        gcs[("<b>Cloud Storage</b><br/>uploads, resume PDFs")]
        sm[["<b>Secret Manager</b><br/>A-1 URL and token, OpenAI key,<br/>email sender, owner email"]]
    end

    a1["A-1"]
    llm["OpenAI"]
    gmail["Gmail API"]

    user -- "HTTPS via IAP" --> web
    web --> fs
    web --> gcs
    web -- "preview, regenerate" --> llm
    web -- "Run now: queue run,<br/>start job execution" --> worker
    sched -- "start job execution" --> worker
    worker --> fs
    worker --> gcs
    worker --> a1
    worker --> llm
    worker --> gmail
    web -. reads .-> sm
    worker -. reads .-> sm
```

| Container | Responsibility | Key rules |
|---|---|---|
| **jobfinder-web** (Cloud Run service) | All pages and API (UC-01–05, 10–15); resume a blocked run, re-enable a board (UC-08). Interactive LLM steps outside the run queue: extraction preview (UC-03), regenerate answers (UC-11 A1), regenerate and re-review a resume (UC-12) | IAP in front; the app verifies the IAP JWT and the owner email on every route except `/health` (ADR-0008). CSRF: `Origin` must equal `https://` + the request's `Host` (ADR-0013). Starts the worker through the Cloud Run Admin API. Scales to zero; cold start ≤ 10 s (NFR-A1; measured 4.0 s) |
| **jobfinder-worker** (Cloud Run job) | Executes one queued run end to end (UC-07), then notifies | Takes the run lease, renews it, stops if it is lost; one run per execution, so every run fits the 2 h timeout (ADR-0007). The only workload with the A-1 token |
| **Cloud Scheduler** | Starts the worker every hour at :30 | The worker decides which profiles are due (NFR-R1). A blocked run waits for its next slot, so there is no retry loop (NFR-A2) |
| **Run queue** | No separate service: `runs` documents with status `queued` plus the lease document `locks/worker` | Oldest queued run first; no duplicate queueing per profile; the kill switch drops queued runs (UC-14) |
| **Firestore** | All structured data | TTL on `expire_at`; planned indexes; daily backups kept 7 days; deny-all client rules (ADR-0007) |
| **Cloud Storage** | Uploads and generated PDFs | Private; `packages/pending/` deleted after 90 days, `packages/applied/` kept; soft delete 7 days |
| **Secret Manager** | A-1 URL, id and secret, OpenAI key, `email-sender`, owner email | Values added by the owner, never in the repo, CI or Terraform state (ADR-0009); `worker` reads A-1, OpenAI and email sender, through the Secret Manager API when a run needs them (not injected into Cloud Run, #71); `web` reads OpenAI and the owner email (ADR-0006, ADR-0008, ADR-0010) |

## 3. Application components

One Python package, `jobfinder` ([ADR-0005](adr/0005-application-stack.md)). The diagram shows logical components: most map to a folder (`web`, `pipeline`, `browser`, `llm`, `storage`, and `notify` from ADR-0010); agent tasks live in `pipeline`, the run guard in `pipeline` and `browser`; `domain` holds the shared models and `worker` the entry point. The tailored resume PDF is rendered on download by the `pdf` package (WeasyPrint, template and fonts shipped in the image; nothing is stored, #30).

```mermaid
flowchart LR
    subgraph app["jobfinder"]
        web["web<br/>FastAPI, Jinja2, htmx"]
        orch["pipeline<br/>orchestrator, steps"]
        agents["agent tasks<br/>search, vacancy, employer"]
        bg["browser<br/>BrowserGateway"]
        lg["llm<br/>LLM gateway"]
        notify["notify<br/>Notifier + channels"]
        store["storage<br/>repositories"]
        guard["run guard<br/>kill switch, budget, limits"]
    end
    a1["A-1"]
    llm["OpenAI"]
    gmail["Gmail API"]
    fs[("Firestore / GCS")]

    web --> store
    web --> lg
    orch --> agents
    orch --> lg
    orch --> notify
    orch --> store
    orch --> guard
    agents --> bg
    agents --> lg
    bg --> guard
    lg --> guard
    bg --> a1
    lg --> llm
    notify --> gmail
    store --> fs
```

| Component | Responsibility | ADR |
|---|---|---|
| **pipeline** | UC-07 steps in order; statuses per vacancy; continues past single failures; scopes a block to the board or source where it happened. In search runs navigation is code and the model only reads page text. The tailor and review phase (steps 6–7, #29) is plain code over two toolless steps: the base resume is read from the profile's file once per run, contact data is removed by code before any prompt and put back into the stored resume's header, code guards check invented experience and added skills before each review, and the orchestrator counts the rework rounds | [0004](adr/0004-agent-runtime.md), [0011](adr/0011-browser-automation-policy.md), [0015](adr/0015-code-driven-navigation-in-search-runs.md) |
| **agent tasks** | Short Pydantic AI agents with fresh context, typed output and `UsageLimits`. Search runs use single-call reading steps without tools; agent browsing with gateway tools (search 40 tool calls; vacancy 20) is not used there and is reviewed in #38. Employer research (the dossier) is not agent-browsing either: it is the provider's own hosted `WebSearch` tool only, no `BrowserGateway` access, at most two requests per employer, each capped to one search by the provider itself | [0004](adr/0004-agent-runtime.md), [0015](adr/0015-code-driven-navigation-in-search-runs.md), [0016](adr/0016-employer-research-web-search.md) |
| **browser / BrowserGateway** | The only path to A-1, over one MCP session. Allowed tools: navigate, snapshot, find, click, back, tabs, wait; no typing, forms, uploads or JavaScript. Enforces URL provenance, the click allowlist, limits and pace, and stop triggers after every result. Redacts owner identifiers. The employer dossier never calls this component — it is reached entirely through the LLM gateway's hosted web search | [0011](adr/0011-browser-automation-policy.md), [0016](adr/0016-employer-research-web-search.md) |
| **llm / LLM gateway** | Model registry per step (Luna for most steps, including `tailor-resume`; Sol for `review-resume`); cost per step from usage × price table, including a flat per-call fee for the provider's hosted `WebSearch` tool, charged per actual tool call made in the response; budget guard against the monthly cap using each task's worst case; `store=false` | [0004](adr/0004-agent-runtime.md), [0016](adr/0016-employer-research-web-search.md) |
| **notify** | Typed events (RunSummary, RunBlocked, RunStopped, RunFailed, BudgetAlert, RestrictionNotice; every run-level problem notifies, ADR-0014) → `Notifier` → enabled `NotificationChannel`s. MVP: `EmailChannel` (Gmail API, `gmail.send`); later e.g. Telegram | [0010](adr/0010-email-delivery.md), [0014](adr/0014-run-problem-notifications.md) |
| **storage** | Repository interfaces; Firestore and GCS implementations; in-memory fakes for tests. Nothing else imports a Google client | [0007](adr/0007-data-storage.md) |
| **run guard** | Checked before each step and browser call: kill switch, LLM budget, daily page loads per board, paused boards | NFR-O3, NFR-B5 |
| **web** | Pages, htmx fragments, IAP JWT dependency, Origin check | [0005](adr/0005-application-stack.md), [0008](adr/0008-user-authentication.md) |

## 4. A run, step by step

```mermaid
sequenceDiagram
    autonumber
    participant S as Scheduler / Run now
    participant W as Worker
    participant F as Firestore / GCS
    participant B as BrowserGateway
    participant A as A-1
    participant L as LLM gateway
    participant N as Notifier

    S->>W: start job execution
    W->>F: take lease, mark crashed runs failed, pick oldest queued run
    loop each board (LinkedIn, Glassdoor)
        W->>L: search task (agent loop)
        L-->>W: tool call
        W->>B: navigate / snapshot / click
        B->>A: MCP call (pace 1–5 s, limits, provenance)
        A-->>B: page
        B-->>W: redacted text, or BrowserBlocked (skip this board)
    end
    W->>F: vacancies, dedupe vs history and applied registry
    W->>L: hard filter
    Note over W,A: read vacancy: targeted snapshot, extract, judge fit (code-driven navigation, ADR-0015)
    W->>L: employer-search (≤2), dossier-synthesis (≤2 per company — no browser call, ADR-0016)
    W->>L: re-filter, tailor (Luna), review (Sol, ≤ 2 rework rounds); ≤ 5 resumes per run, contacts removed before and added back by code (#29)
    W->>F: PDF upload, package, run completed (cost per step)
    W->>N: RunSummary / RunBlocked / alerts
    N-->>W: delivery result per channel (recorded on the run)
    W->>F: release lease
```

- A login prompt, challenge or restriction skips **that board** for the rest of the run. The run is *blocked* only if every board is blocked or A-1 is unreachable (ADR-0011 §6, UC-07 A3/A4). A login prompt or restriction notice always emails, a challenge that skips one board among several does not, and a blocked, budget-stopped or crashed run emails the owner (ADR-0011 §6, ADR-0014).
- The run guard is checked before each step: the kill switch stops a run within 1 minute (NFR-O3); the budget guard stops it with *stopped: budget* (NFR-C4).

## 5. Data

The collections, indexes and retention rules are in [ADR-0007](adr/0007-data-storage.md). In short:

| Data | Personal | Retention |
|---|---|---|
| Settings (notification email, re-apply period, kill switch, paused boards) | email | until deleted |
| Profiles with the two uploaded files and extracted fields | **resume** | until the profile is deleted (immediate) |
| Runs, vacancies, cost ledger, counters | — | 12 months |
| Dossiers (employer facts) | — | 90 days unless applied |
| Tailored resumes (`resumes`: content, added skills, header with the base resume's contacts, reviewer notes) | **resume content, contacts** | 90 days unless applied; deleted with the profile |
| Packages and resume PDFs not applied to | **resume content** | 90 days |
| Applied registry and its packages | links | until the owner deletes them |
| Logs and agent step traces | no resume text | 30 days (NFR-P3, NFR-P6) |

## 6. Trust boundaries and cross-cutting concerns

| Concern | Approach | ADR / NFR |
|---|---|---|
| Access | IAP plus the app's own JWT and owner-email check; fail closed; dev-mode identity refused on Cloud Run; `Origin == Host` on state-changing requests | 0008, 0013, NFR-S1 |
| Prompt injection | Readers (browsing agents) have only read tools and no personal data; writers (tailor, review) have no browser; typed outputs; URL provenance | 0011 §7, NFR-S6 |
| Secrets | Secret Manager only; values added by the owner; each workload reads only its own | 0006, 0009, NFR-S2 |
| Deployment boundary | Whoever deploys code acts as the app; only reviewed code on `main` deploys; CI has no project IAM rights except the Cloud Run IAM-policy permissions it needs for the invoker bindings (project level, because Cloud Run has no resource-name IAM conditions) | 0003, 0009, 0012 |
| Personal data | Minimal storage; TTL and explicit deletion; no resume in logs, traces or notifications | 0007, 0010, NFR-P1–P6 |
| Cost | Hosting ≈ $0–0.20/month; LLM cap $10 with a budget guard; the LLM budget, not hosting, limits run frequency | 0004, 0006, NFR-C1–C5 |
| Being a polite guest | Limits, pace, stop triggers and exit criteria in `BrowserGateway` | 0011, NFR-B1–B7 |
| Testability | Fakes for LLM (Pydantic AI test models), MCP (`ReplaySession` and `replay_transport` in `jobfinder.evals`, #24), storage and notification channels; no test reaches OpenAI, A-1, GCP or Gmail. Eval data: `evals/synthetic` (hand-written, in git, used by CI) and `evals/private` (real recordings, gitignored, owner's machine only; NFR-P7) | 0004, 0005, NFR-M5 |

## 7. Deployment

```mermaid
flowchart LR
    dev["Dev container<br/>(no cloud credentials)"] -- "PR" --> gh["GitHub<br/>ruleset: PR + ci check"]
    gh -- "push to main:<br/>deploy.yml via WIF" --> app["infra/app<br/>Cloud Run service, job,<br/>scheduler, indexes"]
    owner(["Owner in Cloud Shell"]) -- "after merge" --> platform["infra/platform<br/>IAM, Firestore, bucket,<br/>secrets, WIF, budget"]
    app --> gcp["GCP project job-finder"]
    platform --> gcp
    gcp -- "Cloudflare Access" --> home["Home server: A-1"]
```

- **Two Terraform layers** ([ADR-0009](adr/0009-infrastructure-as-code.md)):
  - `infra/platform`: IAM, data, secrets, WIF, budget. Applied by the owner from Cloud Shell; its state is owner-only.
  - `infra/app`: Cloud Run service and job, scheduler, indexes. Applied by CI on `main` through WIF.
- **CI identities:**
  - `app-plan`: read-only, for PR plans and the weekly drift check (viewer roles plus a custom index-viewer role).
  - `deployer`: only `deploy.yml` on a push to `main`. No data, secret or billing rights; the only IAM right is setting the IAM policy of Cloud Run resources (ADR-0012).
- **Outside Terraform** (manual steps, recorded in the runbook):
  - creating the project, linking billing and adding Firebase (ADR-0009);
  - the email sender's Personal-mode project (ADR-0010);
  - the IAP OAuth client (ADR-0008);
  - secret values.

The steps, in order, are in [docs/runbooks/bootstrap.md](runbooks/bootstrap.md). The Environment variables (`production` and `plan`) that `app-plan.yml`, `drift.yml` and `deploy.yml` read are listed there; until they are set, the workflows end green with "bootstrap not done".

## 8. Decision log

| Question | Decision | ADR |
|---|---|---|
| Records of decisions; dev environment; branching | ADRs in the repo; dev container with firewall and Claude Code sandbox; trunk-based with squash-merged PRs | [0001](adr/0001-record-architecture-decisions.md), [0002](adr/0002-dev-environment.md), [0003](adr/0003-branching-strategy.md) |
| Agent runtime, provider, models | Pydantic AI, OpenAI, loop in the worker; Luna for most steps, Sol for review | [0004](adr/0004-agent-runtime.md) |
| Stack | Python 3.14, uv, FastAPI + Jinja2 + htmx 2 + Pico, WeasyPrint, one image | [0005](adr/0005-application-stack.md) |
| Hosting | Cloud Run service + job, hourly Scheduler tick, own project, `us-central1` | [0006](adr/0006-hosting.md) |
| Data | Firestore + private bucket, TTL, backups, lease | [0007](adr/0007-data-storage.md) |
| Sign-in | IAP on Cloud Run + app-side JWT check | [0008](adr/0008-user-authentication.md) |
| Infrastructure | Terraform platform/app layers, WIF, one environment | [0009](adr/0009-infrastructure-as-code.md) |
| Notifications | `Notifier` with channels; email via a dedicated Gmail, Personal mode | [0010](adr/0010-email-delivery.md) |
| Browser policy | Allowlists, limits, stop triggers per board, exit criteria | [0011](adr/0011-browser-automation-policy.md) |
| Deployer's Cloud Run IAM right | Project level, without a condition (supersedes that scope in ADR-0009) | [0012](adr/0012-deployer-cloud-run-iam.md) |
| CSRF Origin rule | `Origin == "https://" + Host`, no configured list (supersedes ADR-0008 §5) | [0013](adr/0013-origin-check.md) |
| Run-level notifications | Every blocked, budget-stopped or failed run emails the owner; a single failed vacancy does not (extends the notification bullet of ADR-0011 §6; login and restriction still always notify) | [0014](adr/0014-run-problem-notifications.md) |
| Navigation in search runs | Code drives the browser through the gateway; the model only reads page text (supersedes ADR-0004 Option C and point 2 for search runs) | [0015](adr/0015-code-driven-navigation-in-search-runs.md) |
| Employer research | Web-search-only, no browsing; up to 20 employers per run, ≤ 2 provider-capped search requests each (supersedes ADR-0011 §2 and §5 in part) | [0016](adr/0016-employer-research-web-search.md) |

## 9. Open items

| Item | Where |
|---|---|
| A-1 validation: one long session without blank pages, LinkedIn filters with allowed clicks only, Glassdoor dialog, stop patterns | ADR-0011 §10, before #27 |
| Worker CPU and memory sizing (a job execution takes about 30 s to start) | first real runs (ADR-0006) |
| Log the HTTP status of Gmail and Secret Manager failures; give a secret read failure its own reason | #71 follow-up |
| Evals with injected vacancy text, runner and CI gate | #25 |
| Review of the browsing approach against real runs | #38 |

## 10. Learnings from the walking skeleton

The skeleton (#69, #70, #71) put every container and external link on the deployed system. What it changed or taught:

| Area | Learning | Result |
|---|---|---|
| Cloud Run | Paths ending in `z` (such as `/healthz`) are answered by Google's front end with a 404 and never reach the container | The health route is `/health` |
| Cloud Run IAM | Cloud Run does not support resource-name IAM conditions; a condition on an unsupported attribute grants nothing | [ADR-0012](adr/0012-deployer-cloud-run-iam.md) |
| Cloud Run secrets | A service or job that references a secret without a version is rejected at deploy | The worker reads its secrets at execution time through the Secret Manager API; a missing value is reported as *not configured* |
| Cloud Run URLs | A service has a deterministic URL and a hash URL; the owner uses the hash URL, known only after the first deploy | [ADR-0013](adr/0013-origin-check.md): `Origin == Host` |
| IAM roles | Account IDs need 6–30 characters (`web` became `web-app`); `roles/datastore.indexViewer` does not exist (custom role); a new custom role can take a minute to be usable | Fixed in `infra/platform`; the runbook says to re-apply on propagation errors |
| OAuth / IAP | Publishing the IAP OAuth app needs a homepage and privacy policy on a verified domain | The app stays in *Testing* with the owner as test user; IAP's browser session is not affected |
| Gmail sender | Personal mode has its own onboarding page (the usual wizard offers only Internal and External) and creates a new project each time; the Gmail API must be enabled in the project that holds the client; the OAuth Playground needs the app's own credentials | Runbook section for the `email-sender` value |
| Gmail token lifetime | "Send test email" on 2026-12-05, more than 7 days after the token was issued, was delivered: in Personal mode the refresh token does not expire after 7 days as it does in *Testing* | ADR-0010 confirmed (#68) |
| Terraform bootstrap | Cloud Shell has no Terraform; `init -backend=false` does not allow plan or apply; Firestore TTL fields take minutes each; outputs recorded at apply time made drift fail | Pinned installer and a local-backend override in the runbook; no volatile outputs |
| Public CI logs | Plan and `gcloud` output print identifiers | The bootstrap guard masks the project ID, number and state bucket; secrets never pass through Terraform |
| Measurements | Web cold start 4.0 s, image 58 MB; the queue, lease and Firestore transactions worked on the first real run | NFR-A1 met |
