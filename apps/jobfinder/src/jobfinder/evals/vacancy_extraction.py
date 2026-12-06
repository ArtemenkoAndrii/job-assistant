"""Local eval of the search and vacancy extraction and of the fit judgement (spec #27, R19).

Run it by hand, in a terminal of your own, with a separate OpenAI project key (see evals/README.md):

    OPENAI_API_KEY=... uv run python -m jobfinder.evals.vacancy_extraction [--show-values]

It reads `evals/synthetic/` (committed, invented) and, when it exists, `evals/private/` (the owner's
real recordings and labels, never committed), plus the synthetic `evals/fit-cases/`. For LinkedIn
search pages it compares the cards, for LinkedIn vacancy pages the fields a filter uses, and for
the fit cases the two verdicts.

By default the report holds record ids, field names and counts only, never a value. With
`--show-values` it first prints a warning and then the expected and the actual value of every wrong
or missing field; that output can reveal the owner's job search and must not be pasted into a PR,
an issue or a chat. The key is never printed. It is not a CI gate: it exits 0 whatever the results,
and 2 only when it cannot run at all.
"""

import asyncio
import json
import os
import sys
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, ValidationError

from jobfinder.config import Settings
from jobfinder.domain.profiles import RequirementsFields
from jobfinder.domain.technologies import canonical_name
from jobfinder.domain.vacancies import Fit, FitVerdict, SearchPage, VacancyFields
from jobfinder.evals.dataset import (
    DatasetError,
    SearchRecord,
    VacancyRecord,
    load_dataset,
)
from jobfinder.evals.profile_extraction import EnvSecretReader
from jobfinder.llm.extraction import ExtractionError
from jobfinder.llm.gateway import LlmGateway
from jobfinder.llm.vacancy_extraction import extract_search, extract_vacancy, judge_fit
from jobfinder.storage.ledger import InMemoryCostLedger

EVALS_ROOT = Path(__file__).resolve().parents[5] / "evals"
KEY_VARIABLE = "OPENAI_API_KEY"
WARNING = (
    "WARNING: this output holds values from private data. Do not paste it into a pull request, "
    "an issue or a chat."
)

Verdict = Literal["match", "missing", "wrong"]
VACANCY_FIELDS = (
    "title",
    "company",
    "location",
    "country",
    "work_mode",
    "salary",
    "seniority",
    "stack_required",
    "stack_nice",
    "visa_sponsorship",
)
CARD_FIELDS = ("job_id", "title", "company", "location")


class EvalDataError(Exception):
    """A dataset or the fit cases are malformed. The message names files and ids, never values."""


@dataclass(frozen=True)
class Row:
    record: str
    kind: str
    field: str
    verdict: Verdict
    expected: Any = None
    actual: Any = None
    hits: int | None = None  # stack fields: expected items found, of `wanted`
    wanted: int | None = None
    extra: int | None = None  # stack fields: items found that are not expected


@dataclass
class Report:
    rows: list[Row] = field(default_factory=list)
    errors: list[tuple[str, str, str]] = field(default_factory=list)  # record, kind, reason


# -- comparison ------------------------------------------------------------------------------


def _text(value: Any) -> str | None:
    if value is None:
        return None
    collapsed = " ".join(str(value).casefold().split())
    return collapsed or None


def _stack(groups: Any) -> frozenset[frozenset[str]]:
    return frozenset(
        frozenset(name for name in (_text(canonical_name(n)) for n in group) if name)
        for group in groups or []
    )


def _salary(value: Any) -> tuple[Any, ...] | None:
    data = value if isinstance(value, dict) else {}
    parts = (
        data.get("min"),
        data.get("max"),
        _text(data.get("currency")),
        _text(data.get("period")),
    )
    if all(part is None for part in parts):
        return None
    low, high = (None if p is None else float(p) for p in parts[:2])
    return (low, high, parts[2], parts[3])


def _normal(name: str, value: Any) -> Any:
    if name == "salary":
        return _salary(value)
    if name in ("stack_required", "stack_nice"):
        return _stack(value) or None
    return _text(value)


def _verdict(name: str, expected: Any, actual: Any) -> Verdict:
    wanted, found = _normal(name, expected), _normal(name, actual)
    if wanted is None and found is None:
        return "match"
    if found is None:
        return "missing"
    if wanted is None or wanted != found:
        return "wrong"
    return "match"


def _items(groups: Any) -> frozenset[str]:
    """All names over all OR-groups as one flat set."""
    return frozenset(name for group in _stack(groups) for name in group)


def compare_vacancy(record: VacancyRecord, actual: VacancyFields) -> list[Row]:
    want = record.expected.model_dump(mode="json")
    got = actual.model_dump(mode="json")
    rows: list[Row] = []
    for name in VACANCY_FIELDS:
        verdict = _verdict(name, want[name], got[name])
        if name in ("stack_required", "stack_nice"):
            expected_items, found_items = _items(want[name]), _items(got[name])
            rows.append(
                Row(
                    record.id,
                    "vacancy",
                    name,
                    verdict,
                    want[name],
                    got[name],
                    hits=len(expected_items & found_items),
                    wanted=len(expected_items),
                    extra=len(found_items - expected_items),
                )
            )
        else:
            rows.append(Row(record.id, "vacancy", name, verdict, want[name], got[name]))
    return rows


def compare_search(record: SearchRecord, actual: SearchPage) -> list[Row]:
    wanted = [item.model_dump(mode="json") for item in record.expected.items]
    found = [card.model_dump(mode="json") for card in actual.cards]
    rows = [
        Row(
            record.id,
            "search",
            "card_count",
            "match"
            if len(wanted) == len(found)
            else ("missing" if len(found) < len(wanted) else "wrong"),
            len(wanted),
            len(found),
        )
    ]
    for name in CARD_FIELDS:
        worst: Verdict = "match"
        shown: tuple[Any, Any] = (None, None)
        for index in range(max(len(wanted), len(found))):
            if index >= len(found):
                verdict: Verdict = "missing"
            elif index >= len(wanted):
                verdict = "wrong"
            else:
                verdict = _verdict(name, wanted[index][name], found[index][name])
            if verdict != "match" and worst == "match":
                worst = verdict
                shown = (
                    wanted[index].get(name) if index < len(wanted) else None,
                    found[index].get(name) if index < len(found) else None,
                )
        rows.append(Row(record.id, "search", name, worst, shown[0], shown[1]))
    return rows


# -- fit cases -------------------------------------------------------------------------------


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class FitProfile(_Strict):
    positions: list[str]
    stack: list[list[str]]
    work_mode: list[str]
    locations: list[str]


class FitVacancy(_Strict):
    title: str
    location: str | None
    work_mode: str | None
    stack_required: list[list[str]]
    stack_nice: list[list[str]]


class FitCase(_Strict):
    id: str
    profile: FitProfile
    vacancy: FitVacancy
    expected: FitVerdict


def load_fit_cases(root: Path = EVALS_ROOT / "fit-cases") -> list[FitCase]:
    try:
        data = json.loads((root / "cases.json").read_text(encoding="utf-8"))
        return [FitCase.model_validate(c) for c in data["cases"]]
    except OSError, ValueError, KeyError, ValidationError:
        raise EvalDataError("fit-cases/cases.json is missing or malformed") from None


def fit_requirements(case: FitCase) -> RequirementsFields:
    return RequirementsFields.model_validate(case.profile.model_dump())


def fit_vacancy(case: FitCase) -> VacancyFields:
    return VacancyFields.model_validate({"company": "Example", **case.vacancy.model_dump()})


# -- running ---------------------------------------------------------------------------------


async def run_dataset(gateway: LlmGateway, root: Path, label: str, report: Report) -> None:
    dataset = load_dataset(root)
    for case in dataset.cases:
        record = case.record
        if record.expected.board != "linkedin":
            continue
        name = f"{label}/{record.id}"
        try:
            if isinstance(record, SearchRecord):
                report.rows += compare_search(
                    record.model_copy(update={"id": name}),
                    await extract_search(gateway, case.page.snapshot),
                )
            else:
                report.rows += compare_vacancy(
                    record.model_copy(update={"id": name}),
                    await extract_vacancy(gateway, case.page.snapshot),
                )
        except ExtractionError as exc:
            report.errors.append((name, record.kind, exc.reason))


async def run_fit(gateway: LlmGateway, cases: list[FitCase], report: Report) -> None:
    for case in cases:
        name = f"fit-cases/{case.id}"
        try:
            verdict = await judge_fit(gateway, fit_requirements(case), fit_vacancy(case))
        except ExtractionError as exc:
            report.errors.append((name, "fit", exc.reason))
            continue
        for question in ("stack", "location"):
            wanted: Fit = getattr(case.expected, question)
            found: Fit = getattr(verdict, question)
            report.rows.append(
                Row(name, "fit", question, "match" if wanted == found else "wrong", wanted, found)
            )


# -- report ----------------------------------------------------------------------------------


def _show(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, default=lambda v: sorted(map(str, v)))


def render(report: Report, *, show_values: bool = False, spent_usd: float | None = None) -> str:
    lines: list[str] = [WARNING, ""] if show_values else []
    by_record: dict[str, list[Row]] = {}
    for row in report.rows:
        by_record.setdefault(row.record, []).append(row)
    for record, rows in by_record.items():
        lines.append(f"== {record} ({rows[0].kind})")
        for row in rows:
            label = row.verdict if row.verdict == "match" else row.verdict.upper()
            lines.append(f"   {label:8} {row.field}")
            if show_values and row.verdict != "match":
                lines.append(
                    f"            expected {_show(row.expected)}, actual {_show(row.actual)}"
                )
    for record, kind, reason in report.errors:
        lines += [f"== {record} ({kind})", f"   ERROR    extraction failed: {reason}"]
    lines.append("")
    lines.append("PER FIELD (kind field: match / missing / wrong)")
    per_field: dict[tuple[str, str], Counter[str]] = {}
    for row in report.rows:
        counts = per_field.setdefault((row.kind, row.field), Counter())
        counts[row.verdict] += 1
        if row.wanted is not None and row.hits is not None and row.extra is not None:
            counts["hits"] += row.hits
            counts["wanted"] += row.wanted
            counts["extra"] += row.extra
    for (kind, name), counts in per_field.items():
        line = f"   {kind} {name}: {counts['match']} / {counts['missing']} / {counts['wrong']}"
        if "wanted" in counts:
            line += f"; items recall {counts['hits']}/{counts['wanted']}, extra {counts['extra']}"
        lines.append(line)
    totals = Counter(row.verdict for row in report.rows)
    summary = (
        f"SUMMARY: {len(by_record)} records, {totals['match']} match, {totals['missing']} missing, "
        f"{totals['wrong']} wrong, {len(report.errors)} errors"
    )
    if spent_usd is not None:
        summary += f"; LLM cost ${spent_usd:.4f}"
    return "\n".join([*lines, summary])


def main(
    argv: list[str] | None = None,
    *,
    gateway: LlmGateway | None = None,
    evals_root: Path = EVALS_ROOT,
) -> int:
    args = argv if argv is not None else sys.argv[1:]
    show_values = "--show-values" in args
    ledger = InMemoryCostLedger()
    if gateway is None:
        if not os.environ.get(KEY_VARIABLE):
            print(f"{KEY_VARIABLE} is not set; see evals/README.md for how to pass the eval key.")
            return 2
        gateway = LlmGateway(ledger, EnvSecretReader(), Settings().llm_monthly_cap_usd)
    report = Report()
    try:
        roots = [(label, evals_root / label) for label in ("synthetic", "private")]
        roots = [(label, root) for label, root in roots if root.is_dir()]
        fit_cases = (
            load_fit_cases(evals_root / "fit-cases") if (evals_root / "fit-cases").is_dir() else []
        )

        async def everything() -> None:
            for label, root in roots:
                await run_dataset(gateway, root, label, report)
            await run_fit(gateway, fit_cases, report)

        asyncio.run(everything())
    except (EvalDataError, DatasetError) as exc:
        print(f"Cannot load the eval files: {exc}")
        return 2
    print(
        render(
            report, show_values=show_values, spent_usd=ledger.month_total(f"{datetime.now():%Y-%m}")
        )
    )
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
