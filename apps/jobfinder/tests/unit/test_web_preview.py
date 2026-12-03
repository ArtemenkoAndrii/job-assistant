"""The preview of extracted fields (spec #26: AC28-AC36)."""

from collections.abc import Callable
from dataclasses import replace

import pytest
from fastapi.testclient import TestClient

from jobfinder.storage.file_store import InMemoryFileStore
from jobfinder.storage.ledger import InMemoryCostLedger
from jobfinder.storage.profiles_repo import InMemoryProfileRepository
from tests.unit.web_helpers import (
    REQUIREMENT_FIELDS,
    RESUME_FIELDS,
    gateway_for,
    payload_of,
    post_headers,
    preview,
    save,
    scripted,
    uploads,
)


def client_with(
    make_client: Callable[..., TestClient], model: object = None, **gateway_args: object
) -> TestClient:
    return make_client(gateway=gateway_for(model or scripted(), **gateway_args))  # type: ignore[arg-type]


def test_ac28_a_refused_file_shows_its_reason_next_to_its_name_and_stores_nothing(
    make_client: Callable[..., TestClient],
    owner_headers: dict[str, str],
    profiles_repo: InMemoryProfileRepository,
    file_store: InMemoryFileStore,
) -> None:
    model = scripted()
    client = client_with(make_client, model)
    files = uploads(resume=("resume.docx", b"text"))
    fragment = preview(client, owner_headers, files)
    assert "resume.docx" in fragment and "Use a PDF, TXT or Markdown" in fragment
    assert model.calls == []  # no model call for a refused file
    response = client.post(
        "/profiles",
        data={"name": "Keep this name", "fields": ""},
        files=files,
        headers=post_headers(owner_headers),
    )
    assert response.status_code == 400
    assert "resume.docx" in response.text and "Use a PDF, TXT or Markdown" in response.text
    assert 'value="Keep this name"' in response.text
    assert profiles_repo.list() == [] and file_store.files == {}


def test_ac29_the_preview_lists_the_six_and_eleven_fields_with_salary_parts(
    make_client: Callable[..., TestClient], owner_headers: dict[str, str]
) -> None:
    fragment = preview(client_with(make_client), owner_headers)
    assert "From your resume" in fragment and "From your requirements" in fragment
    for label in ("Name", "Email", "Phone", "LinkedIn", "Location", "Languages"):
        assert f"<dt>{label}</dt>" in fragment
    for label in (
        "Positions", "Stack", "Seniority", "Work mode", "Salary", "Locations",
        "Excluded companies", "Needs visa sponsorship", "Notice period", "Relocation",
        "Tailoring notes",
    ):  # fmt: skip
        assert f"<dt>{label}</dt>" in fragment
    assert "70,000 to 90,000 EUR per year, gross" in fragment
    assert "English (native)" in fragment and "Python; AWS or GCP" in fragment


def test_ac30_empty_fields_say_not_found_and_warn_except_positions(
    make_client: Callable[..., TestClient], owner_headers: dict[str, str]
) -> None:
    client = client_with(make_client, scripted(resume={}, requirements={"positions": []}))
    fragment = preview(client, owner_headers)
    assert fragment.count("Not found") == 17
    # Every field except positions carries the warning: 5 resume contacts + languages, 10 others.
    assert fragment.count("The file does not mention this.") == 16


def test_ac31_without_a_position_save_is_disabled_and_a_posted_save_is_refused(
    make_client: Callable[..., TestClient],
    owner_headers: dict[str, str],
    profiles_repo: InMemoryProfileRepository,
    file_store: InMemoryFileStore,
) -> None:
    client = client_with(make_client, scripted(requirements={"stack": [["Python"]]}))
    fragment = preview(client, owner_headers)
    assert (
        "No position was found in your requirements file. "
        "Upload a file that names at least one position." in fragment
    )
    assert "disabled" in fragment.split("Save profile")[0].rsplit("<button", 1)[1]
    response = save(client, owner_headers, payload_of(fragment))
    assert response.status_code == 400 and "No position was found" in response.text
    assert profiles_repo.list() == [] and file_store.files == {}


def test_a_preview_with_a_position_offers_an_enabled_save(
    make_client: Callable[..., TestClient], owner_headers: dict[str, str]
) -> None:
    fragment = preview(client_with(make_client), owner_headers)
    assert "disabled" not in fragment and "Save profile" in fragment


@pytest.mark.parametrize("kind", ["failure", "timeout"])
def test_ac33_an_extraction_error_offers_try_again_and_stores_nothing(
    make_client: Callable[..., TestClient],
    owner_headers: dict[str, str],
    profiles_repo: InMemoryProfileRepository,
    file_store: InMemoryFileStore,
    monkeypatch: pytest.MonkeyPatch,
    kind: str,
) -> None:
    if kind == "failure":
        model = scripted(fail=RuntimeError("provider down"))
    else:
        from jobfinder.llm import gateway as gateway_module

        model = scripted(delay=0.5)
        step = gateway_module.EXTRACT_PREVIEW
        monkeypatch.setitem(
            gateway_module.REGISTRY,
            step,
            replace(gateway_module.REGISTRY[step], timeout_seconds=0.05),
        )
    fragment = preview(client_with(make_client, model), owner_headers)
    assert "Try again" in fragment and "Save profile" not in fragment
    assert profiles_repo.list() == [] and file_store.files == {}


def test_ac34_new_files_give_a_new_preview_and_an_old_preview_cannot_save_other_files(
    make_client: Callable[..., TestClient],
    owner_headers: dict[str, str],
    profiles_repo: InMemoryProfileRepository,
) -> None:
    client = client_with(make_client)
    first = payload_of(preview(client, owner_headers))
    other = uploads(requirements=("requirements.md", b"REQUIREMENTS a different file"))
    second = payload_of(preview(client, owner_headers, other))
    assert first != second
    response = save(client, owner_headers, first, files=other)
    assert response.status_code == 400 and "files changed after the preview" in response.text
    assert profiles_repo.list() == []
    assert save(client, owner_headers, second, files=other).status_code == 303


def test_ac34_changing_a_file_clears_the_preview_without_a_script(
    make_client: Callable[..., TestClient], owner_headers: dict[str, str]
) -> None:
    client = client_with(make_client)
    page = client.get("/profiles/new", headers=owner_headers).text
    assert page.count('hx-get="/profiles/preview/clear"') == 2 and 'hx-params="none"' in page
    cleared = client.get("/profiles/preview/clear", headers=owner_headers)
    assert cleared.status_code == 200 and cleared.text == ""


def test_ac35_values_are_escaped_and_linkedin_is_text(
    make_client: Callable[..., TestClient], owner_headers: dict[str, str]
) -> None:
    resume = {
        **RESUME_FIELDS,
        "name": "<script>alert(1)</script>",
        "linkedin": "https://x.example.com/in/a",
    }
    fragment = preview(client_with(make_client, scripted(resume=resume)), owner_headers)
    assert "<script>alert(1)</script>" not in fragment
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in fragment
    assert (
        "https://x.example.com/in/a" in fragment and 'href="https://x.example.com' not in fragment
    )


def test_ac36_at_the_monthly_cap_previews_are_unavailable_until_next_month(
    make_client: Callable[..., TestClient], owner_headers: dict[str, str]
) -> None:
    ledger = InMemoryCostLedger()
    ledger.add("2026-12", "extract-preview", 1, 1, 10.0)
    model = scripted()
    client = client_with(make_client, model, ledger=ledger)
    fragment = preview(client, owner_headers)
    assert "Previews are unavailable until next month." in fragment
    assert "Try again" not in fragment and model.calls == []


def test_the_preview_reports_the_resume_and_requirement_values_it_was_given(
    make_client: Callable[..., TestClient], owner_headers: dict[str, str]
) -> None:
    fragment = preview(client_with(make_client), owner_headers)
    assert RESUME_FIELDS["email"] in fragment
    assert REQUIREMENT_FIELDS["positions"][0] in fragment
