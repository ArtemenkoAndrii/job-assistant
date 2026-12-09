"""Render one synthetic resume and check the result: `python -m jobfinder.pdf.smoke`.

Run by CI inside the built image under the real limits (spec #30, AC16): it proves the system
libraries and the fonts are in the image, and prints the render time and the peak memory. The
resume is invented; no real person's data is here (NFR-P7). Exit code 1 on any failed check.
"""

import io
import resource
import sys
import time
from datetime import UTC, datetime, timedelta
from typing import Any

import pypdf

from jobfinder.domain.resumes import (
    ContactItem,
    ContactKind,
    EducationEntry,
    ExperienceEntry,
    SkillGroup,
    StoredResume,
    TailoredResume,
)
from jobfinder.pdf.resume_pdf import render_resume_pdf

MAX_BYTES = 2 * 1024 * 1024  # NFR-F4


def inter_fonts(reader: pypdf.PdfReader) -> dict[str, bool]:
    """Each font of the PDF (its name there is the stylesheet's family, `Resume`) and whether its
    embedded program is Inter: the check that the shipped files were used, not a system font."""
    found: dict[str, bool] = {}
    for page in reader.pages:
        resources: Any = page["/Resources"].get_object()
        for font in resources.get("/Font", {}).values():
            font = font.get_object()
            descendants = font.get("/DescendantFonts")
            base = descendants[0].get_object() if descendants else font
            descriptor = base["/FontDescriptor"].get_object()
            program = next((descriptor[k] for k in descriptor if k.startswith("/FontFile")), None)
            data = program.get_object().get_data() if program is not None else b""
            found[str(font.get("/BaseFont", ""))] = b"Inter" in data
    return found


def _sample() -> StoredResume:
    now = datetime.now(UTC)
    resume = TailoredResume(
        name="Alex Sample",
        headline="Backend engineer",
        summary="Builds reliable services. Construye servicios fiables. Строит надёжные сервисы.",
        skills=[SkillGroup(label="Languages", items=["Python", "Go"])],
        experience=[
            ExperienceEntry(
                employer="Acme Travel",
                role="Senior Developer",
                period="2020 - 2024",
                bullets=["Cut the nightly run from three hours to forty minutes"],
            )
        ],
        education=[EducationEntry(institution="State University", qualification="BSc")],
    )
    return StoredResume(
        id="smoke",
        run_id="smoke",
        profile_id="smoke",
        vacancy_id="smoke",
        truthful=True,
        resume=resume,
        contacts=[ContactItem(ContactKind.EMAIL, "alex.sample@example.com")],
        issues=[],
        rounds=0,
        created_at=now,
        expire_at=now + timedelta(days=1),
    )


def main() -> int:
    sample = _sample()
    started = time.monotonic()
    import weasyprint  # noqa: F401  # the first download pays this: the renderer imports it lazily

    import_seconds = time.monotonic() - started
    started = time.monotonic()
    data = render_resume_pdf(sample)  # first render: fonts loaded, caches cold
    first_seconds = time.monotonic() - started
    started = time.monotonic()
    render_resume_pdf(sample)  # second render: what a later download costs
    second_seconds = time.monotonic() - started
    peak_mib = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024  # KiB on Linux
    reader = pypdf.PdfReader(io.BytesIO(data))
    text = " ".join(page.extract_text() for page in reader.pages)
    fonts = inter_fonts(reader)
    problems = []
    if not data.startswith(b"%PDF"):
        problems.append("not a PDF")
    if len(data) > MAX_BYTES:
        problems.append(f"{len(data)} bytes is over 2 MB")
    for needle in ("Alex Sample", "alex.sample@example.com", "EXPERIENCE", "Строит"):
        if needle not in text:
            problems.append(f"text is missing {needle!r}")
    if not fonts or not all(fonts.values()):
        problems.append(f"fonts are not all embedded Inter programs: {fonts}")
    print(
        f"pdf bytes={len(data)} import_seconds={import_seconds:.2f} "
        f"first_render_seconds={first_seconds:.2f} second_render_seconds={second_seconds:.2f} "
        f"peak_rss_mib={peak_mib:.0f}"
    )
    for problem in problems:
        print(f"FAIL: {problem}", file=sys.stderr)
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
