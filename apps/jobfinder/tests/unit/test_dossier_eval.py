"""The local dossier eval (spec #28: AC13, AC14)."""

import pytest

from jobfinder.evals.dossier_extraction import (
    EVALS_ROOT,
    WARNING,
    Report,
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
