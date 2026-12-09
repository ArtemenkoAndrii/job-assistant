"""Tailored resume models, contact removal and the code guards (spec #29, R2-R7; NFR-Q1, NFR-Q2).

`tailor-resume` and `review-resume` are the only steps that produce the model types here
(`llm/resume.py`); everything else is plain data and pure functions, tested without a model call.

The models parse **leniently** (the lesson of #111): unknown fields are ignored, over-long text is
trimmed and over-long lists are cut, so a strict schema never turns into a run failure. Only a
response with no usable resume at all is rejected.

The guards report a code and a field path, never a value, so their messages are safe to log and to
pass back to the tailor as rework input (NFR-P6).
"""

import re
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Annotated, Any

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, model_validator

from jobfinder.domain.keys import fold
from jobfinder.domain.vacancies import VacancyFields

MAX_ADDED_SKILLS = 3  # R4c
_PATH = re.compile(r"^[a-z_]+(\[\d+\])?(\.[a-z_]+(\[\d+\])?)*$")
_PATH_CAP = 80


def _trim(cap: int) -> Callable[[Any], Any]:
    def trim(value: Any) -> Any:
        return value.strip()[:cap].strip() if isinstance(value, str) else value

    return trim


def _cut(limit: int) -> Callable[[Any], Any]:
    def cut(value: Any) -> Any:
        return value[:limit] if isinstance(value, list) else value

    return cut


Text80 = Annotated[str, BeforeValidator(_trim(80))]
Text100 = Annotated[str, BeforeValidator(_trim(100))]
Text200 = Annotated[str, BeforeValidator(_trim(200))]
Text300 = Annotated[str, BeforeValidator(_trim(300))]
Text500 = Annotated[str, BeforeValidator(_trim(500))]
Text1200 = Annotated[str, BeforeValidator(_trim(1200))]


class _Lenient(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)


class SkillGroup(_Lenient):
    label: Text80 = ""
    items: Annotated[list[Text80], BeforeValidator(_cut(40))] = Field(default_factory=list)


class ExperienceEntry(_Lenient):
    employer: Text200 = ""
    role: Text200 = ""
    period: Text100 = ""
    location: Text200 | None = None
    bullets: Annotated[list[Text500], BeforeValidator(_cut(12))] = Field(default_factory=list)


class EducationEntry(_Lenient):
    institution: Text200 = ""
    qualification: Text200 | None = None
    period: Text100 | None = None


class OtherSection(_Lenient):
    title: Text100 = ""
    items: Annotated[list[Text300], BeforeValidator(_cut(20))] = Field(default_factory=list)


class AddedSkill(_Lenient):
    """A skill missing from the base resume, added under vision §9 (R4)."""

    skill: Text80 = ""
    why_needed: Text300 = ""
    what_to_learn: Text300 = ""


class TailoredResume(_Lenient):
    """What `tailor-resume` returns. No contact fields: code adds the header (R3, R8)."""

    name: Text200 | None = None
    headline: Text200 | None = None
    summary: Text1200 | None = None
    skills: Annotated[list[SkillGroup], BeforeValidator(_cut(12))] = Field(default_factory=list)
    experience: Annotated[list[ExperienceEntry], BeforeValidator(_cut(15))] = Field(
        default_factory=list
    )
    education: Annotated[list[EducationEntry], BeforeValidator(_cut(8))] = Field(
        default_factory=list
    )
    other_sections: Annotated[list[OtherSection], BeforeValidator(_cut(8))] = Field(
        default_factory=list
    )
    added_skills: Annotated[list[AddedSkill], BeforeValidator(_cut(10))] = Field(
        default_factory=list
    )

    @model_validator(mode="after")
    def _usable(self) -> TailoredResume:
        if not (self.summary or self.skills or self.experience or self.education):
            raise ValueError("no usable resume")
        return self


class IssueKind(StrEnum):
    INVENTED_EXPERIENCE = "invented_experience"
    ADDED_SKILL_RULE = "added_skill_rule"
    CONTACT_DATA = "contact_data"
    QUALITY = "quality"


# Issues that always start a rework, whatever the verdict says (owner's plan review).
BLOCKING = frozenset({IssueKind.INVENTED_EXPERIENCE, IssueKind.ADDED_SKILL_RULE})


def _kind(value: Any) -> Any:
    return value if value in {k.value for k in IssueKind} else IssueKind.QUALITY.value


def _where(value: Any) -> Any:
    if isinstance(value, str) and len(value) <= _PATH_CAP and _PATH.match(value.strip()):
        return value.strip()
    return None


class ReviewIssue(_Lenient):
    kind: Annotated[IssueKind, BeforeValidator(_kind)] = IssueKind.QUALITY
    where: Annotated[str | None, BeforeValidator(_where)] = None
    note: Text300 = ""

    @property
    def code(self) -> str:
        """`kind: where`, or just `kind`: no content, safe to store and show (R8)."""
        return f"{self.kind.value}: {self.where}" if self.where else self.kind.value


class Verdict(StrEnum):
    OK = "ok"
    REWORK = "rework"


def _verdict(value: Any) -> Any:
    return Verdict.OK.value if value == Verdict.OK.value else Verdict.REWORK.value


class ReviewVerdict(_Lenient):
    """What `review-resume` returns (R6). `fit_gaps` are never stored or shown."""

    verdict: Annotated[Verdict, BeforeValidator(_verdict)] = Verdict.REWORK
    issues: Annotated[list[ReviewIssue], BeforeValidator(_cut(10))] = Field(default_factory=list)
    fit_gaps: Annotated[list[Text300], BeforeValidator(_cut(10))] = Field(default_factory=list)


_NO_ISSUE_NOTE = "The reviewer asked for rework without naming an issue."


def verdict_issues(verdict: ReviewVerdict) -> list[ReviewIssue]:
    """The issues a verdict stands for: `rework` with none listed is one `quality` issue."""
    if verdict.issues:
        return list(verdict.issues)
    if verdict.verdict == Verdict.REWORK:
        return [ReviewIssue(kind=IssueKind.QUALITY, note=_NO_ISSUE_NOTE)]
    return []


# --- text normalisation -------------------------------------------------------------------------

_SPECIAL = (
    (re.compile(r"c\+\+", re.IGNORECASE), "cplusplus"),
    (re.compile(r"c#", re.IGNORECASE), "csharp"),
    (re.compile(r"f#", re.IGNORECASE), "fsharp"),
    (re.compile(r"(?<!\w)\.net\b", re.IGNORECASE), "dotnet"),
)


def normalize_text(text: str) -> str:
    """Case, accents and punctuation ignored, so `Node.js` equals `NodeJS`; `C++` is not `C`."""
    for pattern, replacement in _SPECIAL:
        text = pattern.sub(replacement, text)
    return fold(text)


def _contains(haystack: str, needle: str) -> bool:
    """Whole-word containment of one normalised text in another."""
    return bool(needle) and f" {needle} " in f" {haystack} "


@dataclass(frozen=True)
class BaseIndex:
    """The cleaned base resume text, indexed once for the guards (R5)."""

    norm: str
    tokens: frozenset[str]
    numbers: frozenset[str]


def base_index(cleaned_text: str) -> BaseIndex:
    norm = normalize_text(cleaned_text)
    return BaseIndex(norm, frozenset(norm.split()), frozenset(re.findall(r"\d+", cleaned_text)))


# --- contact removal (R2) -----------------------------------------------------------------------


class ContactKind(StrEnum):
    EMAIL = "email"
    PHONE = "phone"
    URL = "url"


@dataclass(frozen=True)
class ContactItem:
    kind: ContactKind
    text: str  # exactly as the base resume wrote it


_EMAIL = re.compile(r"[\w.+\-]+@[\w\-]+(?:\.[\w\-]+)+")
_URL = re.compile(
    r"(?:https?://|www\.)[^\s<>\"'()\[\]]+|"
    r"\b(?:linkedin\.com|github\.com|gitlab\.com|bitbucket\.org|x\.com|twitter\.com)/"
    r"[^\s<>\"'()\[\]]*",
    re.IGNORECASE,
)
_PHONE = re.compile(r"(?<![\w.,€$£])\+?[ ]?\(?\d[\d ().\-\u00a0]{4,}\d(?!\w)")
_LABEL = re.compile(r"(?:tel|phone|mobile|m[oó]vil|cell|tfno)\b\.?:?[ \t]*$", re.IGNORECASE)
_UNIT_AFTER = re.compile(r"[ \t]*(?:%|[kKmM]\b|[^\W\d_]{2,})")
_YEAR_RANGE = re.compile(r"(?:19|20)\d{2}\s*[-\u2013\u2014]\s*(?:19|20)\d{2}")
_DATE = re.compile(r"\d{1,4}[-./]\d{1,2}[-./]\d{2,4}")
_DECIMAL = re.compile(r"\d+\.\d+")
_SPACED_GROUPS = re.compile(r"\d{1,4}(?: \d{2,4}){2,}")
_TRAILING = ".,;:!?"


def _is_phone(text: str, start: int, end: int) -> bool:
    """Strict, so that a figure is never taken for a phone number (owner's plan review)."""
    candidate = text[start:end].strip()
    digits = sum(ch.isdigit() for ch in candidate)
    if not 7 <= digits <= 15:
        return False
    before = text[:start]
    if candidate.startswith("+") or _LABEL.search(before[-20:]):
        return True
    if before.rstrip()[-1:] in ("€", "$", "£"):
        return False
    if _UNIT_AFTER.match(text, end):
        return False
    if _YEAR_RANGE.fullmatch(candidate) or _DATE.fullmatch(candidate):
        return False
    if _DECIMAL.fullmatch(candidate):
        return False
    return bool(
        re.search(r"\(\d{1,4}\)", candidate)
        or re.search(r"\d[-.]\d", candidate)
        or (digits >= 9 and _SPACED_GROUPS.fullmatch(candidate))
    )


def _matches(text: str) -> list[tuple[int, int, ContactKind]]:
    found: list[tuple[int, int, ContactKind]] = []
    for pattern, kind in ((_EMAIL, ContactKind.EMAIL), (_URL, ContactKind.URL)):
        for m in pattern.finditer(text):
            end = m.end()
            while end > m.start() and text[end - 1] in _TRAILING:
                end -= 1
            found.append((m.start(), end, kind))
    for m in _PHONE.finditer(text):
        if _is_phone(text, m.start(), m.end()):
            found.append((m.start(), m.end(), ContactKind.PHONE))
    found.sort(key=lambda t: (t[0], -(t[1] - t[0])))
    kept: list[tuple[int, int, ContactKind]] = []
    for start, end, kind in found:
        if kept and start < kept[-1][1]:
            continue  # inside an earlier match (a number inside a URL or an email)
        kept.append((start, end, kind))
    return kept


def strip_contacts(text: str) -> tuple[str, list[ContactItem]]:
    """The text without email addresses, phone numbers and URLs, and what was removed, verbatim and
    in order of appearance (R2). Names and postal addresses stay: they cannot be removed reliably.
    """
    items: list[ContactItem] = []
    parts: list[str] = []
    cursor = 0
    for start, end, kind in _matches(text):
        parts.append(text[cursor:start])
        items.append(ContactItem(kind, text[start:end].strip()))
        cursor = end
    parts.append(text[cursor:])
    cleaned = "".join(parts)
    cleaned = "\n".join(re.sub(r"[ \t]{2,}", " ", line).rstrip() for line in cleaned.split("\n"))
    return cleaned, items


# --- walking a resume ---------------------------------------------------------------------------


def iter_texts(resume: TailoredResume) -> Iterator[tuple[str, str]]:
    """Every text of the resume with its field path (`experience[2].period`)."""
    if resume.name:
        yield "name", resume.name
    if resume.headline:
        yield "headline", resume.headline
    if resume.summary:
        yield "summary", resume.summary
    for g, group in enumerate(resume.skills):
        yield f"skills[{g}].label", group.label
        for j, item in enumerate(group.items):
            yield f"skills[{g}].items[{j}]", item
    for e, entry in enumerate(resume.experience):
        yield f"experience[{e}].employer", entry.employer
        yield f"experience[{e}].role", entry.role
        yield f"experience[{e}].period", entry.period
        if entry.location:
            yield f"experience[{e}].location", entry.location
        for b, bullet in enumerate(entry.bullets):
            yield f"experience[{e}].bullets[{b}]", bullet
    for d, edu in enumerate(resume.education):
        yield f"education[{d}].institution", edu.institution
        if edu.qualification:
            yield f"education[{d}].qualification", edu.qualification
        if edu.period:
            yield f"education[{d}].period", edu.period
    for o, section in enumerate(resume.other_sections):
        yield f"other_sections[{o}].title", section.title
        for j, item in enumerate(section.items):
            yield f"other_sections[{o}].items[{j}]", item
    for a, skill in enumerate(resume.added_skills):
        yield f"added_skills[{a}].skill", skill.skill
        yield f"added_skills[{a}].why_needed", skill.why_needed
        yield f"added_skills[{a}].what_to_learn", skill.what_to_learn


def _map_strings(value: Any, fn: Callable[[str], str]) -> Any:
    if isinstance(value, str):
        return fn(value)
    if isinstance(value, list):
        return [_map_strings(v, fn) for v in value]  # pyright: ignore[reportUnknownVariableType]
    if isinstance(value, dict):
        return {k: _map_strings(v, fn) for k, v in value.items()}  # pyright: ignore
    return value


def redact_contacts(resume: TailoredResume) -> TailoredResume:
    """What the model wrote that looks like a contact is removed; nothing else changes (R8)."""
    data = _map_strings(resume.model_dump(), lambda text: strip_contacts(text)[0].strip())
    return TailoredResume.model_validate(data)


# --- the guards (R4, R5) ------------------------------------------------------------------------


def _issue(kind: IssueKind, where: str, code: str) -> ReviewIssue:
    return ReviewIssue(kind=kind, where=where, note=code)


def _required_groups(fields: VacancyFields) -> list[list[str]]:
    return [[normalize_text(alt) for alt in group] for group in fields.stack_required]


def _outside_skills(resume: TailoredResume, key: str) -> bool:
    """The skill is named in a place the rules forbid: not the skills section (R4d)."""
    for path, text in iter_texts(resume):
        if path.startswith(("skills[", "added_skills[", "name")):
            continue
        if _contains(normalize_text(text), key):
            return True
    return False


def added_skill_problems(
    resume: TailoredResume, base: BaseIndex, fields: VacancyFields
) -> dict[int, str]:
    """Index of each added skill that breaks R4 (a-d), with the first code that applies."""
    groups = _required_groups(fields)
    problems: dict[int, str] = {}
    valid = 0
    used: set[int] = set()
    for i, added in enumerate(resume.added_skills):
        key = normalize_text(added.skill)
        code: str | None = None
        group = next((n for n, alts in enumerate(groups) if key and key in alts), None)
        if not key:
            code = "empty_skill"
        elif group is None:
            code = "not_required"
        elif _contains(base.norm, key):
            code = "already_in_resume"
        elif any(_contains(base.norm, alt) for alt in groups[group]):
            code = "group_in_resume"
        elif group in used:
            code = "two_from_group"
        elif valid >= MAX_ADDED_SKILLS:
            code = "too_many"
        elif _outside_skills(resume, key):
            code = "outside_skills_section"
        if code:
            problems[i] = code
        else:
            valid += 1
            if group is not None:
                used.add(group)
    return problems


def _item_in_resume(item: str, base: BaseIndex, added_keys: set[str]) -> bool:
    key = normalize_text(item)
    if not key or key in added_keys or _contains(base.norm, key):
        return True
    return all(token in base.tokens for token in key.split())  # a rephrased item (R4e)


def check_added_skills(
    resume: TailoredResume, base: BaseIndex, fields: VacancyFields
) -> list[ReviewIssue]:
    """R4: every added skill within the rules; every skills-section item from the base resume."""
    issues = [
        _issue(IssueKind.ADDED_SKILL_RULE, f"added_skills[{i}]", code)
        for i, code in added_skill_problems(resume, base, fields).items()
    ]
    added_keys = {normalize_text(a.skill) for a in resume.added_skills}
    for g, group in enumerate(resume.skills):
        for j, item in enumerate(group.items):
            if not _item_in_resume(item, base, added_keys):
                issues.append(
                    _issue(
                        IssueKind.ADDED_SKILL_RULE, f"skills[{g}].items[{j}]", "skill_not_in_resume"
                    )
                )
    return issues


def check_experience(resume: TailoredResume, base: BaseIndex) -> list[ReviewIssue]:
    """R5 (a), (b), (d): employers, roles, periods, locations, institutions, numbers, the name."""
    issues: list[ReviewIssue] = []

    def missing(text: str) -> bool:
        key = normalize_text(text)
        return bool(key) and not _contains(base.norm, key)

    if not resume.name:
        issues.append(_issue(IssueKind.QUALITY, "name", "name_missing"))
    elif missing(resume.name):
        issues.append(_issue(IssueKind.INVENTED_EXPERIENCE, "name", "name_not_in_resume"))
    for e, entry in enumerate(resume.experience):
        for part in ("employer", "role", "period", "location"):
            if missing(getattr(entry, part) or ""):
                issues.append(
                    _issue(
                        IssueKind.INVENTED_EXPERIENCE,
                        f"experience[{e}].{part}",
                        f"{part}_not_in_resume",
                    )
                )
    for d, edu in enumerate(resume.education):
        if missing(edu.institution):
            issues.append(
                _issue(
                    IssueKind.INVENTED_EXPERIENCE,
                    f"education[{d}].institution",
                    "institution_not_in_resume",
                )
            )
    for path, text in iter_texts(resume):
        counted = path in ("headline", "summary") or ".bullets[" in path
        if counted and any(n not in base.numbers for n in re.findall(r"\d+", text)):
            issues.append(_issue(IssueKind.INVENTED_EXPERIENCE, path, "number_not_in_resume"))
    return issues


def check_contacts(resume: TailoredResume) -> list[ReviewIssue]:
    """R5 (c): an email address, phone number or URL anywhere in the tailored text."""
    return [
        _issue(IssueKind.CONTACT_DATA, path, "contact_in_text")
        for path, text in iter_texts(resume)
        if strip_contacts(text)[1]
    ]


def check_resume(
    resume: TailoredResume, base: BaseIndex, fields: VacancyFields
) -> list[ReviewIssue]:
    return [
        *check_experience(resume, base),
        *check_added_skills(resume, base, fields),
        *check_contacts(resume),
    ]


def drop_failed_added_skills(
    resume: TailoredResume, base: BaseIndex, fields: VacancyFields
) -> tuple[TailoredResume, list[str]]:
    """Remove each added skill that fails R4 from `added_skills` and from the skills section, and
    change nothing else (NFR-Q2). A skills-section item that is neither in the base resume nor in
    the kept added skills goes too (an addition in disguise, R4e).

    Also returns the normalised keys of the removed skills that the base resume does not have: if
    one is still named in the text, deleting list entries cannot fix it (the caller decides)."""
    problems = added_skill_problems(resume, base, fields)
    keep = [a for i, a in enumerate(resume.added_skills) if i not in problems]
    kept_keys = {normalize_text(a.skill) for a in keep}
    removed = {
        key
        for i, a in enumerate(resume.added_skills)
        if i in problems and (key := normalize_text(a.skill)) and not _contains(base.norm, key)
    }
    groups: list[SkillGroup] = []
    for group in resume.skills:
        items: list[str] = []
        for item in group.items:
            if _item_in_resume(item, base, kept_keys):
                items.append(item)
            else:
                removed.add(normalize_text(item))
        if items:
            groups.append(SkillGroup(label=group.label, items=items))
    return resume.model_copy(update={"added_skills": keep, "skills": groups}), sorted(removed)


def mentions_outside_skills(resume: TailoredResume, key: str) -> bool:
    """A removed skill still named in the summary, headline, a bullet or another section."""
    return _outside_skills(resume, key)


# --- the best version (R7) ----------------------------------------------------------------------


@dataclass
class Version:
    resume: TailoredResume
    issues: list[ReviewIssue]
    guard: bool = False  # the issues come from the code guards: the reviewer never saw it
    accepted: bool = False  # nothing left that asks for a rework
    index: int = field(default=0)


def _score(version: Version) -> tuple[int, int, int, int]:
    count = {kind: 0 for kind in IssueKind}
    for issue in version.issues:
        count[issue.kind] += 1
    return (
        count[IssueKind.INVENTED_EXPERIENCE],
        count[IssueKind.ADDED_SKILL_RULE],
        count[IssueKind.CONTACT_DATA],
        count[IssueKind.QUALITY],
    )


def best_version(versions: list[Version]) -> Version:
    """Fewest invented-experience issues, then added-skill, contact, other; a tie goes to the
    later version (R7)."""
    best = versions[0]
    for version in versions[1:]:
        if _score(version) <= _score(best):
            best = version
    return best


RESUME_RETENTION = timedelta(days=90)  # NFR-P3; independent of the run's 12 months (R11)


@dataclass
class StoredResume:
    """One stored resume outcome per vacancy (R10, R11). A `prepared` one holds the resume, its
    issues with their notes and the header contacts; a `not_truthful` one holds issue codes and
    paths only (`resume` is `None`, every issue has an empty note). No base-resume text."""

    id: str
    run_id: str
    profile_id: str
    vacancy_id: str
    truthful: bool
    resume: TailoredResume | None
    contacts: list[ContactItem]
    issues: list[ReviewIssue]
    rounds: int
    created_at: datetime
    expire_at: datetime
