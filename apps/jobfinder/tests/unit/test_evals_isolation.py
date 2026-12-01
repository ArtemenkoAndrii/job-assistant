"""`jobfinder.evals` is test infrastructure: production packages must not import it (#24)."""

import ast
from pathlib import Path

SRC = Path(__file__).resolve().parents[2] / "src" / "jobfinder"
PRODUCTION = [p for p in SRC.iterdir() if p.is_dir() and p.name not in {"evals", "__pycache__"}]


def imported_modules(path: Path) -> set[str]:
    found: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            found.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            module = node.module or ""
            found.add(module)
            found.update(f"{module}.{alias.name}" for alias in node.names)
    return found


def test_production_code_does_not_import_evals() -> None:
    files = [f for package in PRODUCTION for f in package.rglob("*.py")]
    files += [f for f in SRC.glob("*.py")]
    assert files  # the walk found the code it is meant to check
    offenders = sorted(
        str(f.relative_to(SRC))
        for f in files
        if any(
            m == "jobfinder.evals" or m.startswith("jobfinder.evals.") for m in imported_modules(f)
        )
    )
    assert offenders == []
    assert {p.name for p in PRODUCTION} >= {"web", "worker"}


def test_evals_package_exists() -> None:
    assert (SRC / "evals" / "replay.py").is_file()
