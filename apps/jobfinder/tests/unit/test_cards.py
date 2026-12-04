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


# -- the details pane of a split view ---------------------------------------------------------


def split_view(cards: int = 300, body_chars: int = 200) -> str:
    items = "\n".join(
        f"      - listitem [ref=i{i}]:\n        - generic [ref=c{i}] [cursor=pointer]:\n"
        f"          - generic [ref=t{i}]: List card {i}\n          - generic [ref=n{i}]: Other Co"
        for i in range(cards)
    )
    details = (
        '    - generic [ref=d1]:\n      - heading "The Real Title" [level=1] [ref=d2]\n'
        '      - heading "About the job" [level=2] [ref=d3]\n'
        f"      - paragraph [ref=d4]: DETAILS TEXT {'x' * body_chars}\n"
        "      - list [ref=d5]:\n        - listitem [ref=d6]: first bullet\n"
        "        - listitem [ref=d7]: second bullet\n        - listitem [ref=d8]: third bullet"
    )
    return (
        "### Page\n- Page URL: https://www.linkedin.com/jobs/search/?currentJobId=9000000001\n"
        "- Page Title: The Real Title | Acme | LinkedIn\n### Snapshot\n```yaml\n"
        f"- main [ref=m1]:\n  - generic [ref=g1]:\n    - list [ref=l1]:\n{items}\n{details}\n```"
    )


def test_the_details_pane_is_kept_and_the_results_list_is_dropped() -> None:
    from jobfinder.browser.cards import crop_to_details

    cropped = crop_to_details(split_view(), 80_000)
    assert cropped is not None
    assert "DETAILS TEXT" in cropped and "third bullet" in cropped
    assert "The Real Title" in cropped and "Page Title" in cropped
    assert "List card 5" not in cropped and "List card 299" not in cropped


def test_the_details_crop_fits_the_limit_and_a_missing_pane_gives_none() -> None:
    from jobfinder.browser.cards import crop_to_details

    assert len(crop_to_details(split_view(body_chars=5_000), 1_000) or "") <= 1_000
    no_pane = split_view().replace("About the job", "Something else")
    assert crop_to_details(no_pane, 80_000) is None
    assert crop_to_details("no snapshot here", 80_000) is None


def test_the_spanish_details_heading_is_found_too() -> None:
    from jobfinder.browser.cards import crop_to_details

    spanish = split_view().replace("About the job", "Acerca del empleo")
    assert "DETAILS TEXT" in (crop_to_details(spanish, 80_000) or "")


def _button_page(shape: str) -> str:
    from tests.unit.linkedin_fakes import FakeCard, FakeLinkedIn

    cards = [
        FakeCard("Platform Engineer", "Northwind Labs", shape=shape),
        FakeCard("Data Engineer", "Fabrikam Works", shape=shape),
    ]
    fake = FakeLinkedIn([cards])
    return fake.call_tool("browser_navigate", {"url": "https://x/?start=0"}).text


def test_ai_search_cards_are_clickable_buttons_in_three_shapes() -> None:
    for shape in ("button_title_first", "button_company_first", "button_unnamed"):
        page = _button_page(shape)
        assert set(card_refs(page)) == {"c0", "c1"}, shape
        assert find_card_ref(page, "Platform Engineer", "Northwind Labs") == "c0"
        assert find_card_ref(page, "data engineer", "FABRIKAM WORKS") == "c1"
        assert find_card_ref(page, "Platform Engineer", "Fabrikam Works") is None


def test_the_buttons_inside_an_ai_search_card_are_never_cards() -> None:
    page = _button_page("button_title_first")
    for inner in ("x0", "z0", "x1", "z1"):
        assert inner not in card_refs(page)


def test_a_filter_pill_is_not_a_card() -> None:
    page = '- main:\n  - button "Remote" [ref=p1] [cursor=pointer]:\n    - generic: Remote\n'
    assert card_refs(page) == {}


def test_pagination_buttons_are_not_cards_in_a_list_either() -> None:
    page = (
        "- list [ref=l]:\n"
        '  - listitem [ref=i1]:\n    - button "Page 1" [ref=p1] [cursor=pointer]:\n'
        "      - generic: 1\n"
        '  - listitem [ref=i2]:\n    - button "Page 2" [ref=p2] [cursor=pointer]:\n'
        "      - generic: 2\n"
    )
    assert card_refs(page) == {}
