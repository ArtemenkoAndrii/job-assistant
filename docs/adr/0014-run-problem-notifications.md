# ADR-0014: Every run-level problem notifies the owner

| | |
|---|---|
| **Status** | Proposed |
| **Date** | 2026-12-03 |
| **Issue** | #27 |
| **Deciders** | ArtemenkoAndrii (owner); drafted with Claude |
| **Supersedes** | ADR-0011, §6 (Stop triggers) of its decision only: the notification bullet, in part. Login and restriction keep always notifying, a challenge that skips one board keeps being shown in the run only; what is added is that a run ending blocked, stopped by budget or failed notifies |

## Context

[ADR-0011](0011-browser-automation-policy.md) §6 decides which stops notify the owner: a login or a restriction notifies because the owner must act; a challenge is shown in the run and in the summary only. [UC-08](../requirements/use-cases.md) step 2 says the same. [NFR-O2](../requirements/nfr.md) asks for an email on a blocked run, a failed run, a budget alert and a restriction notice, and [NFR-A2](../requirements/nfr.md) asks that the owner is emailed when A-1 is down.

Two gaps showed up while writing the spec of #27 (vacancy search):

- With LinkedIn as the only source, a challenge blocks the whole run, yet the owner would learn it only by opening the run page. The summary email of UC-09 does not exist before #30, and by design it is not sent for a run with no packages, except a blocked run (UC-09 A1), which sits in the same contradiction.
- UC-07 A5 (budget stop) says "the user is alerted" but nothing defines the event, and a run that crashes is not covered by any flow.

The owner decided (#27, intent decision 10): any run-level problem sends an email with a short description; single failed vacancies are shown on the run page only.

## Decision drivers

- NFR-O2, NFR-A2: the owner is told when a run does not do its job.
- A run that stops by itself can be fixed or retried only if the owner knows (login on A-1, restart of A-1, next month's budget).
- A few messages a month at most: no message per vacancy, no retry loop (NFR-A2).
- ADR-0010: no resume content in notifications (NFR-P6); channel-agnostic events.

## Options considered

### Option 1: keep ADR-0011 §6 as it is

- Good: fewer emails.
- Bad: a run blocked by a challenge or a budget stop passes unnoticed until the owner opens the app; a crash is not reported at all.

### Option 2: email on every run-level problem, none for a single vacancy

- Good: the owner always knows when a run ended without doing its job; messages are few, since a blocked run is not retried and a run happens about weekly.
- Bad: a challenge, which may be transient, also emails.

### Option 3: email on every problem including each failed vacancy

- Bad: up to 20% of vacancies may fail in a run (NFR-A4); that is noise, and the run page already lists them.

## Decision

Option 2. This replaces only the notification bullet of ADR-0011 §6; the stop triggers, their scope per place, the "blocked" rule and the pattern file in §6 stand, as does the whole of ADR-0011 otherwise.

1. **What notifies.**
   - A **login prompt or a restriction notice on any board always notifies**, even when another board still delivers and the run completes: the owner must act (ADR-0011 §6 and §1). This does not change.
   - A **challenge** that skips one board while another board delivers is shown in the run (and the summary) only, as ADR-0011 §6 says. This does not change.
   - A run that ends **blocked** (login or authwall, challenge, restriction, unknown dialog, A-1 unreachable or refusing the token, daily page-load limit), **stopped** because the LLM budget is reached, or **failed** by an unexpected error notifies. This is new: a challenge that blocks the whole run, a budget stop and a crash were not covered. While LinkedIn is the only board, every block on it blocks the run.
2. **What does not.** A single vacancy that failed; a run that completes with zero matches; a stop because the lease was lost (another worker took over).
3. **The message.** One email per problem run, to the notification email: the profile name, what happened in one sentence, what to do in one sentence, and the link to the run page. No vacancy title, company, page text, resume content, token or host (NFR-P6). The subject starts with `[Job Finder]`.
4. **Events.** ADR-0010's event list gains `RunStopped` (budget); `RunBlocked` and `RunFailed` are used as named there. They are typed and carry only the fields of point 3. The restriction-specific event `RestrictionNotice` of ADR-0010 is not used until a board's schedule can be paused (#31).
5. **Delivery.** As ADR-0010: at least once, recorded on the run, re-sent by the next worker execution for a problem that ended less than a day ago without a successful delivery.
6. **Use cases.** UC-08 step 2, UC-07 A5 and a new UC-07 flow for a crash are updated with this change.

## Consequences

- Positive: no silent stop; one rule instead of a per-trigger list; the same event path serves the summary email later (#30).
- Negative: a transient challenge that blocks the whole run sends an email the owner can do nothing about; accepted, since the run is not retried and the next run is the retry.
- Unchanged: ADR-0011 §6 and §1 for login and restriction (always notify) and for a challenge that skips one board among several (run only).
- Follow-ups: #27 implements it (spec R15, PR3b). #30 adds the summary event. #31 revisits the restriction case when the schedule exists (pause of a board). ADR-0011 is not edited; this ADR's Supersedes row, the ADR index and `CLAUDE.md` carry the link.
