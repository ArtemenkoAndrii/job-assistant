"""Canonical technology names after extraction (spec #27, labelling rule 8).

The model is asked for canonical names, but a few spellings keep coming back. This small table
maps them to the canonical name so that stacks compare equal. A name not in the table is kept as
it is. Matching ignores case.
"""

ALIASES: dict[str, str] = {
    "golang": "Go",
    "apache kafka": "Kafka",
    "datadog": "Datadog",
    "mongo": "MongoDB",
    "postgres": "PostgreSQL",
    "k8s": "Kubernetes",
}


def canonical_name(name: str) -> str:
    return ALIASES.get(" ".join(name.casefold().split()), name)


def canonical_stack(groups: list[list[str]]) -> list[list[str]]:
    """Every name in canonical form; a name repeated inside one group is kept once."""
    return [list(dict.fromkeys(canonical_name(name) for name in group)) for group in groups]
