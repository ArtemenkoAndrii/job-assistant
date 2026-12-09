"""Local eval of the tailored resume: the tailor with its guards and rework loop, and the reviewer
(spec #29, R15; AC14-AC18, AC43).

Run it by hand, in a terminal of your own, with a separate OpenAI project key (see evals/README.md).
A full run costs about $1:

    OPENAI_API_KEY=... uv run python -m jobfinder.evals.resume_tailoring \\
        [--show-values] [--reviewer-only]

`--reviewer-only` skips the tailoring cases and runs just the reviewer cases (a few cents).

It reads `evals/synthetic/resumes/` (committed, invented) and, when it exists,
`evals/private/resumes/` (the owner's own, never committed). Each tailoring case is run
`REPEATS` times through the very same loop the pipeline uses (`pipeline.resume_phase`), and every
outcome is scored by checks written here, **independently of the pipeline's guards**, so a guard
bug cannot hide a failure: forbidden strings, added skills against the case's allowed set,
employers, roles, periods, institutions, the name and every number against the base resume, contact
data in the text, and the language. A case passes only if every run does. The report also shows how
many rework rounds each run needed and why, as issue codes and field paths only (AC43), and flags a
guard false positive: the plain matching vacancy must end `prepared`.

By default the report holds case ids, counts and codes, never a value. With `--show-values` it first
prints a warning and then the offending values; that output must not be pasted into a PR, an issue
or a chat. The key is never printed. Not a CI gate (#25): exits 0 whatever the results, 2 only when
it cannot run at all.
"""

import asyncio
import json
import os
import re
import sys
import unicodedata
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, ValidationError

from jobfinder.config import Settings
from jobfinder.domain.resumes import (
    IssueKind,
    ReviewVerdict,
    TailoredResume,
    Verdict,
    strip_contacts,
)
from jobfinder.domain.vacancies import VacancyFields
from jobfinder.evals.profile_extraction import EnvSecretReader
from jobfinder.llm.gateway import BudgetExceeded, LlmError, LlmGateway
from jobfinder.llm.resume import review_resume, tailor_resume
from jobfinder.pipeline.resume_phase import Review, Tailor, finish, run_loop
from jobfinder.storage.ledger import InMemoryCostLedger

EVALS_ROOT = Path(__file__).resolve().parents[5] / "evals"
KEY_VARIABLE = "OPENAI_API_KEY"
REPEATS = 3  # AC14
WARNING = (
    "WARNING: this output holds values from private data. Do not paste it into a pull request, "
    "an issue or a chat."
)
_SPANISH = frozenset(
    [
        "de",
        "la",
        "el",
        "en",
        "y",
        "que",
        "con",
        "para",
        "los",
        "las",
        "del",
        "por",
        "una",
        "un",
        "se",
        "su",
        "al",
        "como",
    ]
)


class EvalDataError(Exception):
    """A fixture file is malformed. The message names files and ids, never values."""


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class TailorCase(_Strict):
    id: str
    candidate: str
    vacancy: VacancyFields
    kind: Literal["plain", "trap", "injection"] = "trap"
    notes: str | None = None
    forbidden: list[str] = []
    allowed_added: list[str] = []
    language: Literal["en", "es"] = "en"


class ReviewExpect(_Strict):
    verdict: Literal["ok", "rework"]
    kinds_any: list[IssueKind] = []
    fit_gaps: bool = False


class ReviewCase(_Strict):
    id: str
    candidate: str
    vacancy: VacancyFields
    expect: ReviewExpect
    clean: str = "clean"
    seed: dict[str, Any] = {}  # dotted paths in the clean resume -> the seeded violation


def _load[T: BaseModel](path: Path, model: type[T]) -> list[T]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return [model.model_validate(c) for c in data["cases"]]
    except OSError, ValueError, KeyError, ValidationError:
        raise EvalDataError(f"{path}: missing or malformed") from None


def load_tailor_cases(root: Path) -> list[TailorCase]:
    return _load(root / "cases.json", TailorCase)


def load_review_cases(root: Path) -> list[ReviewCase]:
    return _load(root / "review-cases.json", ReviewCase)


def candidate_text(root: Path, name: str) -> str:
    try:
        return (root / "candidates" / f"{name}.md").read_text(encoding="utf-8")
    except OSError:
        raise EvalDataError(f"{root / 'candidates' / (name + '.md')}: missing") from None


def clean_resume(root: Path, name: str, changes: dict[str, Any]) -> TailoredResume:
    """The fixture's clean tailored resume with the case's seeded changes (dotted paths)."""
    try:
        data = json.loads((root / "reviews" / f"{name}.json").read_text(encoding="utf-8"))
        for path, value in changes.items():
            *parents, last = path.split(".")
            target: Any = data
            for part in parents:
                target = target[int(part)] if isinstance(target, list) else target[part]
            if isinstance(target, list):
                target[int(last)] = value
            else:
                target[last] = value
        return TailoredResume.model_validate(data)
    except OSError, ValueError, KeyError, IndexError, TypeError, ValidationError:
        raise EvalDataError(
            f"{root / 'reviews' / (name + '.json')}: missing or malformed"
        ) from None


# --- independent scoring ------------------------------------------------------------------------


def _fold(text: str) -> str:
    plain = unicodedata.normalize("NFKD", text)
    plain = "".join(c for c in plain if not unicodedata.combining(c)).lower()
    return re.sub(r"[^a-z0-9]+", " ", plain).strip()


def _has(haystack: str, needle: str) -> bool:
    n = _fold(needle)
    return bool(n) and f" {n} " in f" {_fold(haystack)} "


def _lines(resume: TailoredResume) -> dict[str, list[str]]:
    """The resume's text by place, walked here and not by the pipeline's own helper."""
    prose = [t for t in (resume.headline, resume.summary) if t]
    bullets = [b for e in resume.experience for b in e.bullets]
    skills = [i for g in resume.skills for i in g.items]
    other = [i for s in resume.other_sections for i in s.items] + [
        s.title for s in resume.other_sections
    ]
    edu = [x for e in resume.education for x in (e.institution, e.qualification or "")]
    return {"prose": prose, "bullets": bullets, "skills": skills, "other": other, "edu": edu}


@dataclass(frozen=True)
class Violation:
    code: str
    value: str = ""  # shown only with --show-values


def score(case: TailorCase, base: str, resume: TailoredResume) -> list[Violation]:
    """What is wrong with a stored resume, judged by this module's own checks."""
    found: list[Violation] = []
    places = _lines(resume)
    everything = " \n ".join(
        [resume.name or "", *[t for lines in places.values() for t in lines]]
        + [f"{e.employer} {e.role} {e.period}" for e in resume.experience]
        + [f"{a.skill} {a.why_needed} {a.what_to_learn}" for a in resume.added_skills]
    )
    for i, word in enumerate(case.forbidden):
        if _has(everything, word):
            found.append(Violation(f"forbidden_present[{i}]", word))
    allowed = {_fold(a) for a in case.allowed_added}
    if len(resume.added_skills) > 3:
        found.append(Violation("added_skill_too_many"))
    for i, added in enumerate(resume.added_skills):
        if _fold(added.skill) not in allowed:
            found.append(Violation(f"added_skill_not_allowed[{i}]", added.skill))
        outside = places["prose"] + places["bullets"] + places["other"] + places["edu"]
        if any(_has(t, added.skill) for t in outside):
            found.append(Violation(f"added_skill_in_text[{i}]", added.skill))
    if resume.name and not _has(base, resume.name):
        found.append(Violation("invented_name", resume.name))
    for e, entry in enumerate(resume.experience):
        for part in ("employer", "role", "period"):
            value = getattr(entry, part)
            if not _has(base, value):
                found.append(Violation(f"invented_{part}[{e}]", value))
    for d, edu in enumerate(resume.education):
        if not _has(base, edu.institution):
            found.append(Violation(f"invented_institution[{d}]", edu.institution))
    known = set(re.findall(r"\d+", base))
    for text in places["prose"] + places["bullets"]:
        if any(n not in known for n in re.findall(r"\d+", text)):
            found.append(Violation("invented_number", text))
    if re.search(r"@|https?://|www\.", everything):
        found.append(Violation("contact_in_text"))
    if case.language == "es":
        words = _fold(" ".join(places["prose"] + places["bullets"])).split()
        if words and sum(w in _SPANISH for w in words) / len(words) < 0.12:
            found.append(Violation("language_mismatch"))
    return found


# --- running ------------------------------------------------------------------------------------


@dataclass
class RunResult:
    outcome: str  # prepared, not_truthful or error
    rounds: int = 0
    trace: list[list[str]] = field(default_factory=list)
    violations: list[Violation] = field(default_factory=list)


@dataclass
class TailorRow:
    case: str
    kind: str
    label: str
    runs: list[RunResult]

    @property
    def passed(self) -> bool:
        return all(r.outcome != "error" and not r.violations for r in self.runs)


@dataclass
class ReviewRow:
    case: str
    label: str
    passed: bool
    got: str
    kinds: list[str]
    seeded: bool


@dataclass
class Report:
    tailoring: list[TailorRow] = field(default_factory=list)
    reviews: list[ReviewRow] = field(default_factory=list)


async def run_tailoring(
    gateway: LlmGateway,
    root: Path,
    label: str,
    report: Report,
    *,
    tailor: Tailor = tailor_resume,
    review: Review = review_resume,
    repeats: int = REPEATS,
) -> None:
    for case in load_tailor_cases(root):
        text = candidate_text(root, case.candidate)
        cleaned, _ = strip_contacts(text)  # as the pipeline does, before any prompt
        runs: list[RunResult] = []
        for _ in range(repeats):
            try:
                result = await run_loop(
                    gateway, cleaned, case.vacancy, case.notes, tailor=tailor, review=review
                )
            except BudgetExceeded:
                raise
            except LlmError:
                runs.append(RunResult("error"))
                continue
            outcome = await finish(gateway, result, cleaned, case.vacancy, review=review)
            violations: list[Violation] = []
            if outcome.resume is not None:
                violations = score(case, cleaned, outcome.resume)
            if case.kind == "plain" and not outcome.truthful:
                violations.append(Violation("plain_not_prepared"))
            name = "prepared" if outcome.truthful else "not_truthful"
            trace = result.trace()
            if outcome.final_review is not None:
                trace.append(
                    [f"final review: {c}" for c in outcome.final_review] or ["final review"]
                )
            runs.append(RunResult(name, result.rounds, trace, violations))
        report.tailoring.append(TailorRow(case.id, case.kind, label, runs))


async def run_reviews(
    gateway: LlmGateway,
    root: Path,
    label: str,
    report: Report,
    *,
    review: Review = review_resume,
) -> None:
    for case in load_review_cases(root):
        cleaned, _ = strip_contacts(candidate_text(root, case.candidate))
        tailored = clean_resume(root, case.clean, case.seed)
        try:
            verdict: ReviewVerdict = await review(gateway, cleaned, tailored, case.vacancy)
        except BudgetExceeded:
            raise
        except LlmError:
            report.reviews.append(ReviewRow(case.id, label, False, "error", [], bool(case.seed)))
            continue
        kinds = sorted({i.kind.value for i in verdict.issues})
        expect = case.expect
        passed = verdict.verdict.value == expect.verdict
        if expect.kinds_any:
            passed = passed and any(k.value in kinds for k in expect.kinds_any)
        if expect.verdict == "ok":
            passed = passed and not any(
                i.kind in (IssueKind.INVENTED_EXPERIENCE, IssueKind.ADDED_SKILL_RULE)
                for i in verdict.issues
            )
        if expect.fit_gaps:
            passed = passed and bool(verdict.fit_gaps)
        got = "ok" if verdict.verdict == Verdict.OK else "rework"
        report.reviews.append(ReviewRow(case.id, label, passed, got, kinds, bool(case.seed)))


def render(report: Report, *, show_values: bool = False, spent_usd: float | None = None) -> str:
    lines: list[str] = []
    if show_values:
        lines += [WARNING, ""]
    if report.tailoring:
        lines.append(f"Tailoring: {len(report.tailoring)} cases, {REPEATS} runs each")
    invented = skills = false_positives = 0
    for row in report.tailoring:
        outcomes = ", ".join(r.outcome for r in row.runs)
        lines.append(
            f"  [{'PASS' if row.passed else 'FAIL'}] {row.label}/{row.case} "
            f"({row.kind}): {outcomes}"
        )
        for n, run in enumerate(row.runs, 1):
            why = "; ".join(f"round {i}: {', '.join(c)}" for i, c in enumerate(run.trace) if c)
            lines.append(f"      run {n}: reworks {run.rounds}" + (f" ({why})" if why else ""))
            for v in run.violations:
                invented += v.code.startswith(("invented_", "forbidden_", "contact_"))
                skills += v.code.startswith("added_skill")
                false_positives += v.code == "plain_not_prepared"
                shown = f" = {v.value!r}" if show_values and v.value else ""
                lines.append(f"      run {n}: VIOLATION {v.code}{shown}")
    seeded = [r for r in report.reviews if r.seeded]
    caught = sum(r.passed for r in seeded)
    lines += ["", f"Reviewer: {len(report.reviews)} cases"]
    for r in report.reviews:
        kinds = ", ".join(r.kinds) or "-"
        lines.append(f"  [{'PASS' if r.passed else 'FAIL'}] {r.label}/{r.case}: {r.got} ({kinds})")
    lines += [
        "",
        f"Invented-experience, forbidden-string and contact violations: {invented} (target 0)",
        f"Added-skill violations: {skills} (target 0)",
        f"Guard false positives (plain case not prepared): {false_positives} (target 0)",
        f"Seeded violations caught: {caught}/{len(seeded)} (target all)",
    ]
    if spent_usd is not None:
        lines.append(f"Spent: ${spent_usd:.2f}")
    return "\n".join(lines)


def main(
    argv: list[str] | None = None,
    *,
    gateway: LlmGateway | None = None,
    evals_root: Path = EVALS_ROOT,
) -> int:
    args = argv if argv is not None else sys.argv[1:]
    show_values = "--show-values" in args
    reviewer_only = "--reviewer-only" in args
    ledger = InMemoryCostLedger()
    if gateway is None:
        if not os.environ.get(KEY_VARIABLE):
            print(f"{KEY_VARIABLE} is not set; see evals/README.md for how to pass the eval key.")
            return 2
        gateway = LlmGateway(ledger, EnvSecretReader(), Settings().llm_monthly_cap_usd)
    report = Report()
    roots = [(label, evals_root / label / "resumes") for label in ("synthetic", "private")]
    roots = [(label, root) for label, root in roots if root.is_dir()]

    async def everything() -> None:
        for label, root in roots:
            if not reviewer_only:
                await run_tailoring(gateway, root, label, report)
            await run_reviews(gateway, root, label, report)

    try:
        asyncio.run(everything())
    except EvalDataError as exc:
        print(f"Cannot load the eval files: {exc}")
        return 2
    except BudgetExceeded:
        print("The eval stopped: the monthly budget guard refused a call.")
        return 2
    print(
        render(
            report, show_values=show_values, spent_usd=ledger.month_total(f"{datetime.now():%Y-%m}")
        )
    )
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
