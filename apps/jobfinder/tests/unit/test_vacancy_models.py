"""Vacancy typed models (spec #27: AC4, AC5)."""

import pytest
from pydantic import ValidationError

from jobfinder.domain.vacancies import SearchCard, SearchPage, VacancyFields


def test_ac4_value_sets_are_closed() -> None:
    base = {"title": "Engineer", "company": "Acme"}
    for field, bad in (
        ("work_mode", "office"),
        ("seniority", "wizard"),
        ("visa_sponsorship", "maybe"),
        ("salary", {"period": "week"}),
    ):
        with pytest.raises(ValidationError):
            VacancyFields.model_validate({**base, field: bad})
    ok = VacancyFields.model_validate(
        {
            **base,
            "work_mode": "on_site",
            "seniority": "principal",
            "visa_sponsorship": "no",
            "salary": {"min": 45.5, "max": 50, "currency": "EUR", "period": "hour"},
        }
    )
    assert ok.salary.period is not None and ok.salary.period.value == "hour"


def test_ac4_extra_fields_are_refused() -> None:
    with pytest.raises(ValidationError):
        VacancyFields.model_validate({"title": "T", "company": "C", "description": "text"})


def test_ac4_omitted_values_are_none_or_empty_and_never_defaulted() -> None:
    fields = VacancyFields.model_validate({"title": "Engineer", "company": "Acme"})
    assert fields.location is None and fields.work_mode is None and fields.seniority is None
    assert fields.visa_sponsorship is None
    assert fields.stack_required == [] and fields.stack_nice == []
    assert (fields.salary.min, fields.salary.max, fields.salary.currency, fields.salary.period) == (
        None,
        None,
        None,
        None,
    )


def test_ac4_lowercase_or_long_currency_is_refused() -> None:
    for currency in ("eur", "EURO", "E"):
        with pytest.raises(ValidationError):
            VacancyFields.model_validate(
                {"title": "T", "company": "C", "salary": {"currency": currency}}
            )


def test_ac5_a_card_needs_title_and_company_and_a_numeric_job_id() -> None:
    SearchCard.model_validate({"title": "Dev", "company": "Acme"})
    SearchCard.model_validate({"title": "Dev", "company": "Acme", "job_id": "4012345678"})
    for bad in (
        {"title": "", "company": "Acme"},
        {"title": "Dev", "company": ""},
        {"title": "Dev", "company": "Acme", "job_id": "abc"},
        {"title": "Dev", "company": "Acme", "job_id": "https://x"},
        {"title": "x" * 201, "company": "Acme"},
    ):
        with pytest.raises(ValidationError):
            SearchCard.model_validate(bad)


def test_ac5_lists_are_capped() -> None:
    card = {"title": "Dev", "company": "Acme"}
    SearchPage.model_validate({"cards": [card] * 60})
    with pytest.raises(ValidationError):
        SearchPage.model_validate({"cards": [card] * 61})
    with pytest.raises(ValidationError):
        VacancyFields.model_validate({"title": "T", "company": "C", "stack_required": [["A"]] * 31})
    with pytest.raises(ValidationError):
        VacancyFields.model_validate({"title": "T", "company": "C", "stack_nice": [[]]})
