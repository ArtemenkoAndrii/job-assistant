"""Salary conversion for the filter (spec #27: AC10)."""

from jobfinder.domain.salary import RATES_TO_EUR, to_eur_per_year, top_eur_per_year
from jobfinder.domain.vacancies import SalaryPeriod, VacancySalary


def test_periods_convert_to_a_year() -> None:
    assert to_eur_per_year(5_000, "EUR", "month") == 60_000
    assert to_eur_per_year(100, "EUR", "day") == 26_000
    assert to_eur_per_year(50, "EUR", "hour") == 104_000
    assert to_eur_per_year(60_000, "EUR", "year") == 60_000


def test_currency_is_converted_with_the_fixed_table() -> None:
    assert to_eur_per_year(1_000, "USD", "year") == 1_000 * RATES_TO_EUR["USD"]


def test_unknown_currency_or_period_cannot_be_converted() -> None:
    assert to_eur_per_year(1_000, "JPY", "year") is None
    assert to_eur_per_year(1_000, "EUR", "week") is None
    assert to_eur_per_year(1_000, None, "year") is None
    assert to_eur_per_year(1_000, "EUR", None) is None


def test_the_top_amount_is_max_else_min() -> None:
    both = VacancySalary(min=3_000, max=4_000, currency="EUR", period=SalaryPeriod.MONTH)
    assert top_eur_per_year(both) == 48_000
    only_min = VacancySalary(min=3_000, currency="EUR", period=SalaryPeriod.MONTH)
    assert top_eur_per_year(only_min) == 36_000
    assert top_eur_per_year(VacancySalary()) is None


def test_a_yearly_amount_below_1000_is_not_a_salary() -> None:
    # "69.2K" read as 69.2: implausible, so the salary counts as not stated
    assert (
        top_eur_per_year(VacancySalary(min=69.2, currency="EUR", period=SalaryPeriod.YEAR)) is None
    )
    assert (
        top_eur_per_year(VacancySalary(max=69, currency="EUR", period=SalaryPeriod.MONTH)) is None
    )
    assert (
        top_eur_per_year(VacancySalary(max=0.4, currency="EUR", period=SalaryPeriod.HOUR)) is None
    )
    assert (
        top_eur_per_year(VacancySalary(max=69_200, currency="EUR", period=SalaryPeriod.YEAR))
        == 69_200
    )
    assert (
        top_eur_per_year(VacancySalary(max=50, currency="EUR", period=SalaryPeriod.HOUR)) == 104_000
    )
