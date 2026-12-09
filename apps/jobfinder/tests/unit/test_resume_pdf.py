"""The rendered PDF (spec #30: AC3, AC5-AC11, the fetch guard). Synthetic resumes only (NFR-P7)."""

import re
from typing import Any

import pytest

from jobfinder.domain.resumes import (
    ContactItem,
    ContactKind,
    EducationEntry,
    ExperienceEntry,
    SkillGroup,
    TailoredResume,
)
from jobfinder.pdf import resume_pdf
from jobfinder.pdf.resume_pdf import PACKAGE_DIR, build_contacts, build_skills, render_resume_pdf
from jobfinder.pdf.smoke import inter_fonts
from tests.unit.pdf_fixtures import (
    BULLET_WITH_ADDED,
    CONTACTS,
    HEADINGS,
    LEARN,
    NOTE,
    WHY,
    flat,
    full_resume,
    reader,
    stored,
    text_of,
)

PAGE_NUMBER = re.compile(r"\d+ / \d+")


def _pdf(resume: TailoredResume | None = None, **kwargs: Any) -> bytes:
    return render_resume_pdf(stored(resume, **kwargs))


def _words(resume: TailoredResume) -> list[str]:
    """Every string of the stored resume and its contacts, as the PDF must show them."""
    out = [resume.name or "", resume.headline or "", resume.summary or ""]
    for group in resume.skills:
        out += [group.label, *group.items]
    for job in resume.experience:
        out += [job.role, job.employer, job.period, job.location or "", *job.bullets]
    for edu in resume.education:
        out += [edu.qualification or "", edu.institution, edu.period or ""]
    for section in resume.other_sections:
        out += [section.title, *section.items]
    return [w for w in out if w]


def test_ac3_a_prepared_resume_gives_a_small_text_pdf() -> None:
    data = _pdf()
    assert data.startswith(b"%PDF") and len(data) <= 2 * 1024 * 1024
    assert text_of(data).strip()


def test_ac5_the_pdf_holds_every_stored_string_and_nothing_else_but_page_numbers() -> None:
    resume = full_resume()
    shown = flat(text_of(_pdf(resume))).upper()
    expected = [*_words(resume), *(c.text for c in CONTACTS), "Terraform", *HEADINGS]
    for word in expected:
        assert flat(word).upper() in shown, word
    rest = shown
    for word in sorted({flat(w).upper() for w in expected}, key=len, reverse=True):
        rest = rest.replace(word, " ")
    rest = PAGE_NUMBER.sub(" ", rest)
    assert re.sub(r"[\s,:·•\-/]", "", rest) == ""  # nothing is left over


def test_ac6_added_skills_are_ordinary_skills_with_no_notes_or_marks() -> None:
    text = flat(text_of(_pdf()))
    for private in (WHY, LEARN, NOTE, "Added:"):
        assert private not in text.upper() and private not in text
    assert BULLET_WITH_ADDED in text  # ordinary words are not filtered
    assert "Kubernetes" in text and "Terraform" in text


def test_ac6_an_added_skill_no_group_lists_is_appended_as_an_unlabelled_group() -> None:
    groups = build_skills(stored())
    assert groups[-1] == {"label": "", "items": ["Terraform"]}  # Kubernetes is in a group
    assert [g["label"] for g in groups[:-1]] == ["Languages", "Platform"]


def test_ac6_empty_groups_are_dropped() -> None:
    resume = full_resume().model_copy(
        update={"skills": [SkillGroup(label="Empty", items=[]), SkillGroup(items=["Go"])]}
    )
    assert [g["items"] for g in build_skills(stored(resume))] == [
        ["Go"],
        ["Kubernetes", "Terraform"],
    ]


def test_ac7_headings_come_in_order_whole_and_empty_sections_are_absent() -> None:
    text = flat(text_of(_pdf())).upper()
    positions = [text.index(h) for h in HEADINGS]
    assert positions == sorted(positions)
    assert "S U M" not in text
    bare = TailoredResume(name="Alex Sample", summary="Short summary.")
    only = flat(text_of(_pdf(bare))).upper()
    assert "SUMMARY" in only
    assert not any(h in only for h in ("SKILLS", "EXPERIENCE", "EDUCATION"))


def test_ac8_contacts_are_whole_in_order_and_linked_as_specified() -> None:
    data = _pdf()
    text = flat(text_of(data))
    positions = [text.index(c.text) for c in CONTACTS]
    assert positions == sorted(positions)
    assert "alex-sample-example" in text  # the hyphenated address survives extraction
    links = []
    for page in reader(data).pages:
        for annot in page.get("/Annots", []):
            uri = annot.get_object().get("/A", {}).get("/URI")
            if uri:
                links.append(str(uri).rstrip("/"))
    assert sorted(links) == sorted(
        [
            "mailto:alex.sample@example.com",
            "https://www.linkedin.com/in/alex-sample-example",
            "https://github.com/alex-sample",
        ]
    )


def test_ac8_build_contacts_follows_the_link_rules() -> None:
    built = build_contacts(
        [
            ContactItem(ContactKind.EMAIL, "a@example.com"),
            ContactItem(ContactKind.PHONE, "+34 600 000 000"),
            ContactItem(ContactKind.URL, "http://example.com/x"),
            ContactItem(ContactKind.URL, "www.example.com/y"),
        ]
    )
    assert [(c.text, c.href) for c in built] == [
        ("a@example.com", "mailto:a@example.com"),
        ("+34 600 000 000", None),
        ("http://example.com/x", "http://example.com/x"),
        ("www.example.com/y", "https://www.example.com/y"),
    ]


def test_ac9_no_contacts_is_not_an_error_and_the_header_holds_name_and_headline() -> None:
    data = _pdf(contacts=[])
    text = flat(text_of(data))
    assert text.startswith("Alex Sample Backend engineer")
    assert "mailto" not in str(data[:0]) and not any(
        page.get("/Annots") for page in reader(data).pages
    )


def test_ac10_spanish_and_cyrillic_text_is_unchanged_with_english_headings() -> None:
    cases = [
        (
            "Ingeniero de software con experiencia en sistemas distribuidos. ñ á é í ó ú ¿¡",
            "Español",
        ),
        ("Инженер-программист с опытом распределённых систем. Ёё Щщ Юю", "Русский"),  # noqa: RUF001
    ]
    for summary, language in cases:
        resume = TailoredResume(
            name="Alex Sample",
            summary=summary,
            skills=[SkillGroup(label=language, items=["Python"])],
            experience=[
                ExperienceEntry(
                    employer="Acme",
                    role=summary[:20],
                    period="2020 - 2024",
                    bullets=[summary],
                )
            ],
            education=[EducationEntry(institution="Universidad", qualification="Grado")],
        )
        data = _pdf(resume)
        text = flat(text_of(data))
        assert summary in text, language
        assert all(h in text.upper() for h in HEADINGS)
        fonts = inter_fonts(reader(data))
        assert fonts and all(fonts.values()), fonts  # embedded Inter programs, none fell back


def test_ac11_a_long_resume_is_a_plain_a4_with_page_numbers_and_no_stranded_heading() -> None:
    jobs = [
        ExperienceEntry(
            employer=f"Company {n}",
            role=f"Role {n}",
            period="2010 - 2012",
            bullets=[f"Delivered feature {n}.{i} for the booking platform" for i in range(6)],
        )
        for n in range(12)
    ]
    data = _pdf(full_resume().model_copy(update={"experience": jobs}))
    pages = reader(data).pages
    count = len(pages)
    assert count >= 2
    for number, page in enumerate(pages, start=1):
        box = page.mediabox
        assert abs(float(box.width) - 595.28) < 1 and abs(float(box.height) - 841.89) < 1
        resources: Any = page["/Resources"].get_object()
        assert not resources.get("/XObject")  # no images
        lines = [ln.strip() for ln in page.extract_text().splitlines() if ln.strip()]
        assert lines[-1] == f"{number} / {count}"
        assert lines[-2].upper() not in HEADINGS


def test_the_fetcher_reads_package_files_only() -> None:
    fetcher = resume_pdf._PackageFetcher()  # pyright: ignore[reportPrivateUsage]
    assert fetcher.fetch((PACKAGE_DIR / "modern.css").as_uri()).read()
    assert fetcher.fetch(f"file://localhost{PACKAGE_DIR}/modern.css").read()  # the host `localhost`
    up = len(PACKAGE_DIR.parts)  # enough steps to reach the file system root
    for url in (
        "https://example.com/x.png",
        "http://example.com/",
        "ftp://example.com/x",
        "data:text/plain;base64,AAAA",
        "file:///etc/passwd",
        (PACKAGE_DIR / ".." / "config.py").as_uri(),
        # urllib decodes the path after a check on the raw text would have passed it:
        f"file://{PACKAGE_DIR}/{'%2e%2e/' * up}etc/hostname",  # encoded dots
        f"file://{PACKAGE_DIR}/{'..%2F' * up}etc/hostname",  # encoded slashes
        f"file://{PACKAGE_DIR}/{'%2e%2e%2F' * up}etc/hostname",  # both
        f"file://{PACKAGE_DIR}/modern.css%00.png",  # a NUL byte
        f"file://example.com{PACKAGE_DIR}/modern.css",  # another host
        f"{(PACKAGE_DIR / 'modern.css').as_uri()}?x=1",  # a query
        f"{(PACKAGE_DIR / 'modern.css').as_uri()}#x",  # a fragment
    ):
        with pytest.raises(ValueError):
            fetcher.fetch(url)


def test_stored_strings_stay_literal_and_trigger_no_fetch(monkeypatch: pytest.MonkeyPatch) -> None:
    attempted: list[str] = []
    from weasyprint.urls import URLFetcher

    original = URLFetcher.fetch

    def spy(self: Any, url: str, headers: Any = None) -> Any:
        attempted.append(url)
        return original(self, url, headers)

    monkeypatch.setattr(URLFetcher, "fetch", spy)
    hostile = "<img src='https://example.com/x.png'> file:///etc/passwd <style>@import url(http://e.test/a.css)</style>"
    resume = full_resume().model_copy(update={"summary": hostile})
    text = flat(text_of(_pdf(resume)))
    assert "<img src='https://example.com/x.png'>" in text and "file:///etc/passwd" in text
    assert all(url.startswith("file:") for url in attempted)  # fonts only, nothing from the text


def test_ac10_the_font_check_fails_when_a_system_font_is_embedded_instead_of_inter() -> None:
    """The negative case: the bug that once shipped DejaVu must not pass AC10 or the smoke check."""
    from weasyprint import HTML

    fallback = HTML(string="<p>Hello world, no @font-face here</p>").write_pdf()
    assert fallback is not None
    fonts = inter_fonts(reader(fallback))
    assert fonts and not any(fonts.values()), fonts


def test_ac10_a_stylesheet_loaded_without_the_shared_font_configuration_is_caught() -> None:
    """The fifth pitfall: `@font-face` is ignored unless the same FontConfiguration goes to both
    `CSS(...)` and `write_pdf(...)`; the PDF then silently falls back to a system font."""
    from weasyprint import CSS, HTML

    sheet = CSS(filename=str(PACKAGE_DIR / "modern.css"))  # no font_config: the bug
    document = HTML(string="<body><p>Hello</p></body>", base_url=f"{PACKAGE_DIR.as_uri()}/")
    broken = document.write_pdf(stylesheets=[sheet])
    assert broken is not None
    assert not all(inter_fonts(reader(broken)).values())
    assert all(inter_fonts(reader(_pdf())).values())  # the real renderer is not affected
