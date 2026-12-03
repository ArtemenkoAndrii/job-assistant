"""Canonical technology names (spec #27, labelling rule 8)."""

import pytest

from jobfinder.domain.technologies import canonical_name, canonical_stack


@pytest.mark.parametrize(
    ("raw", "canonical"),
    [
        ("Golang", "Go"),
        ("golang", "Go"),
        ("Apache Kafka", "Kafka"),
        ("DataDog", "Datadog"),
        ("Mongo", "MongoDB"),
        ("Postgres", "PostgreSQL"),
        ("K8s", "Kubernetes"),
        ("  apache   KAFKA ", "Kafka"),
    ],
)
def test_aliases_map_to_the_canonical_name(raw: str, canonical: str) -> None:
    assert canonical_name(raw) == canonical


def test_other_names_are_kept_as_they_are() -> None:
    for name in ("Python", "Node.js", "Spring Boot", "Postgres Pro"):
        assert canonical_name(name) == name


def test_a_stack_is_canonicalised_per_group_and_duplicates_collapse() -> None:
    assert canonical_stack([["Golang", "Go"], ["Postgres"], ["Python"]]) == [
        ["Go"],
        ["PostgreSQL"],
        ["Python"],
    ]
    assert canonical_stack([]) == []


def test_a_slash_splits_into_alternatives_of_the_same_group() -> None:
    assert canonical_stack([["AWS/GCP"], ["Golang / Rust", "Python"]]) == [
        ["AWS", "GCP"],
        ["Go", "Rust", "Python"],
    ]
    assert canonical_stack([["Postgres/PostgreSQL"]]) == [["PostgreSQL"]]


def test_a_slash_that_is_one_name_is_kept() -> None:
    assert canonical_stack([["CI/CD"], ["TCP/IP"], ["PL/SQL"]]) == [
        ["CI/CD"],
        ["TCP/IP"],
        ["PL/SQL"],
    ]
