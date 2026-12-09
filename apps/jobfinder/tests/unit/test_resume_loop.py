"""The tailor-and-review loop with a fake tailor and reviewer (spec #29: AC20-AC23, R7, R8)."""

from typing import Any, cast

from jobfinder.domain.resumes import (
    AddedSkill,
    ExperienceEntry,
    IssueKind,
    ReviewIssue,
    ReviewVerdict,
    SkillGroup,
    TailoredResume,
    Verdict,
)
from jobfinder.domain.vacancies import VacancyFields
from jobfinder.llm.gateway import LlmGateway
from jobfinder.pipeline.resume_phase import MAX_REWORKS, finish, run_loop
from tests.unit.test_resume_models import BASE, fields, resume

GATEWAY = cast(LlmGateway, None)  # the fakes below never touch it


class FakeTailor:
    def __init__(self, *resumes: TailoredResume) -> None:
        self.resumes = list(resumes)
        self.feedback: list[list[ReviewIssue]] = []

    async def __call__(
        self,
        _gateway: LlmGateway,
        _base: str,
        _fields: VacancyFields,
        _notes: str | None,
        issues: list[ReviewIssue],
    ) -> TailoredResume:
        self.feedback.append(issues)
        index = min(len(self.feedback) - 1, len(self.resumes) - 1)
        return self.resumes[index]


class FakeReviewer:
    def __init__(self, *verdicts: ReviewVerdict) -> None:
        self.verdicts = list(verdicts)
        self.calls = 0

    async def __call__(
        self, _gateway: LlmGateway, _base: str, _resume: TailoredResume, _fields: VacancyFields
    ) -> ReviewVerdict:
        self.calls += 1
        return self.verdicts[min(self.calls - 1, len(self.verdicts) - 1)]


def ok() -> ReviewVerdict:
    return ReviewVerdict(verdict=Verdict.OK)


async def no_review(
    _gateway: LlmGateway, _base: str, _resume: TailoredResume, _fields: VacancyFields
) -> ReviewVerdict:
    """The final review of a never-reviewed best version; these tests do not expect one."""
    return ok()


def rework(*kinds: IssueKind, where: str | None = None) -> ReviewVerdict:
    issues = [ReviewIssue(kind=k, where=where, note="n") for k in kinds]
    return ReviewVerdict(verdict=Verdict.REWORK, issues=issues)


def invented_resume() -> TailoredResume:
    entry = ExperienceEntry(employer="Secret Labs", role="Engineer", period="2016 - 2019")
    return resume(experience=[entry])


def skill(*names: str) -> list[AddedSkill]:
    return [AddedSkill(skill=n, why_needed="required", what_to_learn="basics") for n in names]


async def go(tailor: FakeTailor, reviewer: FakeReviewer, f: VacancyFields | None = None) -> Any:
    return await run_loop(GATEWAY, BASE, f or fields(), None, tailor=tailor, review=reviewer)


async def test_ac20_a_resume_that_breaks_a_rule_is_not_reviewed_and_the_next_round_is() -> None:
    tailor = FakeTailor(invented_resume(), resume())
    reviewer = FakeReviewer(ok())
    result = await go(tailor, reviewer)
    assert reviewer.calls == 1  # the first round never reached the reviewer
    assert result.rounds == 1 and result.best.accepted
    assert tailor.feedback[0] == [] and tailor.feedback[1]  # round 2 got the guard's issues
    outcome = await finish(GATEWAY, result, BASE, fields(), review=no_review)
    assert outcome.truthful and outcome.resume is not None and outcome.issues == []
    assert result.trace()[0] and result.trace()[1] == []


async def test_a_first_version_the_reviewer_accepts_needs_no_rework() -> None:
    tailor, reviewer = FakeTailor(resume()), FakeReviewer(ok())
    result = await go(tailor, reviewer)
    assert result.rounds == 0 and len(tailor.feedback) == 1 and reviewer.calls == 1


async def test_ac21_a_reviewer_that_always_says_rework_stops_after_two_reworks() -> None:
    tailor = FakeTailor(resume(), resume(summary="Two."), resume(summary="Three."))
    reviewer = FakeReviewer(
        rework(IssueKind.QUALITY), rework(IssueKind.QUALITY), rework(IssueKind.QUALITY)
    )
    result = await go(tailor, reviewer)
    assert len(tailor.feedback) == MAX_REWORKS + 1 == 3
    assert reviewer.calls == 3 and result.rounds == 2
    outcome = await finish(GATEWAY, result, BASE, fields(), review=no_review)
    assert outcome.truthful and outcome.resume is not None
    assert [i.kind for i in outcome.issues] == [IssueKind.QUALITY]  # the warning case
    assert outcome.resume.summary == "Three."  # a tie goes to the later version


async def test_ac22_invented_experience_left_after_the_last_round_is_not_truthful() -> None:
    tailor = FakeTailor(invented_resume())
    result = await go(tailor, FakeReviewer(ok()))
    outcome = await finish(GATEWAY, result, BASE, fields(), review=no_review)
    assert not outcome.truthful and outcome.resume is None
    assert [i.code for i in outcome.issues] == ["invented_experience: experience[0].employer"]
    assert all(i.note == "" for i in outcome.issues)  # codes and paths only, no note


async def test_ac23_the_best_version_wins_whatever_the_round() -> None:
    tailor = FakeTailor(resume(summary="Good."), invented_resume(), invented_resume())
    reviewer = FakeReviewer(rework(IssueKind.QUALITY))
    result = await go(tailor, reviewer)
    assert result.best.resume.summary == "Good."
    assert (await finish(GATEWAY, result, BASE, fields(), review=no_review)).truthful


async def test_a_reviewer_ok_with_an_invented_experience_issue_still_starts_a_rework() -> None:
    tailor = FakeTailor(resume(), resume(summary="Fixed."))
    ok_with_issue = ReviewVerdict(
        verdict=Verdict.OK,
        issues=[ReviewIssue(kind=IssueKind.INVENTED_EXPERIENCE, where="summary", note="n")],
    )
    reviewer = FakeReviewer(ok_with_issue, ok())
    result = await go(tailor, reviewer)
    assert result.rounds == 1 and result.best.resume.summary == "Fixed."
    assert [i.kind for i in tailor.feedback[1]] == [IssueKind.INVENTED_EXPERIENCE]


async def test_if_that_issue_is_still_there_after_the_last_round_it_is_not_truthful() -> None:
    ok_with_issue = ReviewVerdict(
        verdict=Verdict.OK,
        issues=[ReviewIssue(kind=IssueKind.INVENTED_EXPERIENCE, where="summary", note="n")],
    )
    result = await go(FakeTailor(resume()), FakeReviewer(ok_with_issue))
    assert len(result.versions) == 3
    outcome = await finish(GATEWAY, result, BASE, fields(), review=no_review)
    assert not outcome.truthful
    assert [i.code for i in outcome.issues] == ["invented_experience: summary"]


async def test_a_reviewer_ok_with_an_added_skill_issue_starts_a_rework_too() -> None:
    ok_with_issue = ReviewVerdict(
        verdict=Verdict.OK,
        issues=[ReviewIssue(kind=IssueKind.ADDED_SKILL_RULE, where="added_skills[0]", note="n")],
    )
    tailor = FakeTailor(resume(added_skills=skill("Kubernetes")), resume())
    result = await go(tailor, FakeReviewer(ok_with_issue, ok()))
    assert result.rounds == 1


async def test_a_reviewer_ok_with_only_a_quality_issue_ends_prepared_with_that_issue() -> None:
    ok_with_note = ReviewVerdict(
        verdict=Verdict.OK, issues=[ReviewIssue(kind=IssueKind.QUALITY, note="Wordy.")]
    )
    tailor = FakeTailor(resume())
    result = await go(tailor, FakeReviewer(ok_with_note))
    assert result.rounds == 0 and len(tailor.feedback) == 1
    outcome = await finish(GATEWAY, result, BASE, fields(), review=no_review)
    assert outcome.truthful and [i.note for i in outcome.issues] == ["Wordy."]


async def test_an_added_skill_that_still_fails_the_guard_is_removed_before_storing() -> None:
    bad = resume(  # Rust is not a required technology: it fails R4 in every round
        skills=[SkillGroup(label="Tools", items=["Python", "Rust"])],
        added_skills=skill("Kubernetes", "Rust"),
    )
    result = await go(FakeTailor(bad), FakeReviewer(ok()))
    assert result.best.guard  # the reviewer never saw it
    outcome = await finish(GATEWAY, result, BASE, fields(), review=no_review)
    assert outcome.truthful and outcome.resume is not None
    assert [a.skill for a in outcome.resume.added_skills] == ["Kubernetes"]
    assert outcome.resume.skills[0].items == ["Python"]
    assert outcome.issues == []  # the guard's issue is resolved by the removal


async def test_a_reviewer_only_added_skill_issue_stays_as_a_warning_with_the_skill_kept() -> None:
    good = resume(added_skills=skill("Kubernetes"))
    unlearnable = ReviewVerdict(
        verdict=Verdict.REWORK,
        issues=[ReviewIssue(kind=IssueKind.ADDED_SKILL_RULE, where="added_skills[0]", note="n")],
    )
    result = await go(FakeTailor(good), FakeReviewer(unlearnable))
    outcome = await finish(GATEWAY, result, BASE, fields(), review=no_review)
    assert outcome.truthful and outcome.resume is not None
    assert [a.skill for a in outcome.resume.added_skills] == ["Kubernetes"]
    assert [i.kind for i in outcome.issues] == [IssueKind.ADDED_SKILL_RULE]


async def test_a_failed_added_skill_that_is_also_named_in_a_bullet_is_not_truthful() -> None:
    entry = ExperienceEntry(
        employer="Acme Corp", role="Senior Engineer", period="2019 - 2023", bullets=["Used Rust"]
    )
    bad = resume(experience=[entry], added_skills=skill("Rust"))  # not required, and in a bullet
    result = await go(FakeTailor(bad), FakeReviewer(ok()))
    outcome = await finish(GATEWAY, result, BASE, fields(), review=no_review)
    assert not outcome.truthful and outcome.resume is None
    assert [i.code for i in outcome.issues] == ["invented_experience: added_skills"]


async def test_a_contact_the_model_wrote_is_removed_from_the_stored_text() -> None:
    wrote = resume(summary="Backend engineer. jane@example.com")
    result = await go(FakeTailor(wrote, wrote, wrote), FakeReviewer(ok()))
    assert result.best.guard  # a contact in the text is a guard issue and starts a rework
    outcome = await finish(GATEWAY, result, BASE, fields(), review=no_review)
    assert outcome.truthful and outcome.resume is not None
    assert "jane@example.com" not in (outcome.resume.summary or "")
    assert outcome.issues == []


async def test_a_missing_name_alone_does_not_start_pointless_rework() -> None:
    tailor = FakeTailor(resume(name=None))
    result = await go(tailor, FakeReviewer(ok()))
    assert result.rounds == 0
    outcome = await finish(GATEWAY, result, BASE, fields(), review=no_review)
    assert outcome.truthful and [i.code for i in outcome.issues] == ["quality: name"]


def _guard_failing() -> TailoredResume:
    """Fails R4 in every round (Rust is not required), so the reviewer never sees it."""
    return resume(
        skills=[SkillGroup(label="Tools", items=["Python", "Rust"])],
        added_skills=skill("Kubernetes", "Rust"),
    )


async def test_a_best_version_never_reviewed_gets_one_final_review_and_is_prepared() -> None:
    tailor, rounds_reviewer, final = (
        FakeTailor(_guard_failing()),
        FakeReviewer(ok()),
        FakeReviewer(ok()),
    )
    result = await go(tailor, rounds_reviewer)
    assert len(result.versions) == 3 and all(v.guard for v in result.versions)
    assert rounds_reviewer.calls == 0
    outcome = await finish(GATEWAY, result, BASE, fields(), review=final)
    assert final.calls == 1  # at most one extra review
    assert outcome.truthful and outcome.resume is not None
    assert [a.skill for a in outcome.resume.added_skills] == ["Kubernetes"]
    assert outcome.final_review == []


async def test_the_final_review_can_warn_without_blocking() -> None:
    note = ReviewVerdict(
        verdict=Verdict.OK, issues=[ReviewIssue(kind=IssueKind.QUALITY, note="Wordy.")]
    )
    result = await go(FakeTailor(_guard_failing()), FakeReviewer(ok()))
    outcome = await finish(GATEWAY, result, BASE, fields(), review=FakeReviewer(note))
    assert outcome.truthful and [i.note for i in outcome.issues] == ["Wordy."]
    assert outcome.final_review == ["quality"]


async def test_a_final_review_that_finds_invented_experience_is_not_truthful() -> None:
    result = await go(FakeTailor(_guard_failing()), FakeReviewer(ok()))
    final = FakeReviewer(rework(IssueKind.INVENTED_EXPERIENCE, where="summary"))
    outcome = await finish(GATEWAY, result, BASE, fields(), review=final)
    assert final.calls == 1
    assert not outcome.truthful and outcome.resume is None
    assert [i.code for i in outcome.issues] == ["invented_experience: summary"]
    assert all(i.note == "" for i in outcome.issues)  # codes only


async def test_a_reviewed_best_version_gets_no_final_review() -> None:
    final = FakeReviewer(ok())
    result = await go(FakeTailor(resume()), FakeReviewer(ok()))
    await finish(GATEWAY, result, BASE, fields(), review=final)
    assert final.calls == 0
