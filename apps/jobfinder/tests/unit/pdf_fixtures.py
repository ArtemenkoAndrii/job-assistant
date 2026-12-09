"""Synthetic resumes and PDF readers for the #30 tests. No real person's data (NFR-P7)."""

import io
import re
from datetime import UTC, datetime, timedelta

import pypdf

from jobfinder.domain.resumes import (
    AddedSkill,
    ContactItem,
    ContactKind,
    EducationEntry,
    ExperienceEntry,
    IssueKind,
    OtherSection,
    ReviewIssue,
    SkillGroup,
    StoredResume,
    TailoredResume,
)

CREATED = datetime(2026, 12, 9, 12, 0, tzinfo=UTC)
HEADINGS = ["SUMMARY", "SKILLS", "EXPERIENCE", "EDUCATION"]
BULLET_WITH_ADDED = "Added integration tests to the booking flow"
WHY = "REQUIRED BY VACANCY ZZZ"
LEARN = "STUDY PODS QQQ"
NOTE = "REVIEWER REMARK WWW"

CONTACTS = [
    ContactItem(ContactKind.EMAIL, "alex.sample@example.com"),
    ContactItem(ContactKind.PHONE, "+34 600 000 000"),
    ContactItem(ContactKind.URL, "https://www.linkedin.com/in/alex-sample-example"),
    ContactItem(ContactKind.URL, "github.com/alex-sample"),
]


def full_resume() -> TailoredResume:
    return TailoredResume(
        name="Alex Sample",
        headline="Backend engineer",
        summary="Builds reliable services for booking platforms.",
        skills=[
            SkillGroup(label="Languages", items=["Python", "Go"]),
            SkillGroup(label="Platform", items=["Docker", "Kubernetes"]),
        ],
        experience=[
            ExperienceEntry(
                employer="Acme Travel",
                role="Senior Developer",
                period="2020 - 2024",
                location="Lakeside",
                bullets=[
                    BULLET_WITH_ADDED,
                    "Cut the nightly run from three hours to forty minutes",
                ],
            ),
            ExperienceEntry(
                employer="Beta Systems",
                role="Developer",
                period="2016 - 2020",
                bullets=["Maintained the invoicing service"],
            ),
        ],
        education=[
            EducationEntry(
                institution="State University", qualification="BSc", period="2012 - 2016"
            )
        ],
        other_sections=[OtherSection(title="Languages spoken", items=["English", "Spanish"])],
        added_skills=[
            AddedSkill(skill="Kubernetes", why_needed=WHY, what_to_learn=LEARN),
            AddedSkill(skill="Terraform", why_needed=WHY, what_to_learn=LEARN),
        ],
    )


def stored(
    resume: TailoredResume | None = None,
    contacts: list[ContactItem] | None = None,
    *,
    created_at: datetime = CREATED,
    expire_at: datetime | None = None,
    truthful: bool = True,
) -> StoredResume:
    return StoredResume(
        id="s1",
        run_id="r1",
        profile_id="id0",
        vacancy_id="v1",
        truthful=truthful,
        resume=(resume or full_resume()) if truthful else None,
        contacts=CONTACTS if contacts is None else contacts,
        issues=[ReviewIssue(kind=IssueKind.QUALITY, note=NOTE)],
        rounds=1,
        created_at=created_at,
        expire_at=expire_at or datetime.now(UTC) + timedelta(days=30),
    )


def reader(data: bytes) -> pypdf.PdfReader:
    return pypdf.PdfReader(io.BytesIO(data))


def text_of(data: bytes) -> str:
    return " ".join(page.extract_text() for page in reader(data).pages)


def flat(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()
