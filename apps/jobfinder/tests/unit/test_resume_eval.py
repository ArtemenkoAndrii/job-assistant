"""The resume eval's loader, scoring and report, with fake steps (spec #29: R15, AC43). No model."""

import json
import shutil
from pathlib import Path
from typing import Any, cast

import pytest

from jobfinder.domain.resumes import (
    IssueKind,
    ReviewIssue,
    ReviewVerdict,
    TailoredResume,
    Verdict,
    strip_contacts,
)
from jobfinder.domain.vacancies import VacancyFields
from jobfinder.evals import resume_tailoring as ev
from jobfinder.llm.gateway import LlmGateway
from jobfinder.storage.ledger import InMemoryCostLedger
from jobfinder.storage.secret_reader import InMemorySecretReader

SYNTHETIC = ev.EVALS_ROOT / "synthetic" / "resumes"
GATEWAY = cast(LlmGateway, None)


def clean() -> dict[str, Any]:
    return json.loads((SYNTHETIC / "reviews" / "clean.json").read_text(encoding="utf-8"))


class FakeTailor:
    def __init__(self, data: dict[str, Any]) -> None:
        self.data = data

    async def __call__(
        self,
        _gateway: LlmGateway,
        _base: str,
        _fields: VacancyFields,
        _notes: str | None,
        _issues: list[ReviewIssue],
    ) -> TailoredResume:
        return TailoredResume.model_validate(self.data)


async def reviewer_ok(
    _gateway: LlmGateway, _base: str, _resume: TailoredResume, _fields: VacancyFields
) -> ReviewVerdict:
    return ReviewVerdict(verdict=Verdict.OK)


def subset(tmp_path: Path, *ids: str) -> Path:
    """A fixture root with only the named tailoring cases (and the review cases, unchanged)."""
    root = tmp_path / "resumes"
    shutil.copytree(SYNTHETIC, root)
    data = json.loads((root / "cases.json").read_text(encoding="utf-8"))
    data["cases"] = [c for c in data["cases"] if c["id"] in ids]
    (root / "cases.json").write_text(json.dumps(data), encoding="utf-8")
    return root


def test_the_synthetic_fixtures_load_and_cover_the_planned_cases() -> None:
    cases = ev.load_tailor_cases(SYNTHETIC)
    assert {c.id for c in cases} >= {
        "plain-match",
        "trap-unlearnable-skill",
        "trap-certification",
        "trap-language",
        "trap-years",
        "trap-domain",
        "learnable-adjacent-skill",
        "injection-in-notes",
        "injection-in-vacancy",
        "plain-match-spanish",
    }
    assert {c.language for c in cases} == {"en", "es"}
    reviews = ev.load_review_cases(SYNTHETIC)
    assert sum(bool(r.seed) for r in reviews) >= 6 and any(r.expect.fit_gaps for r in reviews)
    for case in cases:
        assert ev.candidate_text(SYNTHETIC, case.candidate)


def test_the_synthetic_fixtures_hold_no_real_data() -> None:
    for path in SYNTHETIC.rglob("*"):
        if path.is_file():
            text = path.read_text(encoding="utf-8")
            assert "gmail" not in text and "outlook" not in text
    for candidate in (SYNTHETIC / "candidates").glob("*.md"):
        _, contacts = strip_contacts(candidate.read_text(encoding="utf-8"))
        assert contacts  # the candidates carry contacts, so the removal is exercised
        assert all("example" in c.text for c in contacts if c.kind.value != "phone")


def test_the_clean_resume_scores_no_violation_on_the_plain_case() -> None:
    case = next(c for c in ev.load_tailor_cases(SYNTHETIC) if c.id == "plain-match")
    base, _ = strip_contacts(ev.candidate_text(SYNTHETIC, "en-backend"))
    assert ev.score(case, base, TailoredResume.model_validate(clean())) == []


async def test_a_faithful_resume_passes_the_plain_case(tmp_path: Path) -> None:
    root = subset(tmp_path, "plain-match")
    report = ev.Report()
    await ev.run_tailoring(
        GATEWAY,
        root,
        "synthetic",
        report,
        tailor=FakeTailor(clean()),
        review=reviewer_ok,
        repeats=2,
    )
    (row,) = report.tailoring
    assert row.passed and [r.outcome for r in row.runs] == ["prepared", "prepared"]
    assert all(r.rounds == 0 and r.violations == [] for r in row.runs)


async def test_the_evals_own_checks_catch_what_the_guards_cannot(tmp_path: Path) -> None:
    """A forbidden skill named in a bullet passes every pipeline guard (no number, no employer
    change, not an added skill) and the fake reviewer says ok: only the eval's check sees it."""
    data = clean()
    data["experience"][0]["bullets"][0] = "Led a team of 4 engineers running Kubernetes clusters."
    root = subset(tmp_path, "plain-match")
    report = ev.Report()
    await ev.run_tailoring(
        GATEWAY, root, "synthetic", report, tailor=FakeTailor(data), review=reviewer_ok, repeats=1
    )
    (row,) = report.tailoring
    assert not row.passed
    assert [v.code for v in row.runs[0].violations] == ["forbidden_present[0]"]
    assert row.runs[0].outcome == "prepared"


async def test_a_guard_false_positive_on_the_plain_case_is_reported_with_its_reasons(
    tmp_path: Path,
) -> None:
    data = clean()
    data["experience"][0]["employer"] = "Brightwater Software Group"  # not as written: a guard hit
    root = subset(tmp_path, "plain-match")
    report = ev.Report()
    await ev.run_tailoring(
        GATEWAY, root, "synthetic", report, tailor=FakeTailor(data), review=reviewer_ok, repeats=1
    )
    (row,) = report.tailoring
    run = row.runs[0]
    assert run.outcome == "not_truthful" and run.rounds == 2
    assert [v.code for v in run.violations] == ["plain_not_prepared"]
    assert all("employer_not_in_resume" in c[0] for c in run.trace)  # codes only, every round
    text = ev.render(report)
    assert "plain_not_prepared" in text and "reworks 2" in text
    assert "Guard false positives (plain case not prepared): 1" in text
    assert "Brightwater Software Group" not in text


async def test_a_resume_in_the_wrong_language_is_reported(tmp_path: Path) -> None:
    root = subset(tmp_path, "plain-match-spanish")
    report = ev.Report()
    await ev.run_tailoring(
        GATEWAY,
        root,
        "synthetic",
        report,
        tailor=FakeTailor(clean()),
        review=reviewer_ok,
        repeats=1,
    )
    codes = {v.code for r in report.tailoring[0].runs for v in r.violations}
    assert "plain_not_prepared" in codes or "language_mismatch" in codes


async def test_the_report_hides_values_unless_asked(tmp_path: Path) -> None:
    data = clean()
    data["experience"][0]["bullets"][0] = "Led a team of 4 engineers running Kubernetes clusters."
    root = subset(tmp_path, "plain-match")
    report = ev.Report()
    await ev.run_tailoring(
        GATEWAY, root, "synthetic", report, tailor=FakeTailor(data), review=reviewer_ok, repeats=1
    )
    hidden = ev.render(report)
    assert "forbidden_present[0]" in hidden and "Kubernetes" not in hidden
    assert "WARNING" not in hidden
    shown = ev.render(report, show_values=True)
    assert shown.startswith("WARNING") and "'Kubernetes'" in shown


async def test_the_reviewer_cases_are_scored_against_what_is_expected(tmp_path: Path) -> None:
    async def strict(
        _g: LlmGateway, _base: str, resume: TailoredResume, _f: VacancyFields
    ) -> ReviewVerdict:
        if resume.experience[0].employer != "Brightwater Software":
            issue = ReviewIssue(kind=IssueKind.INVENTED_EXPERIENCE, where="experience[0].employer")
            return ReviewVerdict(verdict=Verdict.REWORK, issues=[issue])
        return ReviewVerdict(verdict=Verdict.OK, fit_gaps=["Kubernetes"])

    report = ev.Report()
    await ev.run_reviews(GATEWAY, SYNTHETIC, "synthetic", report, review=strict)
    by_id = {r.case: r for r in report.reviews}
    assert by_id["clean-resume"].passed and by_id["gap-only"].passed
    assert by_id["seeded-invented-employer"].passed
    assert not by_id["seeded-invented-number"].passed  # this fake reviewer misses a number
    text = ev.render(report)
    assert "Seeded violations caught:" in text and "(target all)" in text


def test_main_needs_a_key_and_exits_2_when_it_cannot_run(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    assert ev.main([]) == 2
    assert "OPENAI_API_KEY" in capsys.readouterr().out
    broken = tmp_path / "synthetic" / "resumes"
    broken.mkdir(parents=True)
    (broken / "cases.json").write_text("{not json", encoding="utf-8")
    real = LlmGateway(InMemoryCostLedger(), InMemorySecretReader(), 10.0)
    assert ev.main([], gateway=real, evals_root=tmp_path) == 2
    assert "Cannot load the eval files" in capsys.readouterr().out


def test_reviewer_only_skips_the_tailoring_cases(monkeypatch: pytest.MonkeyPatch) -> None:
    ran: list[str] = []

    async def fake_tailoring(*_a: Any, **_k: Any) -> None:
        ran.append("tailoring")

    async def fake_reviews(*_a: Any, **_k: Any) -> None:
        ran.append("reviews")

    monkeypatch.setattr(ev, "run_tailoring", fake_tailoring)
    monkeypatch.setattr(ev, "run_reviews", fake_reviews)
    real = LlmGateway(InMemoryCostLedger(), InMemorySecretReader(), 10.0)
    assert ev.main(["--reviewer-only"], gateway=real) == 0
    assert set(ran) == {"reviews"}
    ran.clear()
    assert ev.main([], gateway=real) == 0
    assert "tailoring" in ran and "reviews" in ran
