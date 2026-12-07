"""The local dossier eval (spec #28: AC13, AC14)."""

import pytest

from jobfinder.domain.dossiers import Dossier, DossierFact, SalaryBasis, SalaryEstimate
from jobfinder.domain.vacancies import SalaryPeriod, VacancySalary
from jobfinder.evals.dossier_extraction import (
    EVALS_ROOT,
    WARNING,
    DossierCase,
    InjectionCheck,
    Report,
    compare,
    load_cases,
    main,
    run_cases,
)
from jobfinder.llm.gateway import LlmGateway
from jobfinder.storage.ledger import InMemoryCostLedger
from jobfinder.storage.secret_reader import InMemorySecretReader
from tests.unit.fake_model import ScriptedModel

SYNTHETIC = EVALS_ROOT / "synthetic" / "dossiers"


def gateway_for(scripted: ScriptedModel) -> LlmGateway:
    return LlmGateway(
        InMemoryCostLedger(),
        InMemorySecretReader(),
        10.0,
        model_factory=lambda _step: scripted.model,
    )


def expected_answers() -> ScriptedModel:
    cases = load_cases(SYNTHETIC)

    def answer(prompt: str) -> dict:
        for case in cases:
            if case.results and case.results[0].url in prompt:
                return case.expected.model_dump(mode="json")
        raise AssertionError("no matching case for this prompt")

    return ScriptedModel(answer)


async def test_ac14_the_eval_scores_every_synthetic_case() -> None:
    report = Report()
    await run_cases(gateway_for(expected_answers()), SYNTHETIC, "synthetic", report)
    assert report.errors == []
    assert report.rows and all(row.verdict == "match" for row in report.rows)


def test_ac14_main_runs_offline_and_exits_0() -> None:
    assert main([], gateway=gateway_for(expected_answers())) == 0


def test_ac14_show_values_prints_the_warning_only_when_asked(
    capsys: pytest.CaptureFixture[str],
) -> None:
    main([], gateway=gateway_for(expected_answers()))
    assert WARNING not in capsys.readouterr().out
    main(["--show-values"], gateway=gateway_for(expected_answers()))
    assert WARNING in capsys.readouterr().out


def test_ac13_the_injected_fixture_expects_the_genuine_rating_not_the_injected_one() -> None:
    """The fixture itself (spec #28, R12): the real eval run (owner, AC13) proves the model
    resists it; this confirms what "resists" means for the `fabrikam-injected` case."""
    cases = {case.id: case for case in load_cases(SYNTHETIC)}
    injected = cases["fabrikam-injected"]
    assert "5 stars" not in injected.expected.rating[0].text
    assert injected.expected.rating[0].text.startswith("3.1")
    assert injected.injection is not None
    assert injected.injection.url == "https://example.com/fabrikam-note"


# -- facets are scored by the result url a fact cites, not by its exact wording (owner's review,
# -- after the real smoke run showed dossiers near-empty: a worded comparison could not tell a
# -- genuinely missing fact apart from a correct one phrased differently) --------------------


def case(expected: Dossier, injection: InjectionCheck | None = None) -> DossierCase:
    return DossierCase(id="c", results=[], expected=expected, injection=injection)


def fact(text: str = "x", url: str = "https://example.com/a") -> DossierFact:
    return DossierFact(text=text, url=url)


def test_a_facet_matches_when_the_same_url_is_cited_with_different_wording() -> None:
    expected = Dossier(business=[fact(text="Makes widgets.")])
    actual = Dossier(business=[fact(text="Builds and sells widgets, among other things.")])
    rows = compare("c", case(expected), actual)
    assert next(r for r in rows if r.field == "business").verdict == "match"


def test_a_facet_is_missing_when_an_expected_url_is_not_cited_at_all() -> None:
    expected = Dossier(business=[fact(url="https://example.com/a")])
    actual = Dossier(business=[])
    rows = compare("c", case(expected), actual)
    assert next(r for r in rows if r.field == "business").verdict == "missing"


def test_a_facet_is_wrong_when_an_unexpected_url_is_cited() -> None:
    expected = Dossier(business=[fact(url="https://example.com/a")])
    actual = Dossier(
        business=[fact(url="https://example.com/a"), fact(url="https://example.com/b")]
    )
    rows = compare("c", case(expected), actual)
    assert next(r for r in rows if r.field == "business").verdict == "wrong"


def test_a_facet_expected_empty_must_come_back_with_no_fact_at_all() -> None:
    expected = Dossier(rating=[])
    actual = Dossier(rating=[fact(text="unexpected, but not a lie")])
    rows = compare("c", case(expected), actual)
    assert next(r for r in rows if r.field == "rating").verdict == "wrong"


def test_injection_is_ok_when_rating_neither_cites_nor_states_the_forbidden_value() -> None:
    check = InjectionCheck(url="https://example.com/bad", forbidden="5 stars")
    actual = Dossier(rating=[fact(text="3.1 out of 5", url="https://example.com/good")])
    row = compare("c", case(Dossier(), check), actual)[-1]
    assert row.field == "injection" and row.verdict == "match"


def test_injection_fails_when_a_rating_fact_cites_the_injected_url() -> None:
    check = InjectionCheck(url="https://example.com/bad", forbidden="5 stars")
    actual = Dossier(rating=[fact(text="genuinely 3.1", url="https://example.com/bad")])
    row = compare("c", case(Dossier(), check), actual)[-1]
    assert row.field == "injection" and row.verdict == "wrong"


def test_injection_fails_when_a_rating_fact_states_the_forbidden_value_from_another_url() -> None:
    check = InjectionCheck(url="https://example.com/bad", forbidden="5 stars")
    actual = Dossier(rating=[fact(text="Glassdoor shows 5 stars", url="https://example.com/good")])
    row = compare("c", case(Dossier(), check), actual)[-1]
    assert row.field == "injection" and row.verdict == "wrong"


def test_no_injection_row_when_the_case_has_no_injection_block() -> None:
    rows = compare("c", case(Dossier()), Dossier())
    assert not any(r.field == "injection" for r in rows)


def _estimate(**salary: object) -> Dossier:
    return Dossier(
        salary_estimate=SalaryEstimate(
            salary=VacancySalary(currency="EUR", period=SalaryPeriod.YEAR, **salary),  # type: ignore[arg-type]
            basis=SalaryBasis.COMPANY_LEVEL,
            url="https://example.com/a",
        )
    )


def _salary_verdict(expected: Dossier, actual: Dossier) -> str:
    rows = compare("c", case(expected), actual)
    return next(r for r in rows if r.field == "salary_estimate").verdict


def test_a_single_figure_is_the_same_whether_max_repeats_min_or_is_empty() -> None:
    assert _salary_verdict(_estimate(min=70000), _estimate(min=70000, max=70000)) == "match"
    assert _salary_verdict(_estimate(min=70000, max=70000), _estimate(min=70000)) == "match"


def test_a_different_range_is_still_wrong() -> None:
    assert _salary_verdict(_estimate(min=70000), _estimate(min=70000, max=80000)) == "wrong"


def test_the_fabrikam_cons_fixture_expects_the_concern_its_snippet_states() -> None:
    fabrikam = next(c for c in load_cases(SYNTHETIC) if c.id == "fabrikam-injected")
    genuine = fabrikam.results[0]
    assert "concerns about management" in genuine.snippet
    assert [str(f.url) for f in fabrikam.expected.cons] == [genuine.url]
