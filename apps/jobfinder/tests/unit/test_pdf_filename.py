"""The download's file name and header (spec #30: AC12)."""

from datetime import UTC, datetime
from urllib.parse import unquote

from jobfinder.domain.resumes import TailoredResume
from jobfinder.pdf.filename import MAX_STEM, content_disposition, download_name
from tests.unit.pdf_fixtures import CREATED, full_resume, stored


def _named(name: str | None) -> TailoredResume:
    return full_resume().model_copy(update={"name": name})


def test_ac12_the_name_is_name_company_and_the_day_the_resume_was_prepared() -> None:
    assert download_name(stored(), "Acme") == "Alex Sample - Acme - 2026-12-09.pdf"


def test_ac12_the_date_is_the_utc_day_of_created_at_so_repeats_give_the_same_name() -> None:
    late = datetime(2026, 12, 9, 23, 30, tzinfo=UTC)
    first = download_name(stored(created_at=late), "Acme")
    assert (
        first
        == download_name(stored(created_at=late), "Acme")
        == ("Alex Sample - Acme - 2026-12-09.pdf")
    )


def test_ac12_forbidden_characters_and_control_characters_are_removed() -> None:
    hostile = stored(_named('Al/ex\\ "S:a*m?p<l>e|\n\x00'))
    name = download_name(hostile, "Ac/me\tLtd")
    assert name == "Al ex S a m p l e - Ac me Ltd - 2026-12-09.pdf"
    assert not any(c in name for c in '/\\:*?"<>|\n\t\x00')


def test_ac12_a_long_name_is_cut_to_150_characters_and_keeps_the_date() -> None:
    name = download_name(stored(_named("A" * 400)), "B" * 400)
    assert len(name.removesuffix(".pdf")) <= MAX_STEM
    assert name.endswith(" - 2026-12-09.pdf")


def test_ac12_a_missing_name_or_company_is_left_out_with_its_separator() -> None:
    assert download_name(stored(_named(None)), "Acme") == "Resume - Acme - 2026-12-09.pdf"
    assert download_name(stored(), None) == "Alex Sample - 2026-12-09.pdf"
    assert download_name(stored(), "  ") == "Alex Sample - 2026-12-09.pdf"
    assert download_name(stored(_named(None)), None) == "Resume - 2026-12-09.pdf"
    assert CREATED.year == 2026


def test_ac12_the_header_is_an_attachment_with_an_ascii_fallback_and_a_utf8_name() -> None:
    name = download_name(stored(_named("José Núñez")), "Acme")
    header = content_disposition(name)
    assert header.startswith("attachment; ")
    assert 'filename="Jose Nunez - Acme - 2026-12-09.pdf"' in header
    assert "filename*=UTF-8''Jos%C3%A9%20N%C3%BA%C3%B1ez%20-%20Acme%20-%202026-12-09.pdf" in header
    assert unquote(header.split("UTF-8''")[1]) == name


def test_ac12_a_name_with_no_ascii_letters_falls_back_to_a_plain_file_name() -> None:
    header = content_disposition(download_name(stored(_named("Иван Петров")), None))
    assert 'filename="2026-12-09.pdf"' in header
    assert "filename*=UTF-8''" in header
