"""Settings page: the notification email (spec #26, R9; AC45-AC47), above the system checks card."""

from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from jobfinder.domain.email_address import validate_email
from jobfinder.web.checks import checks_context
from jobfinder.web.pages import page

router = APIRouter()

EMAIL_ERRORS = {
    "empty": "Enter an email address.",
    "too_long": "The address is too long (at most 254 characters).",
    "invalid": "Enter an address like name@example.com.",
}


def _settings_page(
    request: Request, email: str, error: str | None = None, saved: bool = False
) -> HTMLResponse:
    context: dict[str, object] = {
        **checks_context(request.app.state.runs),
        "email": email,
        "email_error": error,
        "saved": saved,
    }
    return page(request, "settings.html", "settings", context, status_code=400 if error else 200)


@router.get("/settings", response_class=HTMLResponse)
def settings_page(request: Request, saved: int = 0) -> HTMLResponse:
    email = request.app.state.settings_repo.notification_email() or ""
    return _settings_page(request, email, saved=bool(saved))


@router.post("/settings/email")
def save_email(request: Request, email: str = Form("")) -> Response:
    try:
        address = validate_email(email)
    except ValueError as exc:
        return _settings_page(request, email, EMAIL_ERRORS[str(exc)])
    request.app.state.settings_repo.set_notification_email(address)
    return RedirectResponse("/settings?saved=1", status_code=303)
