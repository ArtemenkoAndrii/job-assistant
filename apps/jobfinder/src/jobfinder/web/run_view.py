"""What a run page shows (spec #27, R16): words for statuses and reasons, counts, vacancy rows.

Vacancy values are shown as stored and escaped by the template (AC57). A link is built here from
digits only and the fixed LinkedIn address; the stored link is never trusted.
"""

import re
from dataclasses import dataclass
from datetime import UTC, datetime

from jobfinder.domain.runs import ACTION_TEXT, DEFAULT_ACTION, REASON_TEXT, Reason, Run, RunStatus
from jobfinder.domain.vacancies import (
    FailReason,
    FoundReason,
    SkipReason,
    Vacancy,
    VacancyStatus,
    link_for,
)

_DIGITS = re.compile(r"\d{1,20}")

STATUS_TEXT = {
    RunStatus.QUEUED: "Waiting for the worker",
    RunStatus.RUNNING: "Running",
    RunStatus.COMPLETED: "Completed",
    RunStatus.FAILED: "Failed",
    RunStatus.STOPPED: "Stopped",
    RunStatus.BLOCKED: "Blocked",
}

VACANCY_STATUS_TEXT = {
    VacancyStatus.MATCHED: "Matched",
    VacancyStatus.SKIPPED_BY_FILTER: "Skipped",
    VacancyStatus.FAILED: "Failed",
    VacancyStatus.FOUND: "Not opened",
}

VACANCY_REASON_TEXT = {
    SkipReason.EXCLUDED_COMPANY.value: "Excluded company",
    SkipReason.SENIORITY.value: "Seniority does not match",
    SkipReason.WORK_MODE.value: "Work mode does not match",
    SkipReason.SALARY.value: "Salary below your minimum",
    SkipReason.VISA.value: "No visa sponsorship",
    SkipReason.LOCATION.value: "Location does not fit",
    SkipReason.STACK.value: "Technology does not fit",
    FailReason.CARD_NOT_FOUND.value: "The card could not be found",
    FailReason.PAGE_UNREADABLE.value: "The page could not be read",
    FailReason.LLM_ERROR.value: "The language model failed; the next run tries again",
    FailReason.DETAILS_NOT_FOUND.value: "The details were not on the page; next run tries again",
    FoundReason.LIMIT.value: "Over the limit of 25 vacancies",
    FoundReason.BLOCKED.value: "The run was blocked before it",
    FoundReason.STOPPED.value: "The run was stopped before it",
    FoundReason.STALE_CARD.value: "The browser lost the card; the next run tries again",
    FoundReason.NOT_FOUND_ON_RESUME.value: "Not on the list any more; the next run tries again",
}

COUNTS = (
    ("cards", "Cards read"),
    ("already_seen", "Already seen"),
    ("opened", "Opened"),
    ("matched", "Matched"),
    ("filtered", "Skipped by filter"),
    ("failed", "Failed"),
    ("not_opened", "Not opened"),
)


@dataclass(frozen=True)
class VacancyRow:
    title: str
    company: str
    location: str | None
    status: str
    reason: str | None
    link: str | None


@dataclass(frozen=True)
class RunView:
    id: str
    profile_name: str
    status: RunStatus
    status_text: str
    reason_text: str | None
    action_text: str | None
    counts: list[tuple[str, int]]
    cost: str
    when: str
    active: bool
    start_error: bool
    can_resume: bool
    opened: list[VacancyRow]
    not_opened: list[VacancyRow]


def safe_link(job_id: str | None) -> str | None:
    return link_for(job_id) if job_id and _DIGITS.fullmatch(job_id) else None


def row(vacancy: Vacancy) -> VacancyRow:
    reason = VACANCY_REASON_TEXT.get(vacancy.reason or "")
    return VacancyRow(
        title=vacancy.title,
        company=vacancy.company,
        location=vacancy.location,
        status=VACANCY_STATUS_TEXT[vacancy.status],
        reason=reason,
        link=safe_link(vacancy.job_id),
    )


def when(moment: datetime) -> str:
    return f"{moment.astimezone(UTC):%-d %b %Y, %H:%M} UTC"


def run_view(run: Run, profile_name: str | None, vacancies: list[Vacancy]) -> RunView:
    ordered = sorted(vacancies, key=lambda v: v.created_at)
    reason = run.reason
    reason_text = REASON_TEXT.get(reason) if reason and run.status != RunStatus.COMPLETED else None
    action = None
    if run.status == RunStatus.BLOCKED:
        action = ACTION_TEXT.get(reason, DEFAULT_ACTION) if reason else DEFAULT_ACTION
    elif run.status in (RunStatus.FAILED, RunStatus.STOPPED) and reason == Reason.BUDGET:
        action = ACTION_TEXT[Reason.BUDGET]
    counts = [(label, run.counters.get(key, 0)) for key, label in COUNTS]
    return RunView(
        id=run.id,
        profile_name=profile_name or "Deleted profile",
        status=run.status,
        status_text=STATUS_TEXT[run.status],
        reason_text=reason_text,
        action_text=action,
        counts=counts,
        cost=f"${sum(run.cost_by_step.values()):.4f}",
        when=when(run.created_at),
        active=run.active,
        start_error=run.start_error and run.status == RunStatus.QUEUED,
        can_resume=run.status == RunStatus.BLOCKED,
        opened=[row(v) for v in ordered if v.status != VacancyStatus.FOUND],
        not_opened=[row(v) for v in ordered if v.status == VacancyStatus.FOUND],
    )
