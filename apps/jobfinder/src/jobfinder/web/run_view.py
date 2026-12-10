"""What a run page shows (spec #27, R16): words for statuses and reasons, counts, vacancy rows.

Vacancy values are shown as stored and escaped by the template (AC57). A link is built here from
digits only and the fixed LinkedIn address; the stored link is never trusted.
"""

import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from urllib.parse import urlsplit

from jobfinder.domain.dossiers import DossierFact, SalaryBasis, SalaryEstimate, StoredDossier
from jobfinder.domain.resumes import StoredResume, TailoredResume, normalize_text
from jobfinder.domain.runs import ACTION_TEXT, DEFAULT_ACTION, REASON_TEXT, Reason, Run, RunStatus
from jobfinder.domain.vacancies import (
    DossierStatus,
    FailReason,
    FoundReason,
    ResumeStatus,
    SkipReason,
    Vacancy,
    VacancySalary,
    VacancyStatus,
    link_for,
)
from jobfinder.pdf.availability import pdf_available
from jobfinder.web import localtime

_DIGITS = re.compile(r"\d{1,20}")

STATUS_TEXT = {
    RunStatus.QUEUED: "Waiting for the worker",
    RunStatus.RUNNING: "Running",
    RunStatus.COMPLETED: "Completed",
    RunStatus.FAILED: "Failed",
    RunStatus.STOPPED: "Stopped",
    RunStatus.BLOCKED: "Blocked",
}

# The chip colour of a status, decided here and never in a template (spec #95, R2).
STATUS_KIND = {
    RunStatus.QUEUED: "info",
    RunStatus.RUNNING: "info",
    RunStatus.COMPLETED: "ok",
    RunStatus.FAILED: "bad",
    RunStatus.STOPPED: "warn",
    RunStatus.BLOCKED: "warn",
}

VACANCY_KIND = {
    VacancyStatus.MATCHED: "ok",
    VacancyStatus.SKIPPED_BY_FILTER: "muted",
    VacancyStatus.FAILED: "bad",
    VacancyStatus.FOUND: "muted",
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

DOSSIER_STATUS_TEXT = {
    DossierStatus.SKIPPED_LIMIT: "Not researched this run",
    DossierStatus.FAILED: "Employer research could not be completed",
}
DOSSIER_EXPIRED_TEXT = "Employer details expired"  # a dossier lives 90 days, a vacancy 12 months
NOTHING_FOUND = "Nothing found"

# The resume chip of a matched vacancy: (kind, text), text plus dot (spec #95, R12).
RESUME_STATUS_CHIP = {
    ResumeStatus.FAILED: ("muted", "Could not be completed"),
    ResumeStatus.SKIPPED_LIMIT: ("muted", "Not prepared this run"),
}
RESUME_NOT_REACHED_CHIP = ("muted", "Not prepared this run")  # no status on a finished run
RESUME_EXPIRED_CHIP = ("muted", "Expired")  # a resume lives 90 days, a vacancy 12 months
NOT_TRUTHFUL_CHIP = ("warn", "Not made truthful")
RESUME_NOTES_CHIP = ("warn", "Reviewer notes")
RESUME_READY_CHIP = ("ok", "Resume ready")
# The dossier re-filter and the hard salary filter share a reason code; the re-filter's words.
REFILTER_REASON_TEXT = "Estimated pay below your minimum (employer research)"

TABS = (("matched", "Matched"), ("skipped", "Skipped"), ("failed", "Failed"))
TAB_STATUS = {
    "matched": VacancyStatus.MATCHED,
    "skipped": VacancyStatus.SKIPPED_BY_FILTER,
    "failed": VacancyStatus.FAILED,
}

COUNTS = (
    ("cards", "Cards read"),
    ("already_seen", "Already seen"),
    ("opened", "Opened"),
    ("matched", "Matched"),
    ("filtered", "Skipped by filter"),
    ("failed", "Failed"),
    ("not_opened", "Not opened"),
    ("employers_researched", "Employers researched"),
    ("resumes_prepared", "Resumes prepared"),
    ("resumes_not_truthful", "Resumes not made truthful"),
)


@dataclass(frozen=True)
class DossierFactRow:
    text: str
    link: str | None  # only an `https` address is linked (AC22)


@dataclass(frozen=True)
class DossierView:
    """The employer facets in display order, each a list of lines (empty: nothing was found)."""

    facets: list[tuple[str, list[DossierFactRow]]]


@dataclass(frozen=True)
class AddedSkillRow:
    skill: str
    why_needed: str
    what_to_learn: str


@dataclass(frozen=True)
class ExperienceRow:
    heading: str  # "Role, Employer"
    detail: str  # "Period · Location"
    bullets: list[str]


@dataclass(frozen=True)
class ResumeView:
    """A prepared resume as plain text for the page: every value is escaped by the template. The
    header contacts are text, never links (AC45)."""

    name: str | None
    contacts: list[str]
    headline: str | None
    summary: str | None
    skills: list[tuple[str, list[str]]]  # group label, the items that were in the base resume
    added: list[AddedSkillRow]
    experience: list[ExperienceRow]
    education: list[str]
    other: list[tuple[str, list[str]]]
    notes: list[str]  # the reviewer's remaining issues, one sentence each


@dataclass(frozen=True)
class VacancyRow:
    title: str
    company: str
    location: str | None
    status: str
    reason: str | None
    link: str | None
    status_kind: str = "muted"
    dossier: DossierView | None = None
    dossier_note: str | None = None
    resume: ResumeView | None = None
    resume_chip: tuple[str, str] | None = None  # (kind, text) next to the vacancy status
    resume_codes: str | None = None  # the reviewer's issue codes when no resume was kept
    resume_pdf_link: str | None = None  # the PDF download, only while `pdf_available` (#30)


@dataclass(frozen=True)
class TabView:
    key: str
    label: str
    count: int
    current: bool


@dataclass(frozen=True)
class StatusView:
    """What the polled status part shows. It needs the run alone: no vacancy, dossier or resume is
    read on a poll (spec #95, Security, privacy and cost)."""

    id: str
    status: RunStatus
    status_text: str
    status_kind: str
    reason_text: str | None
    action_text: str | None
    headline: str  # "3 matched of 9 opened · 2 resumes ready"
    strip: list[tuple[str, str]]  # every count but Matched, then Cost
    when: str
    duration: str | None
    active: bool
    polling: bool  # active, and the worker did start
    start_error: bool
    remember_seen: bool
    can_resume: bool


@dataclass(frozen=True)
class RunView(StatusView):
    profile_name: str
    tab: str
    tabs: list[TabView]
    rows: list[VacancyRow]  # the vacancies of the selected tab
    empty_text: str
    not_opened: list[VacancyRow]


def safe_link(job_id: str | None) -> str | None:
    return link_for(job_id) if job_id and _DIGITS.fullmatch(job_id) else None


def dossier_link(url: str) -> str | None:
    """A source address is shown as a link only when it is `https` with a host."""
    parts = urlsplit(url)
    return url if parts.scheme == "https" and parts.netloc else None


def _amount(value: float) -> str:
    return f"{value:,.0f}"


def salary_text(salary: VacancySalary) -> str | None:
    """ "50,000 to 70,000 EUR per year", from whatever parts the estimate states."""
    low, high = salary.min, salary.max
    if low is None and high is None:
        return None
    if low is not None and high is not None and low != high:
        amount = f"{_amount(low)} to {_amount(high)}"
    elif low is not None and high is None:
        amount = f"from {_amount(low)}"
    elif low is None and high is not None:
        amount = f"up to {_amount(high)}"
    else:
        amount = _amount(low if low is not None else 0)
    unit = f" {salary.currency}" if salary.currency else ""
    period = f" per {salary.period.value}" if salary.period else ""
    return f"{amount}{unit}{period}"


def estimate_row(estimate: SalaryEstimate) -> DossierFactRow | None:
    text = salary_text(estimate.salary)
    if text is None:
        return None
    note = " (company-level estimate)" if estimate.basis == SalaryBasis.COMPANY_LEVEL else ""
    return DossierFactRow(f"Estimated pay: {text}{note}", dossier_link(estimate.url))


def _facts(facts: list[DossierFact]) -> list[DossierFactRow]:
    return [DossierFactRow(f.text, dossier_link(f.url)) for f in facts]


def dossier_view(stored: StoredDossier) -> DossierView:
    d = stored.dossier
    estimate = estimate_row(d.salary_estimate) if d.salary_estimate else None
    pay = ([estimate] if estimate else []) + _facts(d.salary_notes)  # shown even without notes
    return DossierView(
        [
            ("Business", _facts(d.business)),
            ("Rating", _facts(d.rating)),
            ("Pros", _facts(d.pros)),
            ("Cons", _facts(d.cons)),
            ("Pay", pay),
            ("Interview", _facts(d.interview)),
        ]
    )


def _dossier_parts(
    vacancy: Vacancy, dossiers: dict[str, StoredDossier]
) -> tuple[DossierView | None, str | None]:
    status = vacancy.dossier_status
    if status is None:
        return None, None
    if status in DOSSIER_STATUS_TEXT:
        return None, DOSSIER_STATUS_TEXT[status]
    stored = dossiers.get(vacancy.dossier_id or "")
    if stored is None:
        return None, DOSSIER_EXPIRED_TEXT  # expired and removed: a line, not an error
    return dossier_view(stored), None


def resume_view(stored: StoredResume, resume: TailoredResume) -> ResumeView:
    added_keys = {normalize_text(a.skill) for a in resume.added_skills}
    skills = [
        (g.label, [i for i in g.items if normalize_text(i) not in added_keys])
        for g in resume.skills
    ]
    education = [
        " · ".join(p for p in (e.qualification, e.institution, e.period) if p)
        for e in resume.education
    ]
    return ResumeView(
        name=resume.name,
        contacts=[c.text for c in stored.contacts],
        headline=resume.headline,
        summary=resume.summary,
        skills=[(label, items) for label, items in skills if items],
        added=[AddedSkillRow(a.skill, a.why_needed, a.what_to_learn) for a in resume.added_skills],
        experience=[
            ExperienceRow(
                ", ".join(p for p in (e.role, e.employer) if p),
                " · ".join(p for p in (e.period, e.location) if p),
                list(e.bullets),
            )
            for e in resume.experience
        ],
        education=[e for e in education if e],
        other=[(o.title, list(o.items)) for o in resume.other_sections],
        notes=[i.note for i in stored.issues if i.note],
    )


def _resume_parts(
    vacancy: Vacancy, resumes: dict[str, StoredResume], run_active: bool, now: datetime
) -> tuple[ResumeView | None, tuple[str, str] | None, str | None, str | None]:
    """The disclosure, the chip, the issue codes and the PDF link of a matched vacancy. A resume
    past `expire_at` that the TTL has not removed yet counts as expired (#30)."""
    if vacancy.status != VacancyStatus.MATCHED:
        return None, None, None, None
    status = vacancy.resume_status
    if status is None:
        return None, (None if run_active else RESUME_NOT_REACHED_CHIP), None, None
    if status in RESUME_STATUS_CHIP:
        return None, RESUME_STATUS_CHIP[status], None, None
    stored = resumes.get(vacancy.resume_id or "")
    if stored is None or stored.expire_at <= now:
        return None, RESUME_EXPIRED_CHIP, None, None  # a chip, not an error
    if status == ResumeStatus.NOT_TRUTHFUL or stored.resume is None:
        codes = "; ".join(i.code for i in stored.issues)
        return None, NOT_TRUTHFUL_CHIP, codes or None, None
    view = resume_view(stored, stored.resume)
    link = (
        f"/runs/{vacancy.run_id}/vacancies/{vacancy.id}/resume.pdf"
        if pdf_available(vacancy, stored, now)
        else None
    )
    return view, RESUME_NOTES_CHIP if view.notes else RESUME_READY_CHIP, None, link


def _reason_text(vacancy: Vacancy) -> str | None:
    """The words for a skip or failure. The dossier re-filter and the hard salary filter both store
    `salary`; a hard skip needs a salary stated on the vacancy and the re-filter acts only without
    one, so a `salary` skip with no salary of its own is the re-filter (spec #95)."""
    if vacancy.status == VacancyStatus.SKIPPED_BY_FILTER and vacancy.reason == SkipReason.SALARY:
        own = vacancy.fields is not None and (
            vacancy.fields.salary.min is not None or vacancy.fields.salary.max is not None
        )
        if not own:
            return REFILTER_REASON_TEXT
    return VACANCY_REASON_TEXT.get(vacancy.reason or "")


def row(
    vacancy: Vacancy,
    dossiers: dict[str, StoredDossier] | None = None,
    resumes: dict[str, StoredResume] | None = None,
    run_active: bool = False,
    now: datetime | None = None,
) -> VacancyRow:
    dossier, note = _dossier_parts(vacancy, dossiers or {})
    resume, chip, codes, pdf_link = _resume_parts(
        vacancy, resumes or {}, run_active, now or datetime.now(UTC)
    )
    return VacancyRow(
        dossier=dossier,
        dossier_note=note,
        resume=resume,
        resume_chip=chip,
        resume_codes=codes,
        resume_pdf_link=pdf_link,
        title=vacancy.title,
        company=vacancy.company,
        location=vacancy.location,
        status=VACANCY_STATUS_TEXT[vacancy.status],
        status_kind=VACANCY_KIND[vacancy.status],
        reason=_reason_text(vacancy),
        link=safe_link(vacancy.job_id),
    )


def when(moment: datetime) -> str:
    return localtime.long(moment)


def select_tab(value: str | None) -> str:
    """The tab named in `?tab=`; anything else shows Matched."""
    return value if value in TAB_STATUS else "matched"


def _minutes(delta: timedelta) -> str:
    minutes = int(delta.total_seconds() // 60)
    if minutes < 1:
        return "under 1 min"
    hours, rest = divmod(minutes, 60)
    return f"{hours} h {rest} min" if hours else f"{minutes} min"


def duration_text(run: Run, now: datetime) -> str | None:
    """The run's length: "took 7 min" once finished, "running for 3 min" while it runs."""
    if run.started_at is None:
        return None
    if run.finished_at is not None:
        return f"took {_minutes(run.finished_at - run.started_at)}"
    if run.status == RunStatus.RUNNING:
        return f"running for {_minutes(now - run.started_at)}"
    return None


def _headline(run: Run) -> str:
    counters = run.counters
    ready = counters.get("resumes_prepared", 0)
    noun = "resume" if ready == 1 else "resumes"
    return (
        f"{counters.get('matched', 0)} matched of {counters.get('opened', 0)} opened"
        f" · {ready} {noun} ready"
    )


@dataclass(frozen=True)
class RunRow:
    """One run of the list: the key numbers, the reason of a run that did not complete, Resume."""

    id: str
    profile: str
    when: str
    status: str
    kind: str
    matched: int
    opened: int
    skipped: int
    cost: str
    reason: str | None
    can_resume: bool
    active: bool


def run_row(run: Run, profile_name: str | None) -> RunRow:
    reason = run.reason
    return RunRow(
        id=run.id,
        profile=profile_name or "Deleted profile",
        when=localtime.short(run.created_at),
        status=STATUS_TEXT[run.status],
        kind=STATUS_KIND[run.status],
        matched=run.counters.get("matched", 0),
        opened=run.counters.get("opened", 0),
        skipped=run.counters.get("filtered", 0),
        cost=f"${sum(run.cost_by_step.values()):.3f}",
        reason=REASON_TEXT.get(reason) if reason and run.status != RunStatus.COMPLETED else None,
        can_resume=run.status == RunStatus.BLOCKED,
        active=run.active,
    )


def counts_strip(run: Run) -> list[tuple[str, str]]:
    """Every count but Matched (it leads the page), then the cost."""
    strip = [(label, str(run.counters.get(key, 0))) for key, label in COUNTS if key != "matched"]
    return [*strip, ("Cost", f"${sum(run.cost_by_step.values()):.4f}")]


def status_view(run: Run, now: datetime | None = None) -> StatusView:
    """The status part of the page, built from the run only."""
    reason = run.reason
    reason_text = REASON_TEXT.get(reason) if reason and run.status != RunStatus.COMPLETED else None
    action = None
    if run.status == RunStatus.BLOCKED:
        action = ACTION_TEXT.get(reason, DEFAULT_ACTION) if reason else DEFAULT_ACTION
    elif run.status in (RunStatus.FAILED, RunStatus.STOPPED) and reason == Reason.BUDGET:
        action = ACTION_TEXT[Reason.BUDGET]
    start_error = run.start_error and run.status == RunStatus.QUEUED
    return StatusView(
        id=run.id,
        status=run.status,
        status_text=STATUS_TEXT[run.status],
        status_kind=STATUS_KIND[run.status],
        reason_text=reason_text,
        action_text=action,
        headline=_headline(run),
        strip=counts_strip(run),
        when=when(run.created_at),
        duration=duration_text(run, now or datetime.now(UTC)),
        active=run.active,
        polling=run.active and not start_error,
        start_error=start_error,
        remember_seen=run.remember_seen,
        can_resume=run.status == RunStatus.BLOCKED,
    )


def run_view(
    run: Run,
    profile_name: str | None,
    vacancies: list[Vacancy],
    dossiers: list[StoredDossier] | None = None,
    resumes: list[StoredResume] | None = None,
    tab: str | None = None,
    now: datetime | None = None,
) -> RunView:
    now = now or datetime.now(UTC)
    by_id = {d.id: d for d in dossiers or []}
    resumes_by_id = {r.id: r for r in resumes or []}
    ordered = sorted(vacancies, key=lambda v: v.created_at)
    selected = select_tab(tab)
    shown = {
        key: [row(v, by_id, resumes_by_id, run.active, now) for v in ordered if v.status == status]
        for key, status in TAB_STATUS.items()
    }
    return RunView(
        **vars(status_view(run, now)),
        profile_name=profile_name or "Deleted profile",
        tab=selected,
        tabs=[TabView(k, label, len(shown[k]), k == selected) for k, label in TABS],
        rows=shown[selected],
        empty_text=(
            "None yet."
            if run.active
            else f"No {dict(TABS)[selected].lower()} vacancies in this run."
        ),
        not_opened=[
            row(v, by_id, resumes_by_id, run.active, now)
            for v in ordered
            if v.status == VacancyStatus.FOUND
        ],
    )
