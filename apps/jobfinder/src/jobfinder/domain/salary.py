"""Salary conversion, for the salary filter only (spec #27, intent decision 8).

The user always sees the amounts as the page states them; these tables only decide whether a
stated amount is below the user's minimum. A currency or a period outside the tables cannot be
converted, and the filter then passes the vacancy.
"""

from jobfinder.domain.vacancies import SalaryPeriod, VacancySalary

# Working periods per year: month 12, day 260, hour 2080.
PERIODS_PER_YEAR: dict[str, int] = {"year": 1, "month": 12, "day": 260, "hour": 2080}

# A yearly amount below this (before the currency rate) is not a salary: the page said "69.2K" and
# the model kept 69.2. Such a salary counts as not stated, so the filter passes the vacancy.
MIN_PLAUSIBLE_PER_YEAR = 1000

# Rounded rates to EUR, fixed on 2026-12-03 and confirmed by the owner (plan #27). A currency not
# listed here passes the filter. Update the date together with the values.
RATES_TO_EUR: dict[str, float] = {
    "EUR": 1.00,
    "USD": 0.90,
    "GBP": 1.15,
    "CHF": 1.05,
    "PLN": 0.23,
    "SEK": 0.09,
}


def to_eur_per_year(amount: float, currency: str | None, period: str | None) -> float | None:
    """The amount as EUR per year, or `None` when the currency or the period is unknown."""
    if currency is None or period is None:
        return None
    rate = RATES_TO_EUR.get(currency)
    periods = PERIODS_PER_YEAR.get(period)
    if rate is None or periods is None:
        return None
    return amount * periods * rate


def top_eur_per_year(salary: VacancySalary) -> float | None:
    """The highest amount the vacancy states (`max`, else `min`), as EUR per year."""
    amount = salary.max if salary.max is not None else salary.min
    if amount is None:
        return None
    period: SalaryPeriod | None = salary.period
    if period is not None and amount * PERIODS_PER_YEAR[period.value] < MIN_PLAUSIBLE_PER_YEAR:
        return None
    return to_eur_per_year(amount, salary.currency, period.value if period else None)
