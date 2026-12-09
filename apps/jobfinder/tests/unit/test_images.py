"""Image settings that cannot be seen from Python code (spec #26 plan: carried items, F8)."""

import re
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]


def test_the_runtime_image_silences_the_pydantic_ai_banner() -> None:
    dockerfile = (ROOT / "apps/jobfinder/Dockerfile").read_text()
    runtime = dockerfile.split("FROM python:3.14.6-slim\n", 1)[1]
    assert re.search(r"^ENV .*\bPYDANTIC_AI_NO_BANNER=1\b", runtime, re.MULTILINE)


def test_the_dev_image_and_the_lock_file_pin_the_same_playwright() -> None:
    dockerfile = (ROOT / ".devcontainer/Dockerfile").read_text()
    match = re.search(r"^ARG PLAYWRIGHT_VERSION=(\S+)$", dockerfile, re.MULTILINE)
    assert match, "the dev container must pin PLAYWRIGHT_VERSION"
    assert "playwright install --with-deps chromium" in dockerfile
    lock = tomllib.loads((ROOT / "apps/jobfinder/uv.lock").read_text())
    locked = {p["name"]: p["version"] for p in lock["package"]}["playwright"]
    assert match.group(1) == locked, "bump both together, then rebuild the dev container"


WEASYPRINT_LIBRARIES = ("libpango-1.0-0", "libpangoft2-1.0-0", "libharfbuzz-subset0")


def test_the_runtime_image_has_the_same_weasyprint_libraries_as_the_dev_container() -> None:
    runtime = (
        (ROOT / "apps/jobfinder/Dockerfile").read_text().split("FROM python:3.14.6-slim\n", 1)[1]
    )
    dev = (ROOT / ".devcontainer/Dockerfile").read_text()
    for library in WEASYPRINT_LIBRARIES:
        assert library in runtime, f"the runtime image lacks {library}"
        assert library in dev
    install = next(line for line in runtime.splitlines() if "apt-get install" in line)
    assert "--no-install-recommends" in install
    assert "rm -rf /var/lib/apt/lists/*" in runtime
    assert runtime.index("apt-get install") < runtime.index("USER app")


def test_the_pdf_smoke_check_passes() -> None:
    from jobfinder.pdf.smoke import main

    assert main() == 0
