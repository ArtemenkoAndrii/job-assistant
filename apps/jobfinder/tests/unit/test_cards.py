"""Pure snapshot helpers (spec #27: AC30, AC31, AC34)."""

import json
from pathlib import Path

from jobfinder.browser.cards import (
    card_refs,
    crop_to_results,
    element_name,
    find_card_ref,
    job_id_from_url,
    redact,
)

PAGES = Path(__file__).resolve().parents[4] / "evals" / "synthetic" / "pages"


def snapshot(name: str) -> str:
    return json.loads((PAGES / f"{name}.json").read_text())["snapshot"]


def test_job_id_comes_from_current_job_id_or_the_view_path() -> None:
    assert job_id_from_url("https://www.linkedin.com/jobs/search/?currentJobId=4012345678&x=1")
    assert job_id_from_url("https://www.linkedin.com/jobs/search/?currentJobId=4012345678") == (
        "4012345678"
    )
    assert job_id_from_url("https://www.linkedin.com/jobs/view/4012345678/") == "4012345678"
    assert job_id_from_url("https://www.linkedin.com/jobs/view/lead-dev-at-x-4012345678?a=1") == (
        "4012345678"
    )
    for bad in (None, "", "https://www.linkedin.com/jobs/search/?currentJobId=abc", "https://x/y"):
        assert job_id_from_url(bad) is None


def test_a_card_is_found_by_its_title_and_company() -> None:
    page = snapshot("search-linkedin")
    assert find_card_ref(page, "Backend Developer", "Contoso Sample Works") == "s221"
    assert find_card_ref(page, "backend  developer", "CONTOSO SAMPLE WORKS") == "s221"
    assert find_card_ref(page, "Backend Developer", "Another Company") is None
    assert find_card_ref(page, "Unknown Title", "Contoso Sample Works") is None


def test_a_card_without_a_link_and_with_an_accessibility_suffix_is_found() -> None:
    page = snapshot("search-linkedin-nolinks")
    ref = find_card_ref(page, "Senior Software Engineer (Verified job)", "Tailspin Example Works")
    assert ref == find_card_ref(page, "Senior Software Engineer", "Tailspin Example Works")
    assert ref in card_refs(page)


def test_only_card_elements_are_known_refs() -> None:
    page = snapshot("search-linkedin")
    refs = card_refs(page)
    assert set(refs) == {"s211", "s221", "s231", "s241"}
    assert "s203" not in refs  # the heading is not a card
    assert element_name(page, "s212") == "Senior Platform Engineer"


def test_ac34_given_names_are_replaced() -> None:
    text = "Hello Alex Example, write to alex@example.com or ALEX EXAMPLE."
    out = redact(text, ("Alex Example", "alex@example.com"))
    assert "Alex" not in out and "example.com" not in out and out.count("[redacted]") == 3
    assert redact("ab", ("ab",)) == "ab"  # too short to be a safe match
    assert redact("text", ()) == "text"


def test_a_large_snapshot_is_cropped_to_the_results_list() -> None:
    cards = "\n".join(
        f"    - listitem [ref=i{i}]:\n      - generic [ref=c{i}] [cursor=pointer]: Card {i}"
        for i in range(200)
    )
    noise = "\n".join(f"  - paragraph [ref=n{i}]: footer text {i}" for i in range(2000))
    page = (
        "### Page\n- Page URL: https://www.linkedin.com/jobs/search/\n- Page Title: Jobs\n"
        f"### Snapshot\n```yaml\n- main [ref=m]:\n  - list [ref=l]:\n{cards}\n{noise}\n```"
    )
    cropped = crop_to_results(page, 20_000)
    assert len(cropped) <= 20_000 and "Page URL" in cropped
    assert "Card 5" in cropped and "footer text 1999" not in cropped
    assert crop_to_results("short", 100) == "short"
