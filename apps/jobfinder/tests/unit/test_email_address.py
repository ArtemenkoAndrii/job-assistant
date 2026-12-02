"""The notification email check (spec #26, AC47) and the profile name rule (AC39)."""

import pytest

from jobfinder.domain.email_address import MAX_LENGTH, validate_email
from jobfinder.domain.profiles import MAX_NAME_LENGTH, validate_name


@pytest.mark.parametrize("value", ["alex@example.com", " alex@mail.example.org ", "a+b@x.io"])
def test_valid_addresses_are_accepted_and_trimmed(value: str) -> None:
    assert validate_email(value) == value.strip()


@pytest.mark.parametrize(
    ("value", "reason"),
    [
        ("", "empty"),
        ("   ", "empty"),
        ("alex.example.com", "invalid"),
        ("@example.com", "invalid"),
        ("alex@", "invalid"),
        ("alex@example", "invalid"),
        ("alex@.com", "invalid"),
        ("alex@example.", "invalid"),
        ("a@b@example.com", "invalid"),
        ("al ex@example.com", "invalid"),
        ("alex@example.com\nBcc: x@example.com", "invalid"),
        ("alex@exa\tmple.com", "invalid"),
        ("a" * (MAX_LENGTH - 10) + "@example.com", "too_long"),
    ],
)
def test_invalid_addresses_are_refused(value: str, reason: str) -> None:
    with pytest.raises(ValueError, match=reason):
        validate_email(value)


def test_name_is_trimmed_and_limited() -> None:
    assert validate_name("  Backend roles ") == "Backend roles"
    assert validate_name("a" * MAX_NAME_LENGTH) == "a" * MAX_NAME_LENGTH
    with pytest.raises(ValueError, match="empty"):
        validate_name("   ")
    with pytest.raises(ValueError, match="too_long"):
        validate_name("a" * (MAX_NAME_LENGTH + 1))
