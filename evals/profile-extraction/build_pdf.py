#!/usr/bin/env python3
"""Builds a one-page PDF with a text layer from a plain-text file (stdlib only, deterministic).

    python3 build_pdf.py requirements/03-pdf.source.txt requirements/03-pdf.pdf

The eval needs a PDF requirements file, and a hand-built one keeps the binary reproducible: the
committed `.pdf` must equal this script's output for its `.source.txt` (a test checks it).
"""

import sys
from pathlib import Path

LEADING = 16
MARGIN = 40


def build(text: str) -> bytes:
    lines = text.rstrip("\n").split("\n")
    height = MARGIN * 2 + LEADING * len(lines)
    body = [f"BT /F1 11 Tf {LEADING} TL {MARGIN} {height - MARGIN} Td"]
    for line in lines:
        escaped = line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        body.append(f"({escaped}) Tj T*")
    body.append("ET")
    stream = "\n".join(body).encode("latin-1")
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 {height}] /Contents 4 0 R "
        "/Resources << /Font << /F1 5 0 R >> >> >>".encode(),
        b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets: list[int] = []
    for number, obj in enumerate(objects, start=1):
        offsets.append(len(out))
        out += f"{number} 0 obj\n".encode() + obj + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    for offset in offsets:
        out += f"{offset:010d} 00000 n \n".encode()
    out += (
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n"
    ).encode()
    return bytes(out)


if __name__ == "__main__":
    source, target = Path(sys.argv[1]), Path(sys.argv[2])
    target.write_bytes(build(source.read_text(encoding="utf-8")))
