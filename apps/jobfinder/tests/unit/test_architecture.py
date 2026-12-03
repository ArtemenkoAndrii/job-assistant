"""Boundaries of the code (spec #27: AC51)."""

import ast
from pathlib import Path

SRC = Path(__file__).resolve().parents[2] / "src" / "jobfinder"


def _files(*packages: str) -> list[Path]:
    return [f for package in packages for f in (SRC / package).rglob("*.py")]


def test_ac51_pipeline_and_worker_call_mcp_only_through_the_browser_gateway() -> None:
    files = _files("pipeline", "worker")
    assert any(f.name == "search_run.py" for f in files)
    for file in files:
        tree = ast.parse(file.read_text(encoding="utf-8"))
        calls = [
            n
            for n in ast.walk(tree)
            if isinstance(n, ast.Call)
            and isinstance(n.func, ast.Attribute)
            and n.func.attr == "call_tool"
        ]
        assert calls == [], f"{file.name} calls an MCP tool directly"
        if file.parent.name == "pipeline":
            imports: set[str] = set()
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    imports.update(alias.name for alias in node.names)
                elif isinstance(node, ast.ImportFrom):
                    imports.add(node.module or "")
            assert "jobfinder.browser.mcp_session" not in imports


def test_ac51_web_and_worker_do_not_import_evals() -> None:
    for file in _files("web", "worker", "pipeline"):
        text = file.read_text(encoding="utf-8")
        assert "jobfinder.evals" not in text, file.name
