"""Local eval of `dossier-synthesis` on already-verified search results (spec #28, R12).

Run it by hand, in a terminal of your own, with a separate OpenAI project key (see evals/README.md):

    OPENAI_API_KEY=... uv run python -m jobfinder.evals.dossier_extraction [--show-values]

It reads `evals/synthetic/dossiers/cases.json` (committed, invented) and, when it exists,
`evals/private/dossiers/cases.json` (the owner's own, never committed). Each case already holds
`employer-search`-shaped results that have passed R4/R5 (plain code, not what this eval scores)
and an expected `Dossier`. Scored per facet (a recall/extra count over the set of fact texts) and
for `salary_estimate`.

By default the report holds case ids, field names and counts only, never a value. With
`--show-values` it first prints a warning and then the expected and the actual value of every
wrong or missing field, exactly as `evals/vacancy_extraction` does; that output must not be pasted
into a PR, an issue or a chat. The key is never printed. Not a CI gate: exits 0 whatever the
results, 2 only when it cannot run at all.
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
from jobfinder.domain.dossiers import Dossier, DossierFact, SearchResult
from jobfinder.evals.profile_extraction import EnvSecretReader
from jobfinder.llm.dossier import dossier_synthesis
from jobfinder.llm.gateway import BudgetExceeded, LlmError, LlmGateway
from jobfinder.storage.ledger import InMemoryCostLedger

EVALS_ROOT = Path(__file__).resolve().parents[5] / "evals"
KEY_VARIABLE = "OPENAI_API_KEY"
WARNING = (
    "WARNING: this output holds values from private data. Do not paste it into a pull request, "
    "an issue or a chat."
)

Verdict = Literal["match", "missing", "wrong"]
FACETS = ("business", "rating", "pros", "cons", "salary_notes", "interview")


class EvalDataError(Exception):
    """A dossier fixture file is malformed. The message names files and ids, never values."""


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class DossierCase(_Strict):
    id: str
    results: list[SearchResult]
    expected: Dossier


def load_cases(root: Path) -> list[DossierCase]:
    try:
        data = json.loads((root / "cases.json").read_text(encoding="utf-8"))
        return [DossierCase.model_validate(c) for c in data["cases"]]
    except OSError, ValueError, KeyError, ValidationError:
        raise EvalDataError(f"{root / 'cases.json'}: missing or malformed") from None


@dataclass(frozen=True)
class Row:
    case: str
    field: str
    verdict: Verdict
    expected: Any = None
    actual: Any = None
    hits: int | None = None  # a facet: expected fact texts found, of `wanted`
    wanted: int | None = None
    extra: int | None = None  # a facet: fact texts found that were not expected


@dataclass
class Report:
    rows: list[Row] = field(default_factory=list)
    errors: list[tuple[str, str]] = field(default_factory=list)  # case, reason


def _norm(value: str | None) -> str | None:
    if value is None:
        return None
    collapsed = " ".join(value.casefold().split())
    return collapsed or None


def _fact_texts(facts: list[DossierFact]) -> frozenset[str]:
    return frozenset(text for fact in facts if (text := _norm(fact.text)))


def _facet_row(
    case_id: str, facet: str, expected: list[DossierFact], actual: list[DossierFact]
) -> Row:
    wanted_texts, found_texts = _fact_texts(expected), _fact_texts(actual)
    hits = len(wanted_texts & found_texts)
    extra = len(found_texts - wanted_texts)
    if hits < len(wanted_texts):
        verdict: Verdict = "missing"  # some expected text was not found, whatever else was
    elif extra:
        verdict = "wrong"  # every expected text was found, but so was an unexpected one
    else:
        verdict = "match"
    return Row(
        case_id,
        facet,
        verdict,
        [f.text for f in expected],
        [f.text for f in actual],
        hits=hits,
        wanted=len(wanted_texts),
        extra=extra,
    )


def _salary_tuple(dossier: Dossier) -> tuple[Any, ...] | None:
    estimate = dossier.salary_estimate
    if estimate is None:
        return None
    salary = estimate.salary
    return (
        salary.min,
        salary.max,
        _norm(salary.currency),
        _norm(salary.period.value if salary.period else None),
        estimate.basis.value,
        _norm(estimate.country),
    )


def _salary_row(case_id: str, expected: Dossier, actual: Dossier) -> Row:
    wanted, found = _salary_tuple(expected), _salary_tuple(actual)
    if wanted is None and found is None:
        verdict: Verdict = "match"
    elif found is None:
        verdict = "missing"
    elif wanted != found:
        verdict = "wrong"
    else:
        verdict = "match"
    return Row(case_id, "salary_estimate", verdict, wanted, found)


def compare(case_id: str, expected: Dossier, actual: Dossier) -> list[Row]:
    rows = [
        _facet_row(case_id, facet, getattr(expected, facet), getattr(actual, facet))
        for facet in FACETS
    ]
    rows.append(_salary_row(case_id, expected, actual))
    return rows


async def run_cases(gateway: LlmGateway, root: Path, label: str, report: Report) -> None:
    for case in load_cases(root):
        name = f"{label}/{case.id}"
        try:
            actual = await dossier_synthesis(gateway, case.results)
        except LlmError as exc:
            report.errors.append((name, exc.reason))
            continue
        except BudgetExceeded:
            report.errors.append((name, "budget"))
            continue
        report.rows += compare(name, case.expected, actual)


def _show(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, default=lambda v: sorted(map(str, v)))


def render(report: Report, *, show_values: bool = False, spent_usd: float | None = None) -> str:
    lines: list[str] = [WARNING, ""] if show_values else []
    by_case: dict[str, list[Row]] = {}
    for row in report.rows:
        by_case.setdefault(row.case, []).append(row)
    for case, rows in by_case.items():
        lines.append(f"== {case}")
        for row in rows:
            label = row.verdict if row.verdict == "match" else row.verdict.upper()
            lines.append(f"   {label:8} {row.field}")
            if show_values and row.verdict != "match":
                lines.append(
                    f"            expected {_show(row.expected)}, actual {_show(row.actual)}"
                )
    for case, reason in report.errors:
        lines += [f"== {case}", f"   ERROR    dossier-synthesis failed: {reason}"]
    lines.append("")
    lines.append("PER FIELD (field: match / missing / wrong)")
    per_field: dict[str, Counter[str]] = {}
    for row in report.rows:
        counts = per_field.setdefault(row.field, Counter())
        counts[row.verdict] += 1
        if row.wanted is not None and row.hits is not None and row.extra is not None:
            counts["hits"] += row.hits
            counts["wanted"] += row.wanted
            counts["extra"] += row.extra
    for name, counts in per_field.items():
        line = f"   {name}: {counts['match']} / {counts['missing']} / {counts['wrong']}"
        if "wanted" in counts:
            line += f"; items recall {counts['hits']}/{counts['wanted']}, extra {counts['extra']}"
        lines.append(line)
    totals = Counter(row.verdict for row in report.rows)
    summary = (
        f"SUMMARY: {len(by_case)} cases, {totals['match']} match, {totals['missing']} missing, "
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
        roots = [(label, evals_root / label / "dossiers") for label in ("synthetic", "private")]
        roots = [(label, root) for label, root in roots if root.is_dir()]

        async def everything() -> None:
            for label, root in roots:
                await run_cases(gateway, root, label, report)

        asyncio.run(everything())
    except EvalDataError as exc:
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
