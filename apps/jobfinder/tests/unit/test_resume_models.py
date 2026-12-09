"""Resume models, contact removal and the code guards (spec #29: AC1-AC9, AC12, AC23, AC40-AC42,
AC46). Every text here is invented."""

from typing import Any

import pytest
from pydantic import ValidationError

from jobfinder.domain.resumes import (
    AddedSkill,
    ContactKind,
    EducationEntry,
    ExperienceEntry,
    IssueKind,
    ReviewIssue,
    ReviewVerdict,
    SkillGroup,
    TailoredResume,
    Verdict,
    Version,
    base_index,
    best_version,
    check_added_skills,
    check_contacts,
    check_experience,
    drop_failed_added_skills,
    normalize_text,
    redact_contacts,
    strip_contacts,
    verdict_issues,
)
from jobfinder.domain.vacancies import VacancyFields

BASE = """\
Jane Example
Senior Backend Engineer
Skills: Python, Django, PostgreSQL, Docker, Node.js, REST APIs
Experience
Acme Corp - Senior Engineer - 2019 - 2023
- Built a billing service that served 40% more traffic and led 3 engineers
Beta Ltd - Engineer - 2016 - 2019
- Wrote internal tools
Education
State University - BSc - 2012 - 2016
"""
INDEX = base_index(BASE)


def fields(*required: list[str], nice: list[list[str]] | None = None) -> VacancyFields:
    return VacancyFields(
        title="Backend Engineer",
        company="Zeta",
        stack_required=list(required) or [["Kubernetes"]],
        stack_nice=nice or [],
    )


def resume(**change: Any) -> TailoredResume:
    data: dict[str, Any] = {
        "name": "Jane Example",
        "summary": "Backend engineer with experience in billing services.",
        "skills": [SkillGroup(label="Tools", items=["Python", "Docker", "Node.js"])],
        "experience": [
            ExperienceEntry(
                employer="Acme Corp",
                role="Senior Engineer",
                period="2019 - 2023",
                bullets=["Built a billing service that served 40% more traffic"],
            ),
            ExperienceEntry(employer="Beta Ltd", role="Engineer", period="2016 - 2019"),
        ],
        "education": [EducationEntry(institution="State University")],
    }
    data.update(change)
    return TailoredResume(**data)


def codes(issues: list[ReviewIssue]) -> list[tuple[str, str | None, str]]:
    return [(i.kind.value, i.where, i.note) for i in issues]


# --- AC1, AC42: lenient parsing -----------------------------------------------------------------


def test_ac1_the_model_has_a_name_and_no_contact_fields() -> None:
    names = set(TailoredResume.model_fields)
    assert "name" in names
    assert not names & {"email", "phone", "links", "linkedin", "address", "contacts"}


def test_ac1_unknown_fields_are_ignored_and_never_stored() -> None:
    parsed = TailoredResume.model_validate(
        {"summary": "A summary.", "email": "jane@example.com", "phone": "+34 600 000 000"}
    )
    assert "email" not in parsed.model_dump()
    assert "jane@example.com" not in parsed.model_dump_json()


def test_ac1_a_response_with_no_usable_resume_is_rejected() -> None:
    with pytest.raises(ValidationError):
        TailoredResume.model_validate({})
    with pytest.raises(ValidationError):
        TailoredResume.model_validate({"added_skills": [{"skill": "Kubernetes"}]})


def test_ac42_overlong_text_and_lists_are_trimmed_not_rejected() -> None:
    parsed = TailoredResume.model_validate(
        {
            "summary": "x" * 5000,
            "experience": [{"employer": "A", "role": "B", "period": "C", "bullets": ["y" * 5000]}],
            "skills": [{"label": "L", "items": [f"s{n}" for n in range(200)]}],
            "added_skills": [{"skill": f"k{n}"} for n in range(30)],
        }
    )
    assert len(parsed.summary or "") == 1200
    assert len(parsed.experience[0].bullets[0]) == 500
    assert len(parsed.skills[0].items) == 40
    assert len(parsed.added_skills) == 10


def test_ac42_ac12_the_verdict_parses_leniently() -> None:
    verdict = ReviewVerdict.model_validate(
        {
            "verdict": "maybe",
            "issues": [{"kind": "strange", "where": "not a path!", "note": "n" * 900, "extra": 1}],
            "extra": True,
        }
    )
    assert verdict.verdict == Verdict.REWORK
    issue = verdict.issues[0]
    assert issue.kind == IssueKind.QUALITY
    assert issue.where is None
    assert len(issue.note) == 300
    ok = ReviewVerdict.model_validate({"verdict": "ok", "fit_gaps": ["g"] * 20})
    assert ok.verdict == Verdict.OK and len(ok.fit_gaps) == 10


def test_ac12_a_valid_where_path_is_kept_and_the_issue_has_a_code() -> None:
    issue = ReviewIssue.model_validate(
        {"kind": "invented_experience", "where": "experience[2].period", "note": "n"}
    )
    assert issue.where == "experience[2].period"
    assert issue.code == "invented_experience: experience[2].period"
    assert ReviewIssue(kind=IssueKind.QUALITY).code == "quality"


def test_a_rework_verdict_with_no_issue_is_one_quality_issue() -> None:
    issues = verdict_issues(ReviewVerdict(verdict=Verdict.REWORK))
    assert [i.kind for i in issues] == [IssueKind.QUALITY]
    assert verdict_issues(ReviewVerdict(verdict=Verdict.OK)) == []


# --- AC2-AC7: added skills ----------------------------------------------------------------------


def added(*names: str) -> list[AddedSkill]:
    return [AddedSkill(skill=n, why_needed="required", what_to_learn="basics") for n in names]


def test_ac2_a_required_skill_only_in_added_skills_passes() -> None:
    r = resume(added_skills=added("Kubernetes"))
    assert check_added_skills(r, INDEX, fields()) == []


def test_ac3_an_added_skill_named_in_the_text_is_reported() -> None:
    for place in (
        {"summary": "Backend engineer who also knows Kubernetes."},
        {"headline": "Engineer with Kubernetes"},
    ):
        r = resume(added_skills=added("Kubernetes"), **place)
        assert codes(check_added_skills(r, INDEX, fields())) == [
            ("added_skill_rule", "added_skills[0]", "outside_skills_section")
        ]
    bullet = ExperienceEntry(
        employer="Acme Corp",
        role="Senior Engineer",
        period="2019 - 2023",
        bullets=["Ran Kubernetes"],
    )
    r = resume(added_skills=added("Kubernetes"), experience=[bullet])
    assert [i.note for i in check_added_skills(r, INDEX, fields())] == ["outside_skills_section"]


def test_ac4_a_nice_to_have_or_unrelated_skill_is_reported() -> None:
    f = fields(["Kubernetes"], nice=[["Rust"]])
    for skill in ("Rust", "Haskell"):
        r = resume(added_skills=added(skill))
        assert [i.note for i in check_added_skills(r, INDEX, f)] == ["not_required"]


def test_ac5_one_alternative_of_a_group_only_and_none_if_the_base_has_one() -> None:
    f = fields(["AWS", "GCP"])
    base_with_gcp = base_index(BASE + "Used GCP for years\n")
    assert [
        i.note for i in check_added_skills(resume(added_skills=added("AWS")), base_with_gcp, f)
    ] == ["group_in_resume"]
    assert check_added_skills(resume(added_skills=added("AWS")), INDEX, f) == []
    both = check_added_skills(resume(added_skills=added("AWS", "GCP")), INDEX, f)
    assert [i.note for i in both] == ["two_from_group"]


def test_ac5_a_skill_already_in_the_base_resume_is_not_an_addition() -> None:
    f = fields(["Docker"])
    r = resume(added_skills=added("Docker"))
    assert [i.note for i in check_added_skills(r, INDEX, f)] == ["already_in_resume"]


def test_ac6_a_fourth_added_skill_is_reported() -> None:
    f = fields(["Kubernetes"], ["Terraform"], ["Kafka"], ["Redis"])
    r = resume(added_skills=added("Kubernetes", "Terraform", "Kafka", "Redis"))
    issues = check_added_skills(r, INDEX, f)
    assert codes(issues) == [("added_skill_rule", "added_skills[3]", "too_many")]


def test_ac7_a_skills_item_not_in_the_base_or_added_is_reported() -> None:
    r = resume(skills=[SkillGroup(label="Tools", items=["Python", "Terraform"])])
    assert codes(check_added_skills(r, INDEX, fields())) == [
        ("added_skill_rule", "skills[0].items[1]", "skill_not_in_resume")
    ]


def test_ac7_spelling_punctuation_and_case_do_not_matter() -> None:
    r = resume(skills=[SkillGroup(label="Tools", items=["NodeJS", "rest apis", "PYTHON"])])
    assert check_added_skills(r, INDEX, fields()) == []
    assert normalize_text("Node.js") == normalize_text("NodeJS")
    assert normalize_text("C++") != normalize_text("C")
    assert normalize_text("C#") != normalize_text("C++")


def test_an_added_skill_may_sit_in_the_skills_section_too() -> None:
    r = resume(
        skills=[SkillGroup(label="Tools", items=["Python", "Kubernetes"])],
        added_skills=added("Kubernetes"),
    )
    assert check_added_skills(r, INDEX, fields()) == []


def test_drop_failed_added_skills_removes_only_the_failed_ones_from_both_places() -> None:
    f = fields(["Kubernetes"])
    r = resume(
        skills=[SkillGroup(label="Tools", items=["Python", "Rust", "Kubernetes"])],
        added_skills=added("Kubernetes", "Rust"),  # Rust is not required: it fails
    )
    cleaned, removed = drop_failed_added_skills(r, INDEX, f)
    assert [a.skill for a in cleaned.added_skills] == ["Kubernetes"]
    assert cleaned.skills[0].items == ["Python", "Kubernetes"]
    assert removed == ["rust"]
    assert cleaned.model_dump(exclude={"added_skills", "skills"}) == r.model_dump(
        exclude={"added_skills", "skills"}
    )


def test_drop_failed_added_skills_keeps_a_resume_that_passes_unchanged() -> None:
    r = resume(added_skills=added("Kubernetes"))
    cleaned, removed = drop_failed_added_skills(r, INDEX, fields())
    assert cleaned == r and removed == []


# --- AC8, AC9, AC46: experience, numbers, name --------------------------------------------------


def test_ac8_an_invented_employer_role_period_or_institution_is_reported_without_the_value() -> (
    None
):
    r = resume(
        experience=[
            ExperienceEntry(employer="Secret Labs", role="Staff Wizard", period="2030 - 2031"),
            ExperienceEntry(employer="Beta Ltd", role="Engineer", period="2016 - 2019"),
        ],
        education=[EducationEntry(institution="Imaginary Institute")],
    )
    issues = check_experience(r, INDEX)
    assert codes(issues) == [
        ("invented_experience", "experience[0].employer", "employer_not_in_resume"),
        ("invented_experience", "experience[0].role", "role_not_in_resume"),
        ("invented_experience", "experience[0].period", "period_not_in_resume"),
        ("invented_experience", "education[0].institution", "institution_not_in_resume"),
    ]
    text = repr(issues)
    assert "Secret" not in text and "Wizard" not in text and "Imaginary" not in text


def test_ac8_an_experience_location_is_copied_as_written() -> None:
    base = base_index(BASE + "Acme Corp, Madrid, Spain\n")

    def entry(location: str | None) -> ExperienceEntry:
        return ExperienceEntry(
            employer="Acme Corp", role="Senior Engineer", period="2019 - 2023", location=location
        )

    for ok in ("Madrid, Spain", "madrid", None):
        assert check_experience(resume(experience=[entry(ok)]), base) == []
    issues = check_experience(resume(experience=[entry("Lisbon, Portugal")]), base)
    assert codes(issues) == [
        ("invented_experience", "experience[0].location", "location_not_in_resume")
    ]
    assert "Lisbon" not in repr(issues)


def test_ac8_a_faithful_resume_has_no_issue() -> None:
    assert check_experience(resume(), INDEX) == []


def test_ac9_a_number_the_base_does_not_contain_is_reported() -> None:
    for bullet in ("Cut costs by 90%", "Ran 8 years of platform work", "Managed 3 teams of 12"):
        entry = ExperienceEntry(
            employer="Acme Corp", role="Senior Engineer", period="2019 - 2023", bullets=[bullet]
        )
        issues = check_experience(resume(experience=[entry]), INDEX)
        assert codes(issues) == [
            ("invented_experience", "experience[0].bullets[0]", "number_not_in_resume")
        ]
    ok = ExperienceEntry(
        employer="Acme Corp",
        role="Senior Engineer",
        period="2019 - 2023",
        bullets=["Served 40% more traffic", "Led 3 engineers"],
    )
    assert check_experience(resume(experience=[ok]), INDEX) == []


def test_ac9_a_number_in_the_summary_or_headline_is_checked_too() -> None:
    issues = check_experience(resume(summary="15 years of experience"), INDEX)
    assert codes(issues) == [("invented_experience", "summary", "number_not_in_resume")]
    issues = check_experience(resume(headline="Engineer, 99 projects"), INDEX)
    assert [i.where for i in issues] == ["headline"]


def test_ac46_the_name_must_be_the_base_resumes_own() -> None:
    assert check_experience(resume(name="Jane Example"), INDEX) == []
    assert codes(check_experience(resume(name="John Other"), INDEX)) == [
        ("invented_experience", "name", "name_not_in_resume")
    ]
    assert codes(check_experience(resume(name=None), INDEX)) == [
        ("quality", "name", "name_missing")
    ]


# --- AC40, AC41: contacts -----------------------------------------------------------------------


def test_ac40_emails_urls_and_phones_in_several_formats_are_removed_verbatim() -> None:
    text = (
        "Jane Example\n"
        "jane.example+jobs@example.com | +34 600 000 000 | (555) 010-0100 | 555.010.0100\n"
        "https://www.linkedin.com/in/janeexample, www.example.org/jane, github.com/janeexample\n"
        "Tel: 600 000 000\n"
        "Senior engineer\n"
    )
    cleaned, items = strip_contacts(text)
    assert [(i.kind, i.text) for i in items] == [
        (ContactKind.EMAIL, "jane.example+jobs@example.com"),
        (ContactKind.PHONE, "+34 600 000 000"),
        (ContactKind.PHONE, "(555) 010-0100"),
        (ContactKind.PHONE, "555.010.0100"),
        (ContactKind.URL, "https://www.linkedin.com/in/janeexample"),
        (ContactKind.URL, "www.example.org/jane"),
        (ContactKind.URL, "github.com/janeexample"),
        (ContactKind.PHONE, "600 000 000"),
    ]
    for item in items:
        assert item.text not in cleaned
    assert "Jane Example" in cleaned and "Senior engineer" in cleaned


@pytest.mark.parametrize(
    "text",
    [
        "Served 1 200 000 users",
        "Saved EUR 2 500 000 a year and €2 500 000 more",
        "Revenue of € 2 500 000",
        "Handled 2,500,000 requests",
        "Uptime of 99.9% and 10 000 users",
        "Worked 2019-2021 and 2019 - 2021 and 2019\u20132021",
        "Joined on 2020-01-15 and left 15.01.2023",
        "Processed 1234567890 records",  # ten digits, no phone-like grouping
        "Grew from 5 000 000 to 12 000 000 customers",
        "Reached 3 500 000k",
        "Served 800 000 000 users",  # nine digits in groups, but followed by a word
    ],
)
def test_ac40_figures_dates_and_year_ranges_are_never_taken_for_phones(text: str) -> None:
    cleaned, items = strip_contacts(text)
    assert items == [] and cleaned == text


def test_ac40_a_plus_or_a_label_makes_any_digit_run_a_phone() -> None:
    _, items = strip_contacts("Call +1 2 500 000 now")
    assert [i.kind for i in items] == [ContactKind.PHONE]
    _, items = strip_contacts("Phone: 2500000")
    assert [i.kind for i in items] == [ContactKind.PHONE]


def test_ac40_redact_never_removes_figures_from_a_tailored_text() -> None:
    bullet = "Served 1 200 000 users, €2 500 000 in revenue, 2,500,000 requests, 99.9% uptime"
    entry = ExperienceEntry(
        employer="Acme Corp", role="Senior Engineer", period="2019 - 2023", bullets=[bullet]
    )
    r = resume(experience=[entry], summary="Reach me at jane@example.com or +34 600 000 000.")
    cleaned = redact_contacts(r)
    assert cleaned.experience[0].bullets == [bullet]
    assert "jane@example.com" not in (cleaned.summary or "")
    assert "600" not in (cleaned.summary or "")


def test_ac41_a_contact_in_the_tailored_text_is_a_guard_issue_naming_the_path() -> None:
    r = resume(
        summary="Write to jane@example.com",
        skills=[SkillGroup(label="Tools", items=["Python", "https://example.org/x"])],
    )
    issues = check_contacts(r)
    assert codes(issues) == [
        ("contact_data", "summary", "contact_in_text"),
        ("contact_data", "skills[0].items[1]", "contact_in_text"),
    ]
    assert "jane@example.com" not in repr(issues)
    assert check_contacts(resume()) == []


# --- AC23: the best version ---------------------------------------------------------------------


def version(*kinds: IssueKind, index: int = 0) -> Version:
    return Version(resume(), [ReviewIssue(kind=k) for k in kinds], index=index)


def test_ac23_the_best_version_has_the_fewest_serious_issues_whatever_the_order() -> None:
    quality = version(IssueKind.QUALITY, index=0)
    invented = version(IssueKind.INVENTED_EXPERIENCE, index=1)
    skill = version(IssueKind.ADDED_SKILL_RULE, index=2)
    assert best_version([quality, invented, skill]) is quality
    assert best_version([invented, skill, quality]) is quality
    assert best_version([invented, skill]) is skill
    contact = version(IssueKind.CONTACT_DATA, index=3)
    assert best_version([skill, contact]) is contact


def test_ac23_a_tie_goes_to_the_later_version() -> None:
    first, second = version(IssueKind.QUALITY, index=0), version(IssueKind.QUALITY, index=1)
    assert best_version([first, second]) is second
