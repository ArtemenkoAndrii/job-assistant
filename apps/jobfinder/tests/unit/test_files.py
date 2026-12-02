"""Upload rules and text reading (spec #26, AC1-AC5)."""

import io

import pytest
from pypdf import PdfWriter

from jobfinder.domain.files import (
    MAX_BYTES,
    MAX_CHARS,
    MAX_PDF_PAGES,
    Reason,
    UploadRejected,
    read_upload,
)


def blank_pdf() -> bytes:
    writer = PdfWriter()
    writer.add_blank_page(width=200, height=200)
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def text_pdf(text: str) -> bytes:
    """A one-page PDF with a text layer, built by hand (the eval builder does the same)."""
    escaped = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    stream = f"BT /F1 12 Tf 20 100 Td ({escaped}) Tj ET".encode()
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 300 200] /Contents 4 0 R "
        b"/Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets: list[int] = []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += f"{number} 0 obj\n".encode() + body + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    for offset in offsets:
        out += f"{offset:010d} 00000 n \n".encode()
    out += (
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    )
    return bytes(out)


def reason_of(filename: str, data: bytes) -> Reason:
    with pytest.raises(UploadRejected) as info:
        read_upload(filename, data)
    return info.value.reason


def test_ac1_unsupported_extension() -> None:
    assert reason_of("resume.docx", b"text") == Reason.UNSUPPORTED_FORMAT
    assert reason_of("resume", b"text") == Reason.UNSUPPORTED_FORMAT
    assert reason_of("resume.txt.exe", b"text") == Reason.UNSUPPORTED_FORMAT


def test_ac2_content_must_match_the_format() -> None:
    assert reason_of("resume.pdf", b"just text, not a pdf") == Reason.CONTENT_MISMATCH
    assert reason_of("resume.txt", b"\xff\xfe\x00bad") == Reason.CONTENT_MISMATCH
    assert reason_of("resume.md", b"\x80\x81") == Reason.CONTENT_MISMATCH
    assert reason_of("resume.pdf", b"%PDF-1.4 damaged") == Reason.UNREADABLE


def test_ac3_empty_and_scanned_files() -> None:
    assert reason_of("resume.txt", b"") == Reason.EMPTY
    assert reason_of("resume.md", b"  \n\t ") == Reason.EMPTY
    assert reason_of("resume.pdf", blank_pdf()) == Reason.NO_TEXT


def test_ac4_size_limit_is_five_megabytes() -> None:
    assert reason_of("resume.txt", b"a" * (MAX_BYTES + 1)) == Reason.TOO_LARGE


def test_ac5_text_longer_than_the_limit() -> None:
    assert reason_of("resume.txt", b"a" * (MAX_CHARS + 1)) == Reason.TOO_LONG
    assert len(read_upload("resume.txt", b"a" * MAX_CHARS)) == MAX_CHARS


def test_accepted_files_give_their_text() -> None:
    assert read_upload("Resume.TXT", b"\xef\xbb\xbfAlex Example\n") == "Alex Example"
    assert read_upload("notes.md", "# Zażółć".encode()) == "# Zażółć"
    assert "Hello Example" in read_upload("resume.pdf", text_pdf("Hello Example"))


def test_a_rejection_never_carries_content() -> None:
    with pytest.raises(UploadRejected) as info:
        read_upload("resume.txt", b"secret-looking text \xff")
    assert "secret" not in str(info.value)


def pdf_pages(count: int, text: str = "Hello Example") -> bytes:
    writer = PdfWriter()
    for _ in range(count):
        writer.add_blank_page(width=200, height=200)
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def test_a_pdf_with_too_many_pages_is_too_long_before_its_text_is_read() -> None:
    assert reason_of("resume.pdf", pdf_pages(MAX_PDF_PAGES + 1)) == Reason.TOO_LONG
    assert reason_of("resume.pdf", pdf_pages(MAX_PDF_PAGES)) == Reason.NO_TEXT  # within the cap
