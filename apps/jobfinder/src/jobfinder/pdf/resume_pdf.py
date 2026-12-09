"""Render a stored tailored resume as a PDF through the Modern template (spec #30, R2-R7, R10).

The PDF is made on each download from `StoredResume` and never stored. Everything in it comes from
the stored resume: the header contacts are inserted by code from `StoredResume.contacts` (never
by the model) and no note, mark or reviewer text is added. `weasyprint` is imported on the first
call so the web service's start-up is not slowed (ADR-0005).

The pitfalls found with the proof of concept are handled here and in `modern.css`: no
letter-spacing on headings, `nowrap` contacts, the stylesheet loaded as a file (not through
Jinja2) and `base_url` set so the font files load.
"""

from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit
from urllib.request import url2pathname

from jinja2 import Environment, FileSystemLoader, select_autoescape

from jobfinder.domain.resumes import ContactItem, ContactKind, StoredResume, normalize_text

PACKAGE_DIR = Path(__file__).resolve().parent
LABELS = {
    "summary": "Summary",
    "skills": "Skills",
    "experience": "Experience",
    "education": "Education",
}  # always English, whatever the resume's language (intent decision 1, NFR-U5)
LANG = "en"

_env = Environment(
    loader=FileSystemLoader(PACKAGE_DIR),
    autoescape=select_autoescape(["html", "j2"], default_for_string=True, default=True),
)


@dataclass(frozen=True)
class Contact:
    text: str
    href: str | None


def build_contacts(items: list[ContactItem]) -> list[Contact]:
    """Verbatim text, in stored order; an email gets `mailto:`, a URL its own address, a phone
    no link."""
    contacts: list[Contact] = []
    for item in items:
        href: str | None = None
        if item.kind == ContactKind.EMAIL:
            href = f"mailto:{item.text}"
        elif item.kind == ContactKind.URL:
            lower = item.text.lower()
            href = (
                item.text if lower.startswith(("http://", "https://")) else f"https://{item.text}"
            )
        contacts.append(Contact(item.text, href))
    return contacts


def build_skills(stored: StoredResume) -> list[dict[str, Any]]:
    """The stored groups in order, empty ones dropped; an added skill that no group lists is
    appended as one unlabelled group. Nothing marks which skills were added (R4)."""
    resume = stored.resume
    if resume is None:
        raise ValueError("no resume to render")
    groups: list[dict[str, Any]] = [
        {"label": g.label, "items": list(g.items)} for g in resume.skills if g.items
    ]
    listed = {normalize_text(item) for g in groups for item in g["items"]}
    missing = [
        a.skill for a in resume.added_skills if a.skill and normalize_text(a.skill) not in listed
    ]
    if missing:
        groups.append({"label": "", "items": missing})
    return groups


def _inside_package(url: str) -> bool:
    """Whether a `file:` URL names a file inside this package, judged on the path the file system
    will see: urllib decodes `%2e%2e` and `%2F` after any check of the raw text, so the check
    decodes first, refuses another host, a query or a fragment, and resolves the result."""
    try:
        parts = urlsplit(url)
        if parts.scheme.lower() != "file" or parts.query or parts.fragment:
            return False
        if parts.netloc not in ("", "localhost"):
            return False
        return Path(url2pathname(parts.path)).resolve().is_relative_to(PACKAGE_DIR)
    except ValueError, OSError:  # a NUL byte, an unreadable path
        return False


class _PackageFetcher:
    """Only files inside this package may be read: a stored string can never make the server
    fetch an address (spec #30, security)."""

    def __new__(cls) -> Any:
        from weasyprint.urls import URLFetcher

        class Fetcher(URLFetcher):  # type: ignore[misc]
            def fetch(self, url: str, headers: Any = None) -> Any:
                if not _inside_package(url):
                    raise ValueError("only package files may be read")
                return super().fetch(url, headers)

        return Fetcher(allowed_protocols={"file"})


def render_resume_pdf(stored: StoredResume) -> bytes:
    resume = stored.resume
    if resume is None:
        raise ValueError("no resume to render")
    from weasyprint import CSS, HTML
    from weasyprint.text.fonts import FontConfiguration

    html = _env.get_template("resume.html.j2").render(
        lang=LANG,
        labels=LABELS,
        r=resume,
        skills=build_skills(stored),
        contacts=build_contacts(stored.contacts),
    )
    fetcher = _PackageFetcher()
    base = f"{PACKAGE_DIR.as_uri()}/"
    document = HTML(string=html, base_url=base, url_fetcher=fetcher)
    fonts = (
        FontConfiguration()
    )  # the same one for the stylesheet and the PDF, or @font-face is ignored
    sheet = CSS(filename=str(PACKAGE_DIR / "modern.css"), url_fetcher=fetcher, font_config=fonts)
    data = document.write_pdf(stylesheets=[sheet], font_config=fonts)
    if data is None:
        raise RuntimeError("the renderer returned no bytes")
    return data
