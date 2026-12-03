"""Company and title keys (spec #27: AC12 and the deduplication of AC27)."""

import pytest

from jobfinder.domain.filters import company_excluded
from jobfinder.domain.keys import company_key, title_key


@pytest.mark.parametrize(
    "name", ["Contoso Inc.", "CONTOSO", "Contoso, Ltd", "contoso", "Contoso Ltd.", "Contoso LLC"]
)
def test_ac12_legal_forms_case_and_punctuation_are_ignored(name: str) -> None:
    assert company_key(name) == "contoso"


@pytest.mark.parametrize("name", ["Contoso Labs", "Contosoft", "Contoso Group", "Conto so"])
def test_ac12_other_names_are_not_equal(name: str) -> None:
    assert company_key(name) != "contoso"


def test_company_key_handles_accents_dots_and_a_name_that_is_only_a_legal_form() -> None:
    assert company_key("Muestra Sistemas S.A.") == "muestra sistemas"
    assert company_key("Ejemplo Digital, S.L.") == "ejemplo digital"
    assert company_key("Café Münch GmbH") == "cafe munch"
    assert company_key("Co") == "co"


def test_ac12_excluded_company_is_equality_not_substring() -> None:
    excluded = ["Contoso"]
    for name in ("Contoso Inc.", "CONTOSO", "Contoso, Ltd"):
        assert company_excluded(name, excluded)
    for name in ("Contoso Labs", "Contosoft", ""):
        assert not company_excluded(name, excluded)
    assert not company_excluded("Anything", [])


def test_title_key_joins_company_and_title_without_case_or_punctuation() -> None:
    assert title_key("Acme Inc.", "Senior Engineer (m/f/d)") == title_key(
        "ACME", "senior engineer m f d"
    )
    assert title_key("Acme", "Senior Engineer") != title_key("Acme", "Staff Engineer")
    assert title_key("Acme", "Engineer") != title_key("Other", "Engineer")
