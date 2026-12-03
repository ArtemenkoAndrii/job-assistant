"""Settings: the notification email (spec #26: AC45-AC47)."""

import pytest
from fastapi.testclient import TestClient

from jobfinder.storage.settings_repo import InMemorySettingsRepository
from tests.conftest import OWNER
from tests.unit.web_helpers import post_headers


def test_ac45_the_page_shows_the_sign_in_email_in_an_editable_field(
    client: TestClient, owner_headers: dict[str, str]
) -> None:
    body = client.get("/settings", headers=owner_headers).text
    assert f'name="email" type="email" value="{OWNER}"' in body
    assert '<label for="email">Notification email</label>' in body
    assert "System checks" in body or "Check A-1" in body  # the checks card stays


def test_ac46_a_valid_address_is_stored_shown_and_used_by_the_notifier_lookup(
    client: TestClient, owner_headers: dict[str, str], repo: InMemorySettingsRepository
) -> None:
    client.get("/settings", headers=owner_headers)  # creates the owner record
    response = client.post(
        "/settings/email", data={"email": " new@example.com "}, headers=post_headers(owner_headers)
    )
    assert response.status_code == 303 and response.headers["location"] == "/settings?saved=1"
    assert repo.notification_email() == "new@example.com"
    body = client.get("/settings?saved=1", headers=owner_headers).text
    assert 'value="new@example.com"' in body and "Notification email saved." in body


@pytest.mark.parametrize(
    "value",
    [
        "",
        "no-at-sign",
        "a@b",
        "a b@example.com",
        "a@example.com\nBcc: x@example.com",
        "a@" + "b" * 260 + ".com",
    ],
)
def test_ac47_an_invalid_address_shows_a_field_error_and_changes_nothing(
    client: TestClient,
    owner_headers: dict[str, str],
    repo: InMemorySettingsRepository,
    value: str,
) -> None:
    client.get("/settings", headers=owner_headers)
    response = client.post(
        "/settings/email", data={"email": value}, headers=post_headers(owner_headers)
    )
    assert response.status_code == 400
    assert 'id="email-error"' in response.text and 'aria-invalid="true"' in response.text
    assert repo.notification_email() == OWNER
