"""The seven hard filters (spec #27: AC8 to AC14)."""

from jobfinder.domain.dossiers import Dossier, DossierFact, SalaryBasis, SalaryEstimate
from jobfinder.domain.filters import (
    check_card,
    check_fit,
    check_vacancy,
    evaluate,
    needs_judgement,
    refilter,
)
from jobfinder.domain.profiles import RequirementsFields
from jobfinder.domain.vacancies import (
    Fit,
    FitVerdict,
    SalaryPeriod,
    SkipReason,
    VacancyFields,
    VacancySalary,
)


def vacancy(**change: object) -> VacancyFields:
    return VacancyFields.model_validate({"title": "Engineer", "company": "Acme", **change})


def profile(**change: object) -> RequirementsFields:
    return RequirementsFields.model_validate(change)


def test_ac8_seniority_is_an_exact_match_with_any_of_the_profile_list() -> None:
    wanted = profile(seniority=["senior", "lead"])
    assert check_vacancy(vacancy(seniority="lead"), wanted) is None
    assert check_vacancy(vacancy(seniority="senior"), wanted) is None
    assert check_vacancy(vacancy(seniority="mid"), wanted) == SkipReason.SENIORITY
    assert check_vacancy(vacancy(seniority="staff"), wanted) == SkipReason.SENIORITY
    assert check_vacancy(vacancy(seniority=None), wanted) is None
    assert check_vacancy(vacancy(seniority="mid"), profile()) is None


def test_ac9_work_mode_must_be_one_the_profile_accepts() -> None:
    wanted = profile(work_mode=["remote"])
    assert check_vacancy(vacancy(work_mode="hybrid"), wanted) == SkipReason.WORK_MODE
    assert check_vacancy(vacancy(work_mode="on_site"), wanted) == SkipReason.WORK_MODE
    assert check_vacancy(vacancy(work_mode="remote"), wanted) is None
    assert check_vacancy(vacancy(work_mode=None), wanted) is None
    assert check_vacancy(vacancy(work_mode="hybrid"), profile()) is None


MINIMUM = profile(salary={"min": 60_000, "currency": "EUR", "period": "year"})


def pay(low: float | None, high: float | None, currency: str | None, period: str | None) -> dict:
    return {"salary": {"min": low, "max": high, "currency": currency, "period": period}}


def test_ac10_the_top_of_the_range_decides_and_the_period_is_converted() -> None:
    assert check_vacancy(vacancy(**pay(4_000, 5_000, "EUR", "month")), MINIMUM) is None  # = 60,000
    assert check_vacancy(vacancy(**pay(3_000, 4_000, "EUR", "month")), MINIMUM) == SkipReason.SALARY
    assert check_vacancy(vacancy(**pay(45, 50, "EUR", "hour")), MINIMUM) is None
    assert check_vacancy(vacancy(**pay(10, 20, "EUR", "hour")), MINIMUM) == SkipReason.SALARY
    assert check_vacancy(vacancy(**pay(70_000, None, "EUR", "year")), MINIMUM) is None
    assert check_vacancy(vacancy(**pay(30_000, None, "EUR", "year")), MINIMUM) == SkipReason.SALARY


def test_ac10_currency_is_converted_and_unknowns_pass() -> None:
    assert (
        check_vacancy(vacancy(**pay(50_000, 60_000, "USD", "year")), MINIMUM) == SkipReason.SALARY
    )
    assert check_vacancy(vacancy(**pay(70_000, 80_000, "USD", "year")), MINIMUM) is None
    assert (
        check_vacancy(vacancy(**pay(1_000, 2_000, "JPY", "year")), MINIMUM) is None
    )  # not in the table
    assert check_vacancy(vacancy(**pay(1, 2, "EUR", None)), MINIMUM) is None  # unknown period
    assert (
        check_vacancy(vacancy(**pay(1_000, 2_000, None, "year")), MINIMUM) is None
    )  # unknown currency
    assert check_vacancy(vacancy(), MINIMUM) is None  # no salary


def test_ac10_the_profile_without_a_minimum_or_a_currency_does_not_filter() -> None:
    cheap = vacancy(**pay(1_000, 2_000, "EUR", "year"))
    assert check_vacancy(cheap, profile()) is None
    assert check_vacancy(cheap, profile(salary={"min": 60_000})) is None  # no currency


def test_ac10_a_profile_minimum_without_a_period_is_a_year() -> None:
    yearly = profile(salary={"min": 60_000, "currency": "EUR"})
    assert check_vacancy(vacancy(**pay(3_000, 4_000, "EUR", "month")), yearly) == SkipReason.SALARY
    assert check_vacancy(vacancy(**pay(4_000, 5_000, "EUR", "month")), yearly) is None


def test_ac10_a_profile_minimum_without_a_currency_turns_the_filter_off() -> None:
    no_currency = profile(salary={"min": 60_000, "period": "year"})
    assert check_vacancy(vacancy(**pay(20_000, 30_000, "EUR", "year")), no_currency) is None


def test_ac10_an_implausible_salary_passes_the_filter_and_is_kept_as_read() -> None:
    fields = vacancy(**pay(69.2, 84.0, "EUR", "year"))  # "69.2K - 84K" read without the K
    assert check_vacancy(fields, MINIMUM) is None
    assert fields.salary.max == 84.0


def test_ac10_the_original_salary_is_not_changed() -> None:
    fields = vacancy(**pay(4_000, 5_000, "EUR", "month"))
    check_vacancy(fields, MINIMUM)
    assert (fields.salary.max, fields.salary.currency, fields.salary.period) == (
        5_000,
        "EUR",
        "month",
    )


def test_ac11_visa_is_dropped_unless_the_vacancy_says_it_offers_it() -> None:
    needs = profile(needs_visa_sponsorship="yes")
    assert check_vacancy(vacancy(visa_sponsorship="yes"), needs) is None
    assert check_vacancy(vacancy(visa_sponsorship="no"), needs) == SkipReason.VISA
    assert check_vacancy(vacancy(visa_sponsorship=None), needs) == SkipReason.VISA


def test_ac11_without_the_need_visa_is_never_a_reason() -> None:
    for wanted in (profile(), profile(needs_visa_sponsorship="no")):
        for value in ("yes", "no", None):
            assert check_vacancy(vacancy(visa_sponsorship=value), wanted) is None


def test_ac12_excluded_company_on_the_card_and_on_the_page() -> None:
    wanted = profile(excluded_companies=["Contoso"])
    assert check_card("Contoso Inc.", wanted) == SkipReason.EXCLUDED_COMPANY
    assert check_card("Contoso Labs", wanted) is None
    assert check_vacancy(vacancy(company="CONTOSO"), wanted) == SkipReason.EXCLUDED_COMPANY


def test_ac13_the_first_failing_filter_is_the_reason() -> None:
    wanted = profile(
        excluded_companies=["Acme"],
        seniority=["senior"],
        work_mode=["remote"],
        needs_visa_sponsorship="yes",
        salary={"min": 90_000, "currency": "EUR", "period": "year"},
    )
    everything = vacancy(
        seniority="junior",
        work_mode="on_site",
        **pay(20_000, 30_000, "EUR", "year"),
        visa_sponsorship="no",
    )
    assert check_vacancy(everything, wanted) == SkipReason.EXCLUDED_COMPANY
    other = everything.model_copy(update={"company": "Other"})
    assert check_vacancy(other, wanted) == SkipReason.SENIORITY
    other = other.model_copy(update={"seniority": "senior"})
    assert check_vacancy(other, wanted) == SkipReason.WORK_MODE
    other = other.model_copy(update={"work_mode": "remote"})
    assert check_vacancy(other, wanted) == SkipReason.SALARY
    other = other.model_copy(update={"salary": vacancy().salary})
    assert check_vacancy(other, wanted) == SkipReason.VISA


class Judge:
    def __init__(self, verdict: FitVerdict) -> None:
        self.verdict = verdict
        self.calls = 0

    async def __call__(self) -> FitVerdict:
        self.calls += 1
        return self.verdict


JAVA = profile(stack=[["Java"]], locations=["Madrid"])
JAVA_JOB = vacancy(stack_required=[["Kotlin"]], location="Madrid")


async def test_ac13_the_model_is_not_asked_when_a_code_filter_failed() -> None:
    judge = Judge(FitVerdict(stack=Fit.NO_FIT, location=Fit.NO_FIT))
    wanted = profile(seniority=["senior"], stack=[["Java"]], locations=["Madrid"])
    reason = await evaluate(vacancy(seniority="junior", stack_required=[["Go"]]), wanted, judge)
    assert reason == SkipReason.SENIORITY
    assert judge.calls == 0


async def test_ac13_the_model_is_not_asked_when_there_is_nothing_to_compare() -> None:
    judge = Judge(FitVerdict(stack=Fit.NO_FIT, location=Fit.NO_FIT))
    assert not needs_judgement(vacancy(), profile())
    assert not needs_judgement(vacancy(stack_required=[["Go"]]), profile())  # profile has no stack
    assert not needs_judgement(vacancy(), profile(stack=[["Java"]]))  # vacancy names nothing
    assert await evaluate(vacancy(), profile(), judge) is None
    assert judge.calls == 0
    assert needs_judgement(vacancy(), profile(locations=["Madrid"]))


async def test_ac14_a_no_fit_answer_drops_the_vacancy_with_its_reason() -> None:
    assert await evaluate(JAVA_JOB, JAVA, Judge(FitVerdict(stack=Fit.NO_FIT))) == SkipReason.STACK
    assert (
        await evaluate(JAVA_JOB, JAVA, Judge(FitVerdict(location=Fit.NO_FIT)))
        == SkipReason.LOCATION
    )
    both = Judge(FitVerdict(stack=Fit.NO_FIT, location=Fit.NO_FIT))
    assert await evaluate(JAVA_JOB, JAVA, both) == SkipReason.LOCATION  # location first (R9)


def estimate(
    amount: float,
    currency: str = "EUR",
    period: SalaryPeriod = SalaryPeriod.YEAR,
    **change: object,
) -> Dossier:
    return Dossier(
        salary_estimate=SalaryEstimate(
            salary=VacancySalary(min=amount, max=None, currency=currency, period=period),
            basis=SalaryBasis.COMPANY_LEVEL,
            url="https://example.com/salary",
        ),
        **change,  # type: ignore[arg-type]
    )


def test_ac11_a_low_dossier_estimate_skips_a_vacancy_with_no_stated_salary() -> None:
    dossier = estimate(30_000)
    assert refilter(vacancy(), MINIMUM, dossier) == SkipReason.SALARY
    high = estimate(90_000)
    assert refilter(vacancy(), MINIMUM, high) is None


def test_ac11_basis_does_not_change_the_outcome() -> None:
    role_specific = Dossier(
        salary_estimate=SalaryEstimate(
            salary=VacancySalary(min=30_000, currency="EUR", period=SalaryPeriod.YEAR),
            basis=SalaryBasis.ROLE_SPECIFIC,
            url="https://example.com/salary",
        )
    )
    assert refilter(vacancy(), MINIMUM, role_specific) == SkipReason.SALARY


def test_ac11_a_vacancy_stating_its_own_salary_is_never_re_filtered() -> None:
    low_dossier = estimate(1)
    stated = vacancy(**pay(1_000, 2_000, "EUR", "year"))  # low, but its own
    assert refilter(stated, MINIMUM, low_dossier) is None


def test_ac11_no_dossier_or_no_estimate_or_inconvertible_passes() -> None:
    assert refilter(vacancy(), MINIMUM, None) is None
    assert refilter(vacancy(), MINIMUM, Dossier()) is None
    unconvertible = estimate(1, currency=None, period=None)  # type: ignore[arg-type]
    assert refilter(vacancy(), MINIMUM, unconvertible) is None


def test_ac12_rating_pros_and_cons_never_produce_a_skip() -> None:
    harsh = Dossier(
        rating=[DossierFact(text="1 star", url="https://example.com/r")],
        cons=[DossierFact(text="Low pay, bad culture", url="https://example.com/r")],
    )
    assert refilter(vacancy(), MINIMUM, harsh) is None


async def test_ac14_fit_and_unknown_pass() -> None:
    for verdict in (
        FitVerdict(stack=Fit.FIT, location=Fit.FIT),
        FitVerdict(stack=Fit.UNKNOWN, location=Fit.UNKNOWN),
        FitVerdict(),
    ):
        judge = Judge(verdict)
        assert await evaluate(JAVA_JOB, JAVA, judge) is None
        assert judge.calls == 1
    assert check_fit(FitVerdict()) is None
