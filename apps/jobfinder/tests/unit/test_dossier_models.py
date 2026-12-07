"""The dossier models and pure functions (spec #28: AC3, AC5, AC6, AC7)."""

from datetime import datetime

import pytest
from pydantic import ValidationError

from jobfinder.domain.dossiers import (
    Dossier,
    DossierFact,
    EmployerSearch,
    SalaryBasis,
    SalaryEstimate,
    SearchResult,
    company_name_guard,
    group_by_company,
    normalize_url,
    verify_dossier,
    verify_sources,
)
from jobfinder.domain.keys import title_key
from jobfinder.domain.vacancies import SalaryPeriod, Vacancy, VacancySalary, VacancyStatus

NOW = datetime(2026, 12, 6, 12, 0)


def result(
    title: str = "Review", url: str = "https://example.com/a", snippet: str = "ok"
) -> SearchResult:
    return SearchResult(title=title, url=url, snippet=snippet)


def vacancy(id_: str, company: str, created: datetime = NOW) -> Vacancy:
    return Vacancy(
        id=id_,
        profile_id="p1",
        run_id="r1",
        title="Engineer",
        company=company,
        title_key=title_key(company, "Engineer"),
        status=VacancyStatus.MATCHED,
        created_at=created,
        expire_at=created,
    )


def test_ac3_dossier_is_closed_and_facets_default_to_empty_lists() -> None:
    dossier = Dossier.model_validate({})
    assert (dossier.business, dossier.rating, dossier.pros) == ([], [], [])
    assert (dossier.cons, dossier.salary_notes, dossier.interview) == ([], [], [])
    assert dossier.salary_estimate is None
    with pytest.raises(ValidationError):
        Dossier.model_validate({"extra": "nope"})


def test_ac3_a_fact_and_a_salary_estimate_round_trip() -> None:
    fact = DossierFact(text="Makes widgets.", url="https://example.com/about")
    estimate = SalaryEstimate(
        salary=VacancySalary(min=50_000, max=60_000, currency="EUR", period=SalaryPeriod.YEAR),
        basis=SalaryBasis.ROLE_SPECIFIC,
        country="Spain",
        url="https://example.com/salary",
    )
    dossier = Dossier(business=[fact], salary_estimate=estimate)
    assert dossier.business[0].text == "Makes widgets."
    assert dossier.salary_estimate is not None and dossier.salary_estimate.basis == "role_specific"


def test_employer_search_rejects_extra_fields() -> None:
    with pytest.raises(ValidationError):
        EmployerSearch.model_validate({"query": "x", "results": [], "extra": 1})


def test_group_by_company_orders_by_first_match_and_keeps_members_together() -> None:
    vacancies = [
        vacancy("1", "Acme"),
        vacancy("2", "Contoso"),
        vacancy("3", "Acme"),
        vacancy("4", "Fabrikam"),
    ]
    groups = group_by_company(vacancies)
    assert [[v.id for v in g] for g in groups] == [["1", "3"], ["2"], ["4"]]


def test_group_by_company_normalises_the_key() -> None:
    groups = group_by_company([vacancy("1", "Acme Inc."), vacancy("2", "ACME")])
    assert len(groups) == 1
    assert [v.id for v in groups[0]] == ["1", "2"]


def test_normalize_url_matches_a_cited_url_with_tracking_params_to_its_source() -> None:
    cited = "https://Example.com/jobs/review?utm_source=openai&utm_medium=referral"
    source = "https://example.com/jobs/review"
    assert normalize_url(cited) == normalize_url(source)


def test_normalize_url_does_not_match_a_genuinely_different_url() -> None:
    assert normalize_url("https://example.com/a") != normalize_url("https://example.com/b")


def test_normalize_url_drops_the_fragment_and_a_trailing_slash() -> None:
    assert normalize_url("https://example.com/a/#section") == normalize_url("https://example.com/a")


def test_ac5_verify_sources_drops_a_result_whose_url_the_search_never_returned() -> None:
    results = [result(url="https://example.com/kept"), result(url="https://example.com/dropped")]
    kept = verify_sources(results, {"https://example.com/kept"})
    assert [r.url for r in kept] == ["https://example.com/kept"]


def test_ac5_verify_sources_matches_through_normalize_url() -> None:
    results = [result(url="https://example.com/a?utm_source=openai")]
    kept = verify_sources(results, {"https://example.com/a"})
    assert len(kept) == 1


def test_ac7_company_name_guard_drops_results_not_about_the_company() -> None:
    results = [
        result(title="Acme reviews", snippet="Working at Acme"),
        result(title="Unrelated news", snippet="Nothing about it here"),
    ]
    kept = company_name_guard(results, "Acme")
    assert [r.title for r in kept] == ["Acme reviews"]


def test_ac7_company_name_guard_matches_the_full_key_not_just_its_first_word() -> None:
    """ "Acme Software S.L." folds to the key "acme software"; a result must say both words."""
    only_acme = result(title="Acme reviews", snippet="Working at Acme, a great place")
    acme_software = result(title="Careers", snippet="Employees at Acme Software say pay is fair")
    kept = company_name_guard([only_acme, acme_software], "Acme Software S.L.")
    assert [r.title for r in kept] == ["Careers"]


def test_ac7_company_name_guard_folds_accents_before_matching() -> None:
    results = [result(title="Telefónica careers in Spain", snippet="n/a")]
    assert company_name_guard(results, "Telefónica") == results


def test_ac7_company_name_guard_folds_apostrophes_before_matching() -> None:
    results = [result(title="McDonald's employee reviews", snippet="n/a")]
    assert company_name_guard(results, "McDonald's") == results


@pytest.mark.parametrize(
    ("company", "text"),
    [
        ("Leo Vegas", "LeoVegas reviews"),
        ("LeoVegas", "Leo Vegas reviews"),
        ("LeoVegas Group", "LeoVegas salaries"),
        ("Acme Spain", "Acme interview questions"),
        ("Acme Group Holdings", "Working at Acme"),
    ],
)
def test_ac7_company_name_guard_ignores_spaces_and_trailing_generic_words(
    company: str, text: str
) -> None:
    results = [result(title=text, snippet="n/a")]
    assert company_name_guard(results, company) == results


def test_ac7_company_name_guard_keeps_software_as_part_of_the_identity() -> None:
    only_acme = result(title="Acme", snippet="Acme is a company")
    assert company_name_guard([only_acme], "Acme Software S.L.") == []


def test_ac7_company_name_guard_keeps_at_least_one_word() -> None:
    results = [result(title="Group news", snippet="n/a")]
    assert company_name_guard(results, "Group") == results


def test_ac6_verify_dossier_drops_facts_and_clears_the_estimate_outside_the_verified_sources() -> (
    None
):
    dossier = Dossier(
        business=[
            DossierFact(text="Verified.", url="https://example.com/good"),
            DossierFact(text="Not verified.", url="https://example.com/bad"),
        ],
        salary_estimate=SalaryEstimate(
            salary=VacancySalary(min=1, max=2, currency="EUR", period=SalaryPeriod.YEAR),
            basis=SalaryBasis.COMPANY_LEVEL,
            url="https://example.com/bad",
        ),
    )
    cleaned = verify_dossier(dossier, {"https://example.com/good"})
    assert [f.text for f in cleaned.business] == ["Verified."]
    assert cleaned.salary_estimate is None


def test_ac6_verify_dossier_keeps_what_is_among_the_verified_sources() -> None:
    dossier = Dossier(
        business=[DossierFact(text="Fine.", url="https://example.com/good?utm_source=openai")]
    )
    cleaned = verify_dossier(dossier, {"https://example.com/good"})
    assert len(cleaned.business) == 1


# -- EmployerSearch trims an over-long answer instead of rejecting it (#111) ----------------


def test_employer_search_trims_an_over_long_snippet_and_title() -> None:
    parsed = EmployerSearch.model_validate(
        {
            "query": "q" * 300,
            "results": [
                {"title": "t" * 500, "url": "https://example.com/a", "snippet": "s" * 1500}
            ],
        }
    )
    assert len(parsed.results[0].snippet) == 1000
    assert len(parsed.results[0].title) == 200
    assert len(parsed.query) == 200


def test_employer_search_keeps_the_first_max_results_results() -> None:
    results = [
        {"title": f"t{i}", "url": f"https://example.com/{i}", "snippet": "s"} for i in range(12)
    ]
    parsed = EmployerSearch.model_validate({"query": "q", "results": results})
    assert [r.title for r in parsed.results] == [f"t{i}" for i in range(10)]


def test_employer_search_still_rejects_an_empty_snippet() -> None:
    with pytest.raises(ValidationError):
        EmployerSearch.model_validate(
            {"query": "q", "results": [{"title": "t", "url": "https://e.com", "snippet": "  "}]}
        )
