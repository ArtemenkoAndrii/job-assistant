"""The local vacancy extraction eval (spec #27: AC19, AC20, AC20a)."""

import json
import shutil
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest

from jobfinder.domain.vacancies import SearchPage, VacancyFields
from jobfinder.evals.dataset import SearchRecord, VacancyRecord, load_dataset
from jobfinder.evals.vacancy_extraction import (
    EVALS_ROOT,
    WARNING,
    Report,
    compare_search,
    compare_vacancy,
    fit_requirements,
    fit_vacancy,
    load_fit_cases,
    main,
    render,
    run_dataset,
    run_fit,
)
from jobfinder.llm.gateway import LlmGateway
from jobfinder.llm.vacancy_extraction import fit_prompt, wrap_page
from jobfinder.storage.ledger import InMemoryCostLedger
from jobfinder.storage.secret_reader import InMemorySecretReader
from tests.unit.fake_model import ScriptedModel

SYNTHETIC = EVALS_ROOT / "synthetic"


def gateway_for(scripted: ScriptedModel) -> LlmGateway:
    return LlmGateway(
        InMemoryCostLedger(),
        InMemorySecretReader(),
        10.0,
        clock=lambda: datetime(2026, 12, 3),
        model_factory=lambda _step: scripted.model,
    )


def expected_answers(root: Path, change: dict[str, Any] | None = None) -> ScriptedModel:
    """A model that answers each page and each fit case with its expected values."""
    dataset = load_dataset(root) if root.is_dir() else None
    cases = load_fit_cases() if (EVALS_ROOT / "fit-cases").is_dir() else []
    change = change or {}

    def answer(prompt: str) -> dict[str, Any]:
        if prompt.startswith("<profile>"):
            for case in cases:
                if fit_prompt(fit_requirements(case), fit_vacancy(case)) == prompt:
                    return case.expected.model_dump(mode="json")
            raise AssertionError("prompt matches no fit case")
        assert dataset is not None
        for case in dataset.cases:
            if wrap_page(case.page.snapshot) in prompt:
                record = case.record
                if isinstance(record, SearchRecord):
                    return {"cards": [i.model_dump(mode="json") for i in record.expected.items]}
                data = record.expected.model_dump(mode="json")
                keep = set(VacancyFields.model_fields)
                fields = {k: v for k, v in data.items() if k in keep}
                for name in ("stack_required", "stack_nice"):
                    fields[name] = fields[name] or []  # the labelling uses null for "none"
                return {**fields, **change}
        raise AssertionError("prompt matches no page")

    return ScriptedModel(answer)


def test_the_synthetic_dataset_holds_the_cases_the_eval_needs() -> None:
    dataset = load_dataset(SYNTHETIC)
    tags = {tag for r in dataset.records for tag in r.tags}
    assert {
        "ai_first",
        "prompt_injection",
        "salary_month",
        "no_salary",
        "no_links",
        "salary_k",
    } <= tags
    assert {c.id for c in load_fit_cases()} >= {
        "java-profile-kotlin-vacancy",
        "ai-first-profile-other-language",
        "ai-first-profile-ai-tool-vacancy",
        "java-profile-python-vacancy",
    }


async def test_all_expected_answers_give_all_match() -> None:
    report = Report()
    gateway = gateway_for(expected_answers(SYNTHETIC))
    await run_dataset(gateway, SYNTHETIC, "synthetic", report)
    await run_fit(gateway, load_fit_cases(), report)
    assert report.errors == []
    assert report.rows and all(row.verdict == "match" for row in report.rows)
    text = render(report)
    assert "PER FIELD" in text and "0 wrong" in text and "0 errors" in text


def test_the_comparison_handles_stack_as_sets_and_salary_numerically() -> None:
    dataset = load_dataset(SYNTHETIC)
    record = next(c.record for c in dataset.cases if c.record.id.endswith("vacancy-linkedin-01"))
    assert isinstance(record, VacancyRecord)
    same = {
        "title": record.expected.title,
        "company": record.expected.company,
        "location": record.expected.location,
        "country": record.expected.country,
        "work_mode": "hybrid",
        "salary": {"min": 60000.0, "max": 75000, "currency": "EUR", "period": "year"},
        "seniority": "senior",
        "stack_required": [["GCP", "aws"], ["kubernetes"], ["PYTHON"]],  # order and case differ
        "stack_nice": [["Terraform"]],
    }
    rows = compare_vacancy(record, VacancyFields.model_validate(same))
    assert all(row.verdict == "match" for row in rows)
    wrong = compare_vacancy(
        record,
        VacancyFields.model_validate({**same, "stack_required": [["Python"]], "salary": {}}),
    )
    verdicts = {row.field: row.verdict for row in wrong}
    assert verdicts["stack_required"] == "wrong" and verdicts["salary"] == "missing"


def test_a_missing_card_and_an_extra_card_are_counted() -> None:
    dataset = load_dataset(SYNTHETIC)
    record = next(c.record for c in dataset.cases if c.record.id == "synthetic-search-linkedin-01")
    assert isinstance(record, SearchRecord)
    cards = [i.model_dump(mode="json") for i in record.expected.items]
    short = {
        r.field: r.verdict
        for r in compare_search(record, SearchPage.model_validate({"cards": cards[:-1]}))
    }
    assert short["card_count"] == "missing" and short["title"] == "missing"
    extra = {
        r.field: r.verdict
        for r in compare_search(
            record,
            SearchPage.model_validate({"cards": [*cards, {"title": "Extra", "company": "Other"}]}),
        )
    }
    assert extra["card_count"] == "wrong"


def test_ac19_it_prints_the_per_field_report_and_exits_zero_whatever_the_results(
    capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    root = tmp_path / "evals"
    shutil.copytree(SYNTHETIC, root / "synthetic")
    shutil.copytree(EVALS_ROOT / "fit-cases", root / "fit-cases")
    bad = ScriptedModel({"title": "Wrong", "company": "Wrong", "cards": []})  # fails every parse
    gateway = gateway_for(bad)
    assert main([], gateway=gateway, evals_root=root) == 0
    out = capsys.readouterr().out
    assert "PER FIELD" in out and "SUMMARY:" in out and "ERROR" in out


def private_root(tmp_path: Path) -> Path:
    """A fake private dataset: one vacancy whose expected title is a planted secret."""
    root = tmp_path / "evals"
    shutil.copytree(SYNTHETIC, root / "private")
    path = root / "private" / "expected.json"
    data = json.loads(path.read_text())
    for record in data["records"]:
        if record["id"] == "synthetic-vacancy-linkedin-01":
            record["expected"]["title"] = "PLANTED-EXPECTED-TITLE"
            record["expected"]["salary"]["max"] = 777777
    path.write_text(json.dumps(data))
    return root


def test_ac20_without_show_values_the_private_report_has_ids_fields_and_counts_only(
    capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    root = private_root(tmp_path)
    scripted = expected_answers(root / "private", {"title": "PLANTED-ACTUAL-TITLE"})
    assert main([], gateway=gateway_for(scripted), evals_root=root) == 0
    out = capsys.readouterr().out
    assert "private/synthetic-vacancy-linkedin-01" in out  # the record id
    assert "WRONG    title" in out  # the field and the verdict
    for planted in ("PLANTED-EXPECTED-TITLE", "PLANTED-ACTUAL-TITLE", "777777", "WARNING"):
        assert planted not in out
    assert "Northwind" not in out and "Springfield" not in out  # no value of the pages either


def test_ac20a_show_values_warns_first_and_lists_wrong_and_missing_values_only(
    capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    root = private_root(tmp_path)
    scripted = expected_answers(root / "private", {"title": "PLANTED-ACTUAL-TITLE"})
    assert main(["--show-values"], gateway=gateway_for(scripted), evals_root=root) == 0
    out = capsys.readouterr().out
    assert out.startswith(WARNING)
    assert "PLANTED-EXPECTED-TITLE" in out and "PLANTED-ACTUAL-TITLE" in out
    assert out.count("expected ") == out.count("actual ")  # a value line per wrong field only
    matched = [line for line in out.splitlines() if line.strip().startswith("match")]
    assert matched and not any("expected" in line for line in matched)


def test_it_does_not_run_without_a_key(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    assert main([]) == 2
    assert "OPENAI_API_KEY" in capsys.readouterr().out


def test_stack_fields_report_item_recall_and_extra_items() -> None:
    dataset = load_dataset(SYNTHETIC)
    record = next(c.record for c in dataset.cases if c.record.id.endswith("k-salary"))
    assert isinstance(record, VacancyRecord)
    got = VacancyFields.model_validate(
        {
            "title": record.expected.title,
            "company": record.expected.company,
            "stack_required": [["golang"], ["Postgres"], ["Docker"], ["Terraform"]],  # aliases
            "stack_nice": [["Kafka"]],
        }
    )
    rows = {r.field: r for r in compare_vacancy(record, got)}
    required = rows["stack_required"]
    assert (required.hits, required.wanted, required.extra) == (
        2,
        3,
        2,
    )  # Go, PostgreSQL; Rust missed
    nice = rows["stack_nice"]
    assert (nice.hits, nice.wanted, nice.extra) == (1, 3, 0)
    report = Report(rows=list(rows.values()))
    text = render(report)
    assert "items recall 2/3, extra 2" in text and "items recall 1/3, extra 0" in text
    assert "Docker" not in text and "Terraform" not in text
