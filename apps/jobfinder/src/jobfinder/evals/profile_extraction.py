"""Local eval of the profile extraction on committed fictional files (spec #26, R11).

Run it by hand with a separate OpenAI project key (see evals/README.md):

    OPENAI_API_KEY=... uv run python -m jobfinder.evals.profile_extraction

It reads only `evals/profile-extraction/`, whose person, companies and contacts are invented, so
the report may print values: for every `missing` or `wrong` field it shows the expected and the
actual value, which is what a prompt fix needs. The key is never printed. It is not a CI gate: it
always exits 0 unless it cannot run at all (exit 2).
"""

import asyncio
import json
import os
import sys
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel

from jobfinder.config import Settings
from jobfinder.domain.files import read_upload
from jobfinder.domain.profiles import RequirementsFields, ResumeFields
from jobfinder.llm.extraction import ExtractionError, extract_requirements, extract_resume
from jobfinder.llm.gateway import LlmGateway
from jobfinder.storage.ledger import InMemoryCostLedger
from jobfinder.storage.secret_reader import OPENAI_API_KEY, NotConfiguredError

DEFAULT_ROOT = Path(__file__).resolve().parents[5] / "evals" / "profile-extraction"
KEY_VARIABLE = "OPENAI_API_KEY"

Verdict = Literal["match", "missing", "wrong"]


class EvalDataError(Exception):
    """The eval folder is malformed. The message names files and case ids, never values."""


@dataclass(frozen=True)
class Case:
    id: str
    kind: Literal["resume", "requirements"]
    file: str
    tags: tuple[str, ...]
    text: str
    expected: BaseModel


@dataclass(frozen=True)
class FieldResult:
    field: str
    verdict: Verdict
    expected: Any
    actual: Any


@dataclass
class CaseResult:
    case: Case
    fields: list[FieldResult] = field(default_factory=list)
    error: str | None = None


def load_cases(root: Path = DEFAULT_ROOT) -> list[Case]:
    try:
        data = json.loads((root / "expected.json").read_text(encoding="utf-8"))
    except OSError, ValueError:
        raise EvalDataError("expected.json is missing or not valid JSON") from None
    cases: list[Case] = []
    for record in data["cases"]:
        case_id = record["id"]
        kind = record["kind"]
        model = ResumeFields if kind == "resume" else RequirementsFields
        try:
            expected = model.model_validate(record["expected"])
            text = read_upload(record["file"], (root / record["file"]).read_bytes())
        except Exception as exc:
            raise EvalDataError(f"case {case_id}: {type(exc).__name__}") from None
        cases.append(Case(case_id, kind, record["file"], tuple(record["tags"]), text, expected))
    return cases


# -- scoring ---------------------------------------------------------------------------------


def _flatten(model: BaseModel) -> dict[str, Any]:
    flat: dict[str, Any] = {}
    for name, value in model.model_dump(mode="json").items():
        if isinstance(getattr(model, name), BaseModel):  # a nested model (salary), not a map
            flat.update({f"{name}.{key}": inner for key, inner in value.items()})
        else:
            flat[name] = value
    return flat


def _norm(value: Any) -> Any:
    """Case and spacing do not matter; the order of a list does not either (stack groups too)."""
    if isinstance(value, str):
        return " ".join(value.casefold().split())
    if isinstance(value, dict):  # a map such as languages: keys and levels are compared
        return tuple(sorted(((_norm(k), _norm(v)) for k, v in value.items()), key=repr))  # pyright: ignore[reportUnknownVariableType, reportUnknownArgumentType, reportUnknownMemberType]
    if isinstance(value, list):
        return tuple(sorted((_norm(item) for item in value), key=repr))  # pyright: ignore[reportUnknownArgumentType, reportUnknownVariableType]
    return value


def _empty(value: Any) -> bool:
    return value is None or value == [] or value == {} or value == ""


def score(expected: BaseModel, actual: BaseModel) -> list[FieldResult]:
    want, got = _flatten(expected), _flatten(actual)
    results: list[FieldResult] = []
    for name, wanted in want.items():
        found = got[name]
        if _empty(wanted) and _empty(found):
            verdict: Verdict = "match"
        elif _empty(found):
            verdict = "missing"
        elif _empty(wanted) or _norm(wanted) != _norm(found):
            verdict = "wrong"
        else:
            verdict = "match"
        results.append(FieldResult(name, verdict, wanted, found))
    return results


# -- running and reporting -------------------------------------------------------------------


async def run_eval(gateway: LlmGateway, cases: list[Case]) -> list[CaseResult]:
    results: list[CaseResult] = []
    for case in cases:
        result = CaseResult(case)
        try:
            if case.kind == "resume":
                actual: BaseModel = await extract_resume(gateway, case.text)
            else:
                actual = await extract_requirements(gateway, case.text)
            result.fields = score(case.expected, actual)
        except ExtractionError as exc:
            result.error = exc.reason
        results.append(result)
    return results


def _show(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False)


def render(results: list[CaseResult], spent_usd: float | None = None) -> str:
    lines: list[str] = []
    totals: dict[str, int] = {"match": 0, "missing": 0, "wrong": 0, "error": 0}
    for result in results:
        lines.append(f"== {result.case.id} ({', '.join(result.case.tags)})")
        if result.error:
            totals["error"] += 1
            lines.append(f"   ERROR: extraction failed: {result.error}")
            continue
        for item in result.fields:
            totals[item.verdict] += 1
            if item.verdict == "match":
                lines.append(f"   match    {item.field}")
            else:
                lines.append(
                    f"   {item.verdict.upper():8} {item.field}: "
                    f"expected {_show(item.expected)}, actual {_show(item.actual)}"
                )
    summary = (
        f"SUMMARY: {len(results)} cases, {totals['match']} match, {totals['missing']} missing, "
        f"{totals['wrong']} wrong, {totals['error']} errors"
    )
    if spent_usd is not None:
        summary += f"; LLM cost ${spent_usd:.4f}"
    return "\n".join([*lines, summary])


class EnvSecretReader:
    """Gives the OpenAI key from the environment of this one command; nothing else."""

    def read(self, name: str) -> str:
        value = os.environ.get(KEY_VARIABLE, "") if name == OPENAI_API_KEY else ""
        if not value:
            raise NotConfiguredError(name)
        return value


def main(argv: list[str] | None = None, *, gateway: LlmGateway | None = None) -> int:
    ledger = InMemoryCostLedger()
    if gateway is None:
        if not os.environ.get(KEY_VARIABLE):
            print(f"{KEY_VARIABLE} is not set; see evals/README.md for how to pass the eval key.")
            return 2
        gateway = LlmGateway(ledger, EnvSecretReader(), Settings().llm_monthly_cap_usd)
    try:
        cases = load_cases()
    except EvalDataError as exc:
        print(f"Cannot load the eval files: {exc}")
        return 2
    results = asyncio.run(run_eval(gateway, cases))
    print(render(results, ledger.month_total(f"{datetime.now():%Y-%m}")))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
