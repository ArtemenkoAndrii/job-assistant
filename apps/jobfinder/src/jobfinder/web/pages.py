"""Shared page rendering: the template environment, the navigation and `page()`."""

from pathlib import Path

from fastapi import Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates

from jobfinder.web import localtime

WEB_DIR = Path(__file__).parent
TEMPLATES = Jinja2Templates(directory=WEB_DIR / "templates")
TEMPLATES.env.filters["madrid_day"] = localtime.day

NAV = (
    ("profiles", "Profiles", "/profiles"),
    ("runs", "Runs", "/runs"),
    ("settings", "Settings", "/settings"),
)


def page(
    request: Request,
    template: str,
    current: str,
    extra: dict[str, object] | None = None,
    status_code: int = 200,
) -> HTMLResponse:
    context = {"nav": NAV, "current": current, **(extra or {})}
    return TEMPLATES.TemplateResponse(request, template, context, status_code=status_code)
