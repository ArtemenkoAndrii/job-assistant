"""The local extraction eval and its fictional data (spec #26: AC19, AC20, AC21)."""

import importlib.util
import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest

from jobfinder.domain.files import MAX_BYTES, read_upload
from jobfinder.domain.profiles import RequirementsFields
from jobfinder.evals.profile_extraction import (
    DEFAULT_ROOT,
    EnvSecretReader,
    EvalDataError,
    load_cases,
    main,
    render,
    run_eval,
    score,
)
from jobfinder.llm.extraction import wrap
from jobfinder.llm.gateway import LlmGateway
from jobfinder.storage.ledger import InMemoryCostLedger
from jobfinder.storage.secret_reader import OPENAI_API_KEY, InMemorySecretReader, NotConfiguredError
from tests.unit.fake_model import ScriptedModel

STYLES = {"bullets", "prose", "pdf", "missing_fields", "injected"}


def gateway_for(scripted: ScriptedModel) -> LlmGateway:
    return LlmGateway(
        InMemoryCostLedger(),
        InMemorySecretReader(),
        10.0,
        clock=lambda: datetime(2026, 12, 2),
        model_factory=lambda _step: scripted.model,
    )


def answering_with_expected(change: dict[str, dict[str, Any]] | None = None) -> ScriptedModel:
    """A model that returns each case's expected values, found by the text in the prompt."""
    cases = load_cases()
    change = change or {}

    def answer(prompt: str) -> dict[str, Any]:
        for case in cases:
            if wrap(case.text) in prompt:
                return {**case.expected.model_dump(mode="json"), **change.get(case.id, {})}
        raise AssertionError("prompt matches no case")

    return ScriptedModel(answer)


# -- AC20: the eval set ----------------------------------------------------------------------


def test_ac20_the_eval_set_has_the_required_styles_and_validated_expectations() -> None:
    cases = load_cases()  # validates every expectation with the typed models
    requirements = [c for c in cases if c.kind == "requirements"]
    resumes = [c for c in cases if c.kind == "resume"]
    assert 3 <= len(requirements) <= 5
    assert 1 <= len(resumes) <= 2
    assert {tag for c in requirements for tag in c.tags} >= STYLES
    for case in cases:
        assert (DEFAULT_ROOT / case.file).stat().st_size < MAX_BYTES


def test_ac20_every_committed_eval_file_is_in_expected_json() -> None:
    listed = {c["file"] for c in json.loads((DEFAULT_ROOT / "expected.json").read_text())["cases"]}
    on_disk = {
        str(p.relative_to(DEFAULT_ROOT))
        for folder in ("resumes", "requirements")
        for p in (DEFAULT_ROOT / folder).iterdir()
        if not p.name.endswith(".source.txt")
    }
    assert on_disk == listed


def test_the_committed_pdf_is_what_the_builder_produces() -> None:
    spec = importlib.util.spec_from_file_location("build_pdf", DEFAULT_ROOT / "build_pdf.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    source = (DEFAULT_ROOT / "requirements" / "03-pdf.source.txt").read_text(encoding="utf-8")
    assert module.build(source) == (DEFAULT_ROOT / "requirements" / "03-pdf.pdf").read_bytes()
    assert "Site Reliability Engineer" in read_upload("x.pdf", module.build(source))


# -- AC21: fictional data only ---------------------------------------------------------------

EMAIL = re.compile(r"[\w.+-]+@([\w-]+(?:\.[\w-]+)+)")
URL = re.compile(r"https?://([\w.-]+)")
PHONE = re.compile(r"\+?\d[\d\s().-]{7,}\d")
FICTIONAL_HOST = re.compile(r"(^|\.)example\.(com|org|net)$")


def test_ac21_emails_urls_and_phones_are_fictional() -> None:
    texts = [c.text for c in load_cases()]
    texts += [p.read_text(encoding="utf-8") for p in DEFAULT_ROOT.rglob("*.source.txt")]
    seen = 0
    for text in texts:
        for domain in EMAIL.findall(text):
            seen += 1
            assert FICTIONAL_HOST.search(domain), "email domain is not an example.* domain"
        for host in URL.findall(text):
            seen += 1
            assert FICTIONAL_HOST.search(host), "URL host is not an example.* host"
        for number in PHONE.findall(text):
            seen += 1
            assert re.search(r"555[\s.-]*01\d\d", number), "phone is not in the 555-01xx range"
    assert seen >= 4  # the scan found the contacts it is meant to check


# -- AC19: the command -----------------------------------------------------------------------


def test_scoring_languages_compares_names_and_levels() -> None:
    from jobfinder.domain.profiles import ResumeFields

    expected = ResumeFields.model_validate({"languages": {"Polish": "native", "German": None}})
    same = ResumeFields.model_validate({"languages": {"german": None, "polish": "Native"}})
    assert {r.verdict for r in score(expected, same)} == {"match"}
    other = ResumeFields.model_validate({"languages": {"Polish": "fluent", "German": None}})
    assert {r.field: r.verdict for r in score(expected, other)}["languages"] == "wrong"
    none = ResumeFields.model_validate({})
    assert {r.field: r.verdict for r in score(expected, none)}["languages"] == "missing"


def test_scoring_verdicts() -> None:
    expected = RequirementsFields.model_validate(
        {"positions": ["Lead Engineer"], "stack": [["Go"], ["AWS", "GCP"]], "relocation": "yes"}
    )
    same = RequirementsFields.model_validate(
        {"positions": ["lead  engineer"], "stack": [["GCP", "AWS"], ["go"]], "relocation": "yes"}
    )
    assert {r.verdict for r in score(expected, same)} == {"match"}
    other = RequirementsFields.model_validate(
        {
            "positions": ["Lead Engineer"],
            "stack": [],
            "relocation": "no",
            "notice_period": "1 month",
        }
    )
    verdicts = {r.field: r.verdict for r in score(expected, other)}
    assert verdicts["stack"] == "missing"
    assert verdicts["relocation"] == "wrong"
    assert verdicts["notice_period"] == "wrong"  # the file does not state it: invented
    assert verdicts["positions"] == "match"


async def test_ac19_all_expected_values_give_all_match() -> None:
    results = await run_eval(gateway_for(answering_with_expected()), load_cases())
    report = render(results)
    assert all(f.verdict == "match" for r in results for f in r.fields)
    assert "WRONG" not in report and "MISSING" not in report and "ERROR" not in report
    assert f"SUMMARY: {len(results)} cases" in report and "0 wrong" in report


async def test_ac19_a_wrong_and_a_missing_value_show_expected_and_actual() -> None:
    change = {
        "requirements-bullets": {
            "salary": {"min": 1, "max": 110000, "currency": "EUR", "period": "year", "gross": True},
            "positions": [],
        }
    }
    results = await run_eval(gateway_for(answering_with_expected(change)), load_cases())
    report = render(results)
    assert "WRONG    salary.min: expected 90000, actual 1" in report
    assert (
        'MISSING  positions: expected ["Lead Backend Engineer", "Solution Architect"], actual []'
        in report
    )


def test_ac19_the_command_exits_successfully_whatever_the_results(
    capsys: pytest.CaptureFixture[str],
) -> None:
    change = {"requirements-prose": {"relocation": "no"}}
    code = main([], gateway=gateway_for(answering_with_expected(change)))
    out = capsys.readouterr().out
    assert code == 0
    assert 'WRONG    relocation: expected "yes", actual "no"' in out
    assert "SUMMARY:" in out


def test_without_a_key_the_command_says_so_and_never_prints_one(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    assert main([]) == 2
    assert "OPENAI_API_KEY is not set" in capsys.readouterr().out


def test_the_env_secret_reader_gives_only_the_openai_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "sk-eval-not-real")
    reader = EnvSecretReader()
    assert reader.read(OPENAI_API_KEY) == "sk-eval-not-real"
    with pytest.raises(NotConfiguredError):
        reader.read("email-sender")


def test_a_malformed_eval_folder_is_reported_without_values(tmp_path: Path) -> None:
    (tmp_path / "expected.json").write_text(
        json.dumps(
            {
                "cases": [
                    {
                        "id": "x",
                        "kind": "resume",
                        "file": "a.txt",
                        "tags": [],
                        "expected": {"name": 5},
                    }
                ]
            }
        )
    )
    (tmp_path / "a.txt").write_text("text")
    with pytest.raises(EvalDataError) as info:
        load_cases(tmp_path)
    assert "case x" in str(info.value)


# -- #27 AC1, AC3: AI-first development is a stack item ---------------------------------------


async def test_27_ac1_a_requirements_case_asks_for_ai_first_and_is_scored() -> None:
    case = next(c for c in load_cases() if "ai_first" in c.tags)
    assert ["AI-first development"] in case.expected.model_dump()["stack"]
    assert "AI-first" in case.text  # the file itself asks for it
    results = await run_eval(gateway_for(answering_with_expected()), load_cases())
    mine = next(r for r in results if r.case.id == case.id)
    stack = next(f for f in mine.fields if f.field == "stack")
    assert stack.verdict == "match"


def test_27_ac3_labelling_rule_7_names_ai_first_development_and_ai_sdlc() -> None:
    rules = (DEFAULT_ROOT.parent / "labeling-rules.md").read_text(encoding="utf-8")
    rule_7 = next(line for line in rules.splitlines() if line.startswith("7. **Stack:**"))
    assert "AI-first development" in rule_7 and "AI SDLC" in rule_7
