"""The tailor-and-review loop for one vacancy (spec #29, R5-R8; UC-07 steps 6-7).

Plain code over two toolless model steps: tailor, run the code guards, and only if they pass ask the
reviewer; a guard violation or a rework starts another tailoring, at most `MAX_REWORKS` times. The
orchestrator counts the rounds, never the model (ADR-0004). No repository access here, so the local
resume eval runs the very same loop.

`LlmError` and `BudgetExceeded` from a step pass straight through: the caller tells a failed call
from the monthly cap.
"""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from jobfinder.domain.resumes import (
    BLOCKING,
    IssueKind,
    ReviewIssue,
    ReviewVerdict,
    TailoredResume,
    Verdict,
    Version,
    base_index,
    best_version,
    check_resume,
    drop_failed_added_skills,
    mentions_outside_skills,
    redact_contacts,
    verdict_issues,
)
from jobfinder.domain.vacancies import VacancyFields
from jobfinder.llm.gateway import LlmGateway
from jobfinder.llm.resume import review_resume, tailor_resume

TAILOR_LIMIT = 5  # NFR-C6
MAX_REWORKS = 2  # ADR-0004
MIN_RESUME_FAILURES_FOR_RUN_FAILED = 2  # R9
MAX_STORED_ISSUES = 10

Tailor = Callable[
    [LlmGateway, str, VacancyFields, str | None, list[ReviewIssue]], Awaitable[TailoredResume]
]
Review = Callable[[LlmGateway, str, TailoredResume, VacancyFields], Awaitable[ReviewVerdict]]


@dataclass
class LoopResult:
    versions: list[Version]
    best: Version

    @property
    def rounds(self) -> int:
        """Rework rounds used: 0 when the first version was accepted."""
        return len(self.versions) - 1

    def trace(self) -> list[list[str]]:
        """Per round, why it needed a rework: issue codes only, never a value (AC43)."""
        trace: list[list[str]] = []
        for version in self.versions:
            if version.accepted:
                trace.append([])
            elif version.guard:
                trace.append([f"{i.code} ({i.note})" for i in version.issues])
            else:
                trace.append([i.code for i in version.issues])
        return trace


@dataclass
class ResumeOutcome:
    """What the loop ends in. `resume` is `None` when it could not be made truthful (R8)."""

    truthful: bool
    resume: TailoredResume | None
    issues: list[ReviewIssue]  # remaining issues; for an untruthful outcome, codes only
    rounds: int
    final_review: list[str] | None = None  # issue codes of the extra review, if one ran


def _needs_rework(issues: list[ReviewIssue], verdict: ReviewVerdict | None) -> bool:
    if verdict is not None and verdict.verdict == Verdict.REWORK:
        return True
    return any(i.kind in BLOCKING for i in issues)


async def run_loop(
    gateway: LlmGateway,
    base_text: str,
    fields: VacancyFields,
    notes: str | None,
    *,
    tailor: Tailor = tailor_resume,
    review: Review = review_resume,
) -> LoopResult:
    """R7. `base_text` is the cleaned base resume (contacts already removed)."""
    base = base_index(base_text)
    versions: list[Version] = []
    feedback: list[ReviewIssue] = []
    for index in range(MAX_REWORKS + 1):
        resume = await tailor(gateway, base_text, fields, notes, feedback)
        guard_issues = check_resume(resume, base, fields)
        if any(i.kind != IssueKind.QUALITY for i in guard_issues):
            # A broken rule is not sent to the reviewer; a missing name alone is a quality note.
            version = Version(resume, guard_issues, guard=True, index=index)
        else:
            verdict = await review(gateway, base_text, resume, fields)
            issues = [*guard_issues, *verdict_issues(verdict)]
            version = Version(resume, issues, index=index)
            version.accepted = not _needs_rework(issues, verdict)
        versions.append(version)
        if version.accepted:
            return LoopResult(versions, version)
        feedback = version.issues
    return LoopResult(versions, best_version(versions))


async def finish(
    gateway: LlmGateway,
    result: LoopResult,
    base_text: str,
    fields: VacancyFields,
    *,
    review: Review = review_resume,
) -> ResumeOutcome:
    """R8, after the loop: an `invented_experience` issue left means not truthful; otherwise the
    added skills that still fail R4 are removed, whatever the model wrote that looks like a contact
    is removed, and the remaining issues are the warning (the header contacts are added by the
    caller, who holds them).

    A best version the reviewer never saw (every round failed the guards) is not stored on the
    guards' word: after the cleaning it gets one final review, the only extra call per vacancy.
    `base_text` is the cleaned base resume."""
    base = base_index(base_text)
    best = result.best
    invented = [i for i in best.issues if i.kind == IssueKind.INVENTED_EXPERIENCE]
    resume, removed = drop_failed_added_skills(best.resume, base, fields)
    for key in removed:
        if mentions_outside_skills(resume, key):
            # A skill named in a role the base resume does not show: not fixable by deleting list
            # entries, and an attribution to experience that is not there.
            invented.append(
                ReviewIssue(kind=IssueKind.INVENTED_EXPERIENCE, where="added_skills", note="")
            )
            break
    resume = redact_contacts(resume)
    remaining = [
        i
        for i in best.issues
        if i.kind == IssueKind.QUALITY or (i.kind == IssueKind.ADDED_SKILL_RULE and not best.guard)
    ]
    final: list[str] | None = None
    if not invented and best.guard:
        # The cleaned resume must now pass the guards, then the reviewer.
        left = [i for i in check_resume(resume, base, fields) if i.kind in BLOCKING]
        if left:
            invented = left
        else:
            verdict = await review(gateway, base_text, resume, fields)
            reviewed = verdict_issues(verdict)
            final = [i.code for i in reviewed]
            invented = [i for i in reviewed if i.kind == IssueKind.INVENTED_EXPERIENCE]
            remaining = [
                i for i in reviewed if i.kind in (IssueKind.QUALITY, IssueKind.ADDED_SKILL_RULE)
            ]
    if invented:
        stored = [ReviewIssue(kind=i.kind, where=i.where) for i in invented[:MAX_STORED_ISSUES]]
        return ResumeOutcome(False, None, stored, result.rounds, final)
    return ResumeOutcome(True, resume, remaining[:MAX_STORED_ISSUES], result.rounds, final)
