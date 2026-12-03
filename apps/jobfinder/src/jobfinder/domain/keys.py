"""Keys that tell whether two cards are the same vacancy or the same company (spec #27, R5, R6)."""

import re
import unicodedata

# Legal-form words dropped from the end of a company name.
LEGAL_FORMS = frozenset(
    {"inc", "ltd", "llc", "gmbh", "sl", "sa", "ag", "bv", "plc", "corp", "co", "limited", "srl"}
    | {"spa", "ab", "oy"}
)

_DROPPED = re.compile(r"[.'\u2019`]")
_SEPARATORS = re.compile(r"[^\w]+")


def _fold(text: str) -> str:
    """Accents removed, case folded, punctuation turned into single spaces."""
    plain = unicodedata.normalize("NFKD", text)
    plain = "".join(ch for ch in plain if not unicodedata.combining(ch)).casefold()
    return _SEPARATORS.sub(" ", _DROPPED.sub("", plain)).replace("_", " ").strip()


def company_key(name: str) -> str:
    """ "Contoso, Ltd", "CONTOSO" and "Contoso Inc." give "contoso"; "Contoso Labs" does not."""
    words = _fold(name).split()
    while len(words) > 1 and words[-1] in LEGAL_FORMS:
        words.pop()
    return " ".join(words)


def title_key(company: str, title: str) -> str:
    """Company and title, for a card that has no job id (UC-15)."""
    return f"{company_key(company)}|{' '.join(_fold(title).split())}"
