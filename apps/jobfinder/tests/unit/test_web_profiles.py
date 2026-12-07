"""Profiles list, limit, save, activate, delete (spec #26: AC23-AC26, AC37-AC44)."""

from collections.abc import Callable
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from jobfinder.domain.profiles import Profile, RequirementsFields, ResumeFields
from jobfinder.storage.file_store import InMemoryFileStore
from jobfinder.storage.profiles_repo import InMemoryProfileRepository
from tests.unit.web_helpers import (
    HOST,
    REQUIREMENT_FIELDS,
    RESUME_FIELDS,
    gateway_for,
    payload_of,
    post_headers,
    preview,
    save,
    scripted,
)

START = datetime(2026, 12, 2, 12, 0, tzinfo=UTC)


def make_profile(n: int, *, active: bool = False) -> Profile:
    return Profile(
        id=f"id{n}",
        name=f"Profile {n}",
        active=active,
        created_at=START + timedelta(days=n),
        resume_path=f"profiles/id{n}/resume.txt",
        requirements_path=f"profiles/id{n}/requirements.md",
        resume=ResumeFields(),
        requirements=RequirementsFields(positions=["Backend Engineer"]),
    )


@pytest.fixture
def client(make_client: Callable[..., TestClient]) -> TestClient:
    return make_client(gateway=gateway_for(scripted()))


def test_ac23_empty_state_and_enabled_new_profile(
    client: TestClient, owner_headers: dict[str, str]
) -> None:
    body = client.get("/profiles", headers=owner_headers).text
    assert "No profiles yet. Create one to start." in body
    assert 'href="/profiles/new"' in body
    assert "disabled" not in body


def test_ac24_cards_show_name_state_and_date(
    client: TestClient, owner_headers: dict[str, str], profiles_repo: InMemoryProfileRepository
) -> None:
    profiles_repo.create(make_profile(0, active=True))
    profiles_repo.create(make_profile(1))
    body = client.get("/profiles", headers=owner_headers).text
    assert "Profile 0" in body and "Profile 1" in body
    assert ">Active</span>" in body and ">Inactive</span>" in body
    assert "2 Dec 2026" in body and "3 Dec 2026" in body


def test_ac25_at_three_profiles_new_is_disabled_and_a_create_is_refused(
    client: TestClient, owner_headers: dict[str, str], profiles_repo: InMemoryProfileRepository
) -> None:
    fragment = preview(client, owner_headers)
    payload = payload_of(fragment)
    for n in range(3):
        profiles_repo.create(make_profile(n))
    body = client.get("/profiles", headers=owner_headers).text
    assert "maximum of 3 profiles" in body
    assert 'href="/profiles/new"' not in body and "disabled" in body
    assert client.get("/profiles/new", headers=owner_headers).status_code == 303
    response = save(client, owner_headers, payload)
    assert response.status_code == 409
    assert len(profiles_repo.list()) == 3


def test_ac37_save_creates_an_inactive_profile_and_stores_both_files(
    client: TestClient,
    owner_headers: dict[str, str],
    profiles_repo: InMemoryProfileRepository,
    file_store: InMemoryFileStore,
) -> None:
    response = save(client, owner_headers, payload_of(preview(client, owner_headers)))
    assert response.status_code == 303 and response.headers["location"] == "/profiles"
    (profile,) = profiles_repo.list()
    assert profile.active is False and profile.name == "Backend roles"
    assert profile.resume.model_dump(mode="json") == {
        **{"name": None, "email": None, "phone": None, "linkedin": None, "location": None},
        **RESUME_FIELDS,
    }
    assert profile.requirements.positions == REQUIREMENT_FIELDS["positions"]
    assert profile.resume_path == f"profiles/{profile.id}/resume.txt"
    assert profile.requirements_path == f"profiles/{profile.id}/requirements.md"
    assert set(file_store.files) == {profile.resume_path, profile.requirements_path}


def test_ac32_other_missing_fields_do_not_block_the_save(
    make_client: Callable[..., TestClient],
    owner_headers: dict[str, str],
    profiles_repo: InMemoryProfileRepository,
) -> None:
    only_position = {"positions": ["Backend Engineer"]}
    client = make_client(gateway=gateway_for(scripted(requirements=only_position)))
    assert (
        save(client, owner_headers, payload_of(preview(client, owner_headers))).status_code == 303
    )
    assert len(profiles_repo.list()) == 1


@pytest.mark.parametrize(
    "payload",
    ["", "not json", "{}", '{"resume": {}, "requirements": {}}'],
)
def test_ac38_a_missing_or_invalid_payload_is_refused(
    client: TestClient,
    owner_headers: dict[str, str],
    profiles_repo: InMemoryProfileRepository,
    file_store: InMemoryFileStore,
    payload: str,
) -> None:
    response = save(client, owner_headers, payload)
    assert response.status_code == 400 and "Preview your files" in response.text
    assert profiles_repo.list() == [] and file_store.files == {}


def test_ac38_a_payload_that_fails_the_typed_models_is_refused(
    client: TestClient, owner_headers: dict[str, str], profiles_repo: InMemoryProfileRepository
) -> None:
    payload = payload_of(preview(client, owner_headers)).replace('"remote"', '"office"')
    assert save(client, owner_headers, payload).status_code == 400
    assert profiles_repo.list() == []


@pytest.mark.parametrize("name", ["", "   ", "x" * 61])
def test_ac39_a_bad_name_shows_a_field_error_and_stores_nothing(
    client: TestClient,
    owner_headers: dict[str, str],
    profiles_repo: InMemoryProfileRepository,
    file_store: InMemoryFileStore,
    name: str,
) -> None:
    payload = payload_of(preview(client, owner_headers))
    response = save(client, owner_headers, payload, name=name)
    assert response.status_code == 400 and 'id="name-error"' in response.text
    assert profiles_repo.list() == [] and file_store.files == {}


def test_ac40_a_failing_second_file_leaves_no_file_and_no_profile(
    client: TestClient,
    owner_headers: dict[str, str],
    profiles_repo: InMemoryProfileRepository,
    file_store: InMemoryFileStore,
) -> None:
    payload = payload_of(preview(client, owner_headers))
    real_put = file_store.put

    def failing_put(path: str, data: bytes) -> None:
        if "requirements" in path:
            raise OSError("storage down")
        real_put(path, data)

    file_store.put = failing_put  # type: ignore[method-assign]
    response = save(client, owner_headers, payload)
    assert response.status_code == 500 and "could not be saved" in response.text
    assert profiles_repo.list() == [] and file_store.files == {}


def test_ac40_a_failing_document_write_removes_the_stored_files(
    client: TestClient,
    owner_headers: dict[str, str],
    profiles_repo: InMemoryProfileRepository,
    file_store: InMemoryFileStore,
) -> None:
    payload = payload_of(preview(client, owner_headers))

    def failing_create(profile: Profile) -> None:
        raise OSError("firestore down")

    profiles_repo.create = failing_create  # type: ignore[method-assign]
    assert save(client, owner_headers, payload).status_code == 500
    assert profiles_repo.list() == [] and file_store.files == {}


def test_ac41_ac42_activate_and_deactivate_persist(
    client: TestClient, owner_headers: dict[str, str], profiles_repo: InMemoryProfileRepository
) -> None:
    profiles_repo.create(make_profile(0))
    headers = post_headers(owner_headers)
    assert client.post("/profiles/id0/activate", headers=headers).status_code == 303
    assert ">Active</span>" in client.get("/profiles", headers=owner_headers).text
    assert client.post("/profiles/id0/deactivate", headers=headers).status_code == 303
    assert ">Inactive</span>" in client.get("/profiles", headers=owner_headers).text
    assert client.post("/profiles/nope/activate", headers=headers).status_code == 404


def test_ac43_delete_confirms_then_removes_document_and_files_only_for_that_profile(
    client: TestClient,
    owner_headers: dict[str, str],
    profiles_repo: InMemoryProfileRepository,
    file_store: InMemoryFileStore,
) -> None:
    for n in range(2):
        profiles_repo.create(make_profile(n))
        file_store.put(f"profiles/id{n}/resume.txt", b"r")
        file_store.put(f"profiles/id{n}/requirements.md", b"q")
    page = client.get("/profiles/id0/delete", headers=owner_headers).text
    assert (
        "Profile 0" in page
        and "its runs and the vacancies they found are deleted" in page
        and 'href="/profiles"' in page
    )
    assert len(profiles_repo.list()) == 2  # cancel is a link: nothing changed
    response = client.post("/profiles/id0/delete", headers=post_headers(owner_headers))
    assert response.status_code == 303
    assert [p.id for p in profiles_repo.list()] == ["id1"]
    assert set(file_store.files) == {"profiles/id1/resume.txt", "profiles/id1/requirements.md"}
    assert client.get("/profiles/id0/delete", headers=owner_headers).status_code == 404


def test_ac44_a_failed_file_delete_keeps_the_document_and_a_retry_completes(
    client: TestClient,
    owner_headers: dict[str, str],
    profiles_repo: InMemoryProfileRepository,
    file_store: InMemoryFileStore,
) -> None:
    profiles_repo.create(make_profile(0))
    file_store.put("profiles/id0/resume.txt", b"r")
    file_store.put("profiles/id0/requirements.md", b"q")
    real_delete = file_store.delete
    failing = {"on": True}

    def flaky_delete(path: str) -> None:
        if failing["on"] and "requirements" in path:
            raise OSError("storage down")
        real_delete(path)

    file_store.delete = flaky_delete  # type: ignore[method-assign]
    headers = post_headers(owner_headers)
    first = client.post("/profiles/id0/delete", headers=headers)
    assert first.status_code == 500 and "could not be deleted" in first.text
    assert [p.id for p in profiles_repo.list()] == ["id0"]
    failing["on"] = False
    assert client.post("/profiles/id0/delete", headers=headers).status_code == 303
    assert profiles_repo.list() == [] and file_store.files == {}


def test_114_ac1_a_profile_stored_without_the_setting_reads_as_on() -> None:
    document = make_profile(0).model_dump(mode="json")
    document.pop("remember_seen")
    assert Profile.model_validate(document).remember_seen is True


def test_114_ac2_the_form_offers_a_checked_box_and_the_save_stores_the_choice(
    client: TestClient, owner_headers: dict[str, str], profiles_repo: InMemoryProfileRepository
) -> None:
    form = client.get("/profiles/new", headers=owner_headers).text
    assert 'name="remember_seen"' in form and "checked" in form
    assert "Remember already seen" in form
    payload = payload_of(preview(client, owner_headers))
    save(client, owner_headers, payload)  # the box is not sent: off
    save(client, owner_headers, payload, name="Kept", extra={"remember_seen": "on"})
    by_name = {p.name: p for p in profiles_repo.list()}
    assert by_name["Backend roles"].remember_seen is False
    assert by_name["Kept"].remember_seen is True


def test_114_ac2_a_refused_save_keeps_the_choice_in_the_form(
    client: TestClient, owner_headers: dict[str, str]
) -> None:
    refused = client.post(
        "/profiles",
        data={"name": "", "fields": ""},
        files={"resume": ("resume.txt", b"x"), "requirements": ("requirements.md", b"y")},
        headers=post_headers(owner_headers),
    )
    assert (
        refused.status_code == 400 and " checked" not in refused.text.split("remember_seen")[1][:80]
    )


def test_114_ac3_ac16_the_card_control_flips_the_setting_and_shows_the_hint(
    client: TestClient, owner_headers: dict[str, str], profiles_repo: InMemoryProfileRepository
) -> None:
    profiles_repo.create(make_profile(0))
    profiles_repo.create(make_profile(1))
    headers = post_headers(owner_headers)
    body = client.get("/profiles", headers=owner_headers).text
    assert "Re-opens already-seen vacancies" not in body and "Re-open seen vacancies" in body
    off = client.post("/profiles/id0/remember-seen", data={"value": "off"}, headers=headers)
    assert off.status_code == 303
    body = client.get("/profiles", headers=owner_headers).text
    assert body.count("Re-opens already-seen vacancies") == 1  # only Profile 0
    assert "Stop re-opening" in body and profiles_repo.get("id0").remember_seen is False  # type: ignore[union-attr]
    assert profiles_repo.get("id1").remember_seen is True  # type: ignore[union-attr]
    client.post("/profiles/id0/remember-seen", data={"value": "on"}, headers=headers)
    assert (
        "Re-opens already-seen vacancies" not in client.get("/profiles", headers=owner_headers).text
    )


def test_114_ac4_the_toggle_is_refused_without_the_owner_or_a_good_origin_and_for_bad_input(
    client: TestClient, owner_headers: dict[str, str], profiles_repo: InMemoryProfileRepository
) -> None:
    profiles_repo.create(make_profile(0))
    path, data = "/profiles/id0/remember-seen", {"value": "off"}
    foreign = {**owner_headers, "origin": "https://evil.example.com"}
    assert client.post(path, data=data, headers=foreign).status_code == 403
    assert client.post(path, data=data, headers=owner_headers).status_code == 403
    assert client.post(path, data=data, headers={"origin": f"https://{HOST}"}).status_code == 401
    assert profiles_repo.get("id0").remember_seen is True  # type: ignore[union-attr]
    headers = post_headers(owner_headers)
    assert (
        client.post("/profiles/nope/remember-seen", data=data, headers=headers).status_code == 404
    )
    assert client.post(path, data={"value": "maybe"}, headers=headers).status_code == 400
