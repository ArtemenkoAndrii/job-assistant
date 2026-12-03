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


# Names with a slash that are one thing, not alternatives.
_NOT_ALTERNATIVES = frozenset({"ci/cd", "tcp/ip", "pl/sql", "i/o"})


def _alternatives(name: str) -> list[str]:
    """ "A/B" is two alternatives of one group."""
    if "/" not in name or name.casefold() in _NOT_ALTERNATIVES:
        return [name]
    return [part.strip() for part in name.split("/") if part.strip()] or [name]


def canonical_stack(groups: list[list[str]]) -> list[list[str]]:
    """Every name in canonical form; "A/B" becomes two alternatives of the same group; a name
    repeated inside one group is kept once."""
    return [
        list(dict.fromkeys(canonical_name(part) for name in group for part in _alternatives(name)))
        for group in groups
    ]
