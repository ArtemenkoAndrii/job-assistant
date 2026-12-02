"""How extracted fields are shown in the preview (spec #26, AC29, AC30).

Plain text only. Values are escaped by the template; nothing here makes a link.
"""

from dataclasses import dataclass

from jobfinder.domain.profiles import RequirementsFields, ResumeFields, Salary

NOT_FOUND = "Not found"
NOT_MENTIONED = "The file does not mention this."


@dataclass(frozen=True)
class Row:
    label: str
    value: str | None  # None: not found
    warn: bool  # not found, and not the position field


def salary_text(salary: Salary) -> str | None:
    if all(
        v is None for v in (salary.min, salary.max, salary.currency, salary.period, salary.gross)
    ):
        return None
    if salary.min is not None and salary.max is not None:
        amount = f"{salary.min:,} to {salary.max:,}"
    elif salary.min is not None:
        amount = f"from {salary.min:,}"
    elif salary.max is not None:
        amount = f"up to {salary.max:,}"
    else:
        amount = ""
    text = " ".join(part for part in (amount, salary.currency) if part)
    if salary.period is not None:
        text += f" per {salary.period.value}"
    if salary.gross is not None:
        text += ", gross" if salary.gross else ", net"
    return text.strip(" ,") or None


def _words(value: str) -> str:
    return value.replace("_", "-")


def _row(label: str, value: str | None, *, key: bool = False) -> Row:
    return Row(label, value, warn=value is None and not key)


def resume_rows(fields: ResumeFields) -> list[Row]:
    languages = ", ".join(
        f"{lang} ({level})" if level else lang for lang, level in fields.languages.items()
    )
    return [
        _row("Name", fields.name),
        _row("Email", fields.email),
        _row("Phone", fields.phone),
        _row("LinkedIn", fields.linkedin),  # shown as text, never a link (AC35)
        _row("Location", fields.location),
        _row("Languages", languages or None),
    ]


def requirement_rows(fields: RequirementsFields) -> list[Row]:
    stack = "; ".join(" or ".join(group) for group in fields.stack)
    yes_no = {"yes": "Yes", "no": "No"}
    return [
        _row("Positions", ", ".join(fields.positions) or None, key=True),
        _row("Stack", stack or None),
        _row("Seniority", ", ".join(s.value for s in fields.seniority) or None),
        _row("Work mode", ", ".join(_words(m.value) for m in fields.work_mode) or None),
        _row("Salary", salary_text(fields.salary)),
        _row("Locations", ", ".join(fields.locations) or None),
        _row("Excluded companies", ", ".join(fields.excluded_companies) or None),
        _row(
            "Needs visa sponsorship",
            yes_no[fields.needs_visa_sponsorship.value] if fields.needs_visa_sponsorship else None,
        ),
        _row("Notice period", fields.notice_period),
        _row("Relocation", yes_no[fields.relocation.value] if fields.relocation else None),
        _row("Tailoring notes", fields.tailoring_notes),
    ]
