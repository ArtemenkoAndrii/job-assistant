"""Check of the notification email typed in Settings (spec #26, R9, AC47).

Deliberately simple: the address is not verified (out of scope), only refused when it cannot work.
"""

MAX_LENGTH = 254


def validate_email(value: str) -> str:
    """The address, trimmed; `ValueError("empty" | "too_long" | "invalid")` otherwise."""
    address = value.strip()
    if not address:
        raise ValueError("empty")
    if len(address) > MAX_LENGTH:
        raise ValueError("too_long")
    if any(ch.isspace() or ord(ch) < 32 or ord(ch) == 127 for ch in address):
        raise ValueError("invalid")
    local, at, domain = address.partition("@")
    if not at or not local or "@" in domain:
        raise ValueError("invalid")
    labels = domain.split(".")
    if len(labels) < 2 or any(not label for label in labels):
        raise ValueError("invalid")
    return address
