"""Vacancy data of a search run (spec #27, R4, R8, R11).

The value sets are those of `evals/labeling-rules.md` (v4), the same words that `domain/profiles.py`
uses for work mode and seniority, so a filter compares like with like. A value the page does not
state is `None` or an empty list, never guessed. These models are also the output types of the
extraction agents, which is why they are closed: extra fields and values outside a set are refused.
"""

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from jobfinder.domain.profiles import Seniority, Text, WorkMode, YesNo

MAX_CARDS = 60
MAX_STACK_GROUPS = 30
MAX_GROUP = 15

JobId = Annotated[str, StringConstraints(pattern=r"^\d{1,20}$")]
Technology = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
StackGroups = Annotated[
    list[Annotated[list[Technology], Field(min_length=1, max_length=MAX_GROUP)]],
    Field(max_length=MAX_STACK_GROUPS),
]


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class SalaryPeriod(StrEnum):
    YEAR = "year"
    MONTH = "month"
    DAY = "day"
    HOUR = "hour"


class VacancySalary(_Model):
    """As the employer states it; each part is `None` when the page does not say."""

    min: Annotated[float, Field(ge=0)] | None = None
    max: Annotated[float, Field(ge=0)] | None = None
    currency: Annotated[str, StringConstraints(pattern=r"^[A-Z]{3}$")] | None = None
    period: SalaryPeriod | None = None


class VacancyFields(_Model):
    """What is read from one vacancy page. The description text is not kept (NFR-P1)."""

    title: Text
    company: Text
    location: Text | None = None
    work_mode: WorkMode | None = None
    salary: VacancySalary = Field(default_factory=VacancySalary)
    seniority: Seniority | None = None
    stack_required: StackGroups = Field(default_factory=list)
    stack_nice: StackGroups = Field(default_factory=list)
    visa_sponsorship: YesNo | None = None  # the employer offers it; on a profile it is a need


class SearchCard(_Model):
    """One job card of a result list. LinkedIn cards carry no link, so `job_id` is usually None
    (labelling rule 21): it is the id of the selected card only."""

    job_id: JobId | None = None
    title: Text
    company: Text
    location: Text | None = None


class SearchPage(_Model):
    cards: list[SearchCard] = Field(default_factory=list, max_length=MAX_CARDS)


class Fit(StrEnum):
    FIT = "fit"
    NO_FIT = "no_fit"
    UNKNOWN = "unknown"


class FitVerdict(_Model):
    """The model's judgement of the two filters that need understanding (R10)."""

    stack: Fit = Fit.UNKNOWN
    location: Fit = Fit.UNKNOWN


class VacancyStatus(StrEnum):
    FOUND = "found"  # read from the list, page not opened
    MATCHED = "matched"  # passed every filter
    SKIPPED_BY_FILTER = "skipped_by_filter"
    FAILED = "failed"


class SkipReason(StrEnum):
    """In the order the filters run (R9); the first that fails is the reason."""

    EXCLUDED_COMPANY = "excluded_company"
    SENIORITY = "seniority"
    WORK_MODE = "work_mode"
    SALARY = "salary"
    VISA = "visa"
    LOCATION = "location"
    STACK = "stack"


class FailReason(StrEnum):
    CARD_NOT_FOUND = "card_not_found"
    PAGE_UNREADABLE = "page_unreadable"
    LLM_ERROR = "llm_error"
    DETAILS_NOT_FOUND = "details_not_found"  # the details pane was not in the page: tried again


class DossierStatus(StrEnum):
    """A matched vacancy's dossier state (#28 R2, R10); `None` on `Vacancy` means not yet reached.
    Defined here, not in `dossiers.py`, which imports `Vacancy`."""

    BUILT = "built"
    SKIPPED_LIMIT = "skipped_limit"
    FAILED = "failed"


class ResumeStatus(StrEnum):
    """A matched vacancy's tailored-resume state (#29 R1, R8, R9); `None` on `Vacancy` means not
    yet reached. Defined here, as `DossierStatus` is, because `resumes.py` imports `Vacancy`."""

    PREPARED = "prepared"
    NOT_TRUTHFUL = "not_truthful"
    FAILED = "failed"
    SKIPPED_LIMIT = "skipped_limit"


class FoundReason(StrEnum):
    LIMIT = "limit"
    BLOCKED = "blocked"
    STOPPED = "stopped"
    NOT_FOUND_ON_RESUME = "not_found_on_resume"
    STALE_CARD = "stale_card"


# A vacancy with one of these is "seen" for later runs (R5). `card_not_found` loads no page, so it
# is tried again, as `llm_error` is.
SEEN_FAILURES = frozenset({FailReason.PAGE_UNREADABLE})


SOURCE = "linkedin"
LINK_PREFIX = "https://www.linkedin.com/jobs/view/"


def match_key_for(job_id: str | None) -> str | None:
    """The board-wide id of a vacancy (ADR-0007), known only after its page was seen."""
    return f"{SOURCE}:{job_id}" if job_id else None


def link_for(job_id: str) -> str:
    return f"{LINK_PREFIX}{job_id}"


@dataclass
class Vacancy:
    """A stored vacancy of a search run. No description and no page text (NFR-P1)."""

    id: str
    profile_id: str
    run_id: str
    title: str
    company: str
    title_key: str
    status: VacancyStatus
    created_at: datetime
    expire_at: datetime
    location: str | None = None
    reason: str | None = None  # a `SkipReason`, `FailReason` or `FoundReason` value
    job_id: str | None = None
    link: str | None = None
    fields: VacancyFields | None = None
    page: int | None = None  # the search page (0 or 1) its card was read on, to find it again
    dossier_id: str | None = None  # the stored dossier of its company in this run (#28 R11)
    dossier_status: DossierStatus | None = None  # `None`: the employer was not reached
    resume_id: str | None = None  # the stored resume of this vacancy (#29 R11)
    resume_status: ResumeStatus | None = None  # `None`: the vacancy was not reached

    @property
    def match_key(self) -> str | None:
        return match_key_for(self.job_id)

    @property
    def seen(self) -> bool:
        """Later runs do not open it again (R5): a decision was taken or the page cannot be read."""
        if self.status in (VacancyStatus.MATCHED, VacancyStatus.SKIPPED_BY_FILTER):
            return True
        return self.status == VacancyStatus.FAILED and self.reason in {
            reason.value for reason in SEEN_FAILURES
        }
