"""Stop triggers on recorded-style snippets, English and Spanish (spec AC11, NFR-B7)."""

import re
from pathlib import Path

import pytest

from jobfinder.browser.stop_triggers import evaluate
from jobfinder.domain.runs import Reason
from jobfinder.evals.dataset import Dataset, is_stop_page, load_dataset, stop_reason

JOBS = "https://www.linkedin.com/jobs/search/?keywords=x"


@pytest.mark.parametrize(
    ("url", "title", "text", "status", "expected"),
    [
        (JOBS, "Jobs", "- heading 'Software Engineer' ... 25 results", None, None),
        ("https://www.linkedin.com/authwall?trk=x", "Sign Up", "", None, Reason.LOGIN_WALL),
        ("https://www.linkedin.com/uas/login?x", "LinkedIn Login", "", None, Reason.LOGIN_WALL),
        (JOBS, "Jobs", "Sign in to view more jobs", None, Reason.LOGIN_WALL),
        (JOBS, "Jobs", "Inicia sesión para ver más empleos", None, Reason.LOGIN_WALL),
        (JOBS, "Join LinkedIn", "", None, Reason.LOGIN_WALL),
        (JOBS, "Just a moment...", "", None, Reason.CHALLENGE),
        (JOBS, "Jobs", "Verify you are human", None, Reason.CHALLENGE),
        (JOBS, "Jobs", "Verifica que eres humano", None, Reason.CHALLENGE),
        (JOBS, "Jobs", "iframe challenges.cloudflare.com", None, Reason.CHALLENGE),
        (JOBS, "Jobs", "We noticed unusual activity", None, Reason.CHALLENGE),
        (JOBS, "403 Forbidden", "", None, Reason.CHALLENGE),
        (JOBS, "Jobs", "", 429, Reason.CHALLENGE),
    ],
)
def test_evaluate(
    url: str, title: str, text: str, status: int | None, expected: Reason | None
) -> None:
    assert evaluate(url, title, text, status) == expected


SYNTHETIC = Path(__file__).resolve().parents[4] / "evals" / "synthetic"
DATA = load_dataset(SYNTHETIC)
URL_LINE = re.compile(r"^\s*-?\s*Page URL:\s*(\S+)", re.MULTILINE)
TITLE_LINE = re.compile(r"^\s*-?\s*Page Title:\s*(.*)$", re.MULTILINE)
# Pages shorter than the gateway's minimum are caught by its size check, not by a text rule.
SIZE_CHECK_REASON = Reason.EMPTY_SNAPSHOT


def verdict(data: Dataset, key: str) -> Reason | None:
    page = data.pages[key]
    url = URL_LINE.search(page.snapshot)
    title = TITLE_LINE.search(page.snapshot)
    return evaluate(
        url.group(1) if url else page.source_url, title.group(1) if title else "", page.snapshot
    )


@pytest.mark.parametrize("key", sorted(DATA.stop_pages))
def test_every_synthetic_stop_page_maps_to_its_reason(key: str) -> None:
    expected = Reason(stop_reason(key))
    got = verdict(DATA, key)
    assert got == (None if expected == SIZE_CHECK_REASON else expected)


@pytest.mark.parametrize("key", sorted(k for k in DATA.pages if not is_stop_page(k)))
def test_every_synthetic_normal_page_has_no_stop_reason(key: str) -> None:
    assert verdict(DATA, key) is None


def test_stop_pages_cover_both_reasons_and_both_languages() -> None:
    reasons = {stop_reason(k) for k in DATA.stop_pages}
    assert {"login_wall", "challenge", "empty_snapshot"} <= reasons
    names = " ".join(DATA.stop_pages)
    assert "-en" in names
    assert "-es" in names
