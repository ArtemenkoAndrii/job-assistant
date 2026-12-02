"""Typed extraction output (spec #26, AC6-AC8)."""

import pytest
from pydantic import ValidationError

from jobfinder.domain.profiles import RequirementsFields, ResumeFields

RESUME_FIELDS = {"name", "email", "phone", "linkedin", "location", "languages"}
REQUIREMENT_FIELDS = {
    "positions",
    "stack",
    "seniority",
    "work_mode",
    "salary",
    "locations",
    "excluded_companies",
    "needs_visa_sponsorship",
    "notice_period",
    "relocation",
    "tailoring_notes",
}


def test_resume_has_exactly_the_six_contact_fields() -> None:
    assert set(ResumeFields.model_fields) == RESUME_FIELDS


def test_languages_map_to_a_level_or_none() -> None:
    resume = ResumeFields.model_validate({"languages": {"Polish": "native", "German": None}})
    assert resume.languages == {"Polish": "native", "German": None}


def test_requirements_have_exactly_the_eleven_fields() -> None:
    assert set(RequirementsFields.model_fields) == REQUIREMENT_FIELDS


def test_resume_rejects_an_extra_field_and_wrong_types() -> None:
    with pytest.raises(ValidationError):
        ResumeFields.model_validate({"name": "Alex Example", "salary": 1})
    with pytest.raises(ValidationError):
        ResumeFields.model_validate({"languages": "English"})
    with pytest.raises(ValidationError):
        ResumeFields.model_validate({"languages": ["English", "Spanish"]})  # a map, not a list
    with pytest.raises(ValidationError):
        ResumeFields.model_validate({"languages": {"English": 5}})
    with pytest.raises(ValidationError):
        ResumeFields.model_validate({"phone": 5550100})


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("work_mode", ["office"]),
        ("seniority", ["expert"]),
        ("needs_visa_sponsorship", "maybe"),
        ("relocation", "sometimes"),
        ("salary", {"period": "hour"}),
        ("salary", {"currency": "euro"}),
        ("salary", {"gross": "yes"}),
        ("stack", ["Python"]),
    ],
)
def test_requirements_reject_a_value_outside_its_set(field: str, value: object) -> None:
    with pytest.raises(ValidationError):
        RequirementsFields.model_validate({field: value})


def test_requirements_accept_the_labelling_values() -> None:
    fields = RequirementsFields.model_validate(
        {
            "positions": ["Lead Backend Engineer"],
            "stack": [["Python"], ["AWS", "GCP"]],
            "seniority": ["senior", "lead"],
            "work_mode": ["remote", "hybrid", "on_site"],
            "salary": {
                "min": 70000,
                "max": 90000,
                "currency": "EUR",
                "period": "year",
                "gross": True,
            },
            "needs_visa_sponsorship": "no",
            "relocation": "yes",
        }
    )
    assert fields.salary.gross is True
    assert fields.stack == [["Python"], ["AWS", "GCP"]]


def test_omitted_values_are_empty_and_nothing_is_filled_in() -> None:
    resume = ResumeFields.model_validate({})
    assert resume.model_dump() == {
        "name": None,
        "email": None,
        "phone": None,
        "linkedin": None,
        "location": None,
        "languages": {},
    }
    requirements = RequirementsFields.model_validate({})
    dump = requirements.model_dump()
    assert dump["salary"] == {
        "min": None,
        "max": None,
        "currency": None,
        "period": None,
        "gross": None,
    }
    assert dump["positions"] == dump["stack"] == dump["seniority"] == dump["work_mode"] == []
    assert dump["needs_visa_sponsorship"] is None
    assert dump["relocation"] is None
    assert dump["notice_period"] is None
    assert dump["tailoring_notes"] is None
