"""The seven hard filters of a search run (spec #27, R6, R9, R10), plus the re-filter (#28 R8).

Five of the seven are plain rules in code, two (stack and location) need the model's judgement.
They run in the fixed order of `SkipReason`; the first that fails is the reason, and the model is
asked only when every code filter has passed. A value the vacancy does not state passes its
filter, except visa: when the profile needs sponsorship, a vacancy that does not say it offers it
is dropped (intent decisions 3 and 6). `refilter` runs later, once a company's dossier exists: a
vacancy with no stated salary of its own is skipped if the dossier's own estimate is too low.
"""

from collections.abc import Awaitable, Callable

from jobfinder.domain.dossiers import Dossier
from jobfinder.domain.keys import company_key
from jobfinder.domain.profiles import RequirementsFields, YesNo
from jobfinder.domain.salary import to_eur_per_year, top_eur_per_year
from jobfinder.domain.vacancies import Fit, FitVerdict, SkipReason, VacancyFields, VacancySalary

Judge = Callable[[], Awaitable[FitVerdict]]


def company_excluded(company: str, excluded: list[str]) -> bool:
    """Equal after normalisation (case, punctuation, legal form); never a substring."""
    key = company_key(company)
    return bool(key) and any(key == company_key(name) for name in excluded)


def check_card(company: str, requirements: RequirementsFields) -> SkipReason | None:
    """The one filter that needs only the card: the company is on the user's exclusion list."""
    if company_excluded(company, requirements.excluded_companies):
        return SkipReason.EXCLUDED_COMPANY
    return None


def _below_minimum(salary: VacancySalary, requirements: RequirementsFields) -> bool:
    wanted = requirements.salary
    if wanted.min is None:
        return False
    # No period on the profile means a year; no currency means the filter is off (no guessing).
    minimum = to_eur_per_year(
        wanted.min, wanted.currency, wanted.period.value if wanted.period else "year"
    )
    offered = top_eur_per_year(salary)
    if minimum is None or offered is None:
        return False  # not stated, or not convertible: the vacancy passes
    return offered < minimum


def _salary_below_minimum(fields: VacancyFields, requirements: RequirementsFields) -> bool:
    return _below_minimum(fields.salary, requirements)


def check_vacancy(fields: VacancyFields, requirements: RequirementsFields) -> SkipReason | None:
    """The code filters, in order. `None` means the vacancy passed all of them."""
    if company_excluded(fields.company, requirements.excluded_companies):
        return SkipReason.EXCLUDED_COMPANY
    if (
        requirements.seniority
        and fields.seniority
        and fields.seniority not in requirements.seniority
    ):
        return SkipReason.SENIORITY
    if (
        requirements.work_mode
        and fields.work_mode
        and fields.work_mode not in requirements.work_mode
    ):
        return SkipReason.WORK_MODE
    if _salary_below_minimum(fields, requirements):
        return SkipReason.SALARY
    if requirements.needs_visa_sponsorship == YesNo.YES and fields.visa_sponsorship != YesNo.YES:
        return SkipReason.VISA
    return None


def needs_judgement(fields: VacancyFields, requirements: RequirementsFields) -> bool:
    """False when neither model filter has anything to compare, so no call is made."""
    stack = bool(requirements.stack) and bool(fields.stack_required or fields.stack_nice)
    return stack or bool(requirements.locations)


def check_fit(verdict: FitVerdict) -> SkipReason | None:
    """The model's filters, in order: location, then stack. `unknown` passes."""
    if verdict.location == Fit.NO_FIT:
        return SkipReason.LOCATION
    if verdict.stack == Fit.NO_FIT:
        return SkipReason.STACK
    return None


async def evaluate(
    fields: VacancyFields, requirements: RequirementsFields, judge: Judge
) -> SkipReason | None:
    """All seven filters. `judge` is called only if the code filters passed and it is needed."""
    reason = check_vacancy(fields, requirements)
    if reason is not None or not needs_judgement(fields, requirements):
        return reason
    return check_fit(await judge())


def refilter(
    fields: VacancyFields, requirements: RequirementsFields, dossier: Dossier | None
) -> SkipReason | None:
    """#28 R8: a vacancy's own stated salary always wins; otherwise the dossier's estimate decides.

    No LLM call: pure code, run once a company's dossier exists. Rating, pros and cons never
    produce a skip; only `salary_estimate` is read here.
    """
    if fields.salary.min is not None or fields.salary.max is not None:
        return None
    if dossier is None or dossier.salary_estimate is None:
        return None
    if _below_minimum(dossier.salary_estimate.salary, requirements):
        return SkipReason.SALARY
    return None
