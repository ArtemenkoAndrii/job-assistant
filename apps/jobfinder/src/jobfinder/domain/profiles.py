"""Data extracted from a profile's two files (spec #26, "Requirements fields").

The value sets are those of `evals/labeling-rules.md` (v3): the same words for work mode and
seniority, `null` for «not stated». A value outside a set fails validation, so a model cannot
invent a new category. These models are also the output type the extraction agents are given.
"""

from datetime import datetime
from enum import StrEnum
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StringConstraints

Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
Notes = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]
MAX_ITEMS = 50


class WorkMode(StrEnum):
    REMOTE = "remote"
    HYBRID = "hybrid"
    ON_SITE = "on_site"


class Seniority(StrEnum):
    JUNIOR = "junior"
    MID = "mid"
    SENIOR = "senior"
    LEAD = "lead"
    STAFF = "staff"
    PRINCIPAL = "principal"
    MANAGER = "manager"


class YesNo(StrEnum):
    YES = "yes"
    NO = "no"


class Period(StrEnum):
    YEAR = "year"
    MONTH = "month"


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class ResumeFields(_Model):
    """Contact data of the resume. Nothing else is extracted from it."""

    name: Text | None = None
    email: Text | None = None
    phone: Text | None = None
    linkedin: Text | None = None
    location: Text | None = None
    # language -> level as written, None when no level is stated (as `required_languages` in #24)
    languages: dict[Text, Text | None] = Field(default_factory=dict, max_length=MAX_ITEMS)


class Salary(_Model):
    min: Annotated[int, Field(ge=0)] | None = None
    max: Annotated[int, Field(ge=0)] | None = None
    currency: Annotated[str, StringConstraints(pattern=r"^[A-Z]{3}$")] | None = None
    period: Period | None = None
    gross: StrictBool | None = None


class RequirementsFields(_Model):
    """What the user is looking for. A value the file does not state stays empty."""

    positions: list[Text] = Field(default_factory=list, max_length=MAX_ITEMS)
    # OR-groups, all of which must hold: [["Python"], ["AWS", "GCP"]] (as `stack_required`)
    stack: list[Annotated[list[Text], Field(max_length=MAX_ITEMS)]] = Field(
        default_factory=list, max_length=MAX_ITEMS
    )
    seniority: list[Seniority] = Field(default_factory=list, max_length=len(Seniority))
    work_mode: list[WorkMode] = Field(default_factory=list, max_length=len(WorkMode))
    salary: Salary = Field(default_factory=Salary)
    locations: list[Text] = Field(default_factory=list, max_length=MAX_ITEMS)
    excluded_companies: list[Text] = Field(default_factory=list, max_length=MAX_ITEMS)
    # The user needs sponsorship. On a vacancy `visa_sponsorship` means the employer offers it.
    needs_visa_sponsorship: YesNo | None = None
    notice_period: Text | None = None
    relocation: YesNo | None = None
    tailoring_notes: Notes | None = None


MAX_PROFILES = 3
MAX_NAME_LENGTH = 60


def validate_name(value: str) -> str:
    """The profile name, trimmed; `ValueError("empty" | "too_long")` otherwise (spec AC39)."""
    name = value.strip()
    if not name:
        raise ValueError("empty")
    if len(name) > MAX_NAME_LENGTH:
        raise ValueError("too_long")
    return name


class Profile(BaseModel):
    """A saved search profile (ADR-0007: `profiles/{id}`). The extracted text is not kept."""

    model_config = ConfigDict(extra="forbid")

    id: str
    name: str
    active: bool = False
    remember_seen: bool = True  # #114: off = runs open already-decided vacancies again
    created_at: datetime
    resume_path: str
    requirements_path: str
    resume: ResumeFields
    requirements: RequirementsFields
