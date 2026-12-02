"""The eval dataset loader on evals/synthetic (always) and evals/private (when it exists).

Messages and assertions print counts and ids only, never page text or label values (NFR-P7).
"""

import json
from pathlib import Path
from typing import Any

import jsonschema
import pytest

from jobfinder.evals.dataset import (
    DatasetError,
    SearchRecord,
    VacancyRecord,
    load_dataset,
    stop_reason,
)

REPO = Path(__file__).resolve().parents[4]
SYNTHETIC = REPO / "evals" / "synthetic"
PRIVATE = REPO / "evals" / "private"


def test_synthetic_dataset_loads() -> None:
    data = load_dataset(SYNTHETIC)
    kinds = [r.kind for r in data.records]
    assert kinds.count("vacancy") == 2
    assert kinds.count("search") == 2
    assert len(data.stop_pages) == 13
    assert len(data.cassettes) == 15
    assert all(case.page.board == case.record.expected.board for case in data.cases)


def test_synthetic_files_follow_the_json_schemas() -> None:
    schemas = REPO / "evals" / "schema"

    def check(schema_name: str, path: Path) -> None:
        schema = json.loads((schemas / schema_name).read_text(encoding="utf-8"))
        jsonschema.validate(json.loads(path.read_text(encoding="utf-8")), schema)

    check("expected.schema.json", SYNTHETIC / "expected.json")
    for path in (SYNTHETIC / "pages").glob("*.json"):
        check("snapshot.schema.json", path)
    for path in (SYNTHETIC / "cassettes").glob("*.json"):
        check("cassette.schema.json", path)


def test_every_stop_page_names_a_reason() -> None:
    data = load_dataset(SYNTHETIC)
    assert all(stop_reason(name) for name in data.stop_pages)


@pytest.mark.skipif(not PRIVATE.is_dir(), reason="evals/private is absent (owner's machine only)")
def test_private_dataset_loads() -> None:
    data = load_dataset(PRIVATE)
    print(data.summary())  # counts only
    vacancies = [r for r in data.records if isinstance(r, VacancyRecord)]
    assert len(vacancies) >= 30
    assert {r.expected.board for r in vacancies} == {"linkedin", "glassdoor"}


# --- malformed datasets: the loader rejects them without echoing their content ---


def build(tmp_path: Path, mutate: Any = None) -> Path:
    """A copy of the synthetic dataset, changed by `mutate(root)`."""
    root = tmp_path / "ds"
    (root / "pages").mkdir(parents=True)
    (root / "cassettes").mkdir()
    for sub in ("pages", "cassettes"):
        for path in (SYNTHETIC / sub).glob("*.json"):
            (root / sub / path.name).write_bytes(path.read_bytes())
    (root / "expected.json").write_bytes((SYNTHETIC / "expected.json").read_bytes())
    if mutate:
        mutate(root)
    return root


def edit_expected(root: Path, change: Any) -> None:
    path = root / "expected.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    change(data)
    path.write_text(json.dumps(data), encoding="utf-8")


def test_copy_of_synthetic_still_loads(tmp_path: Path) -> None:
    assert load_dataset(build(tmp_path)).records


def test_unknown_schema_version_is_rejected(tmp_path: Path) -> None:
    root = build(tmp_path, lambda r: edit_expected(r, lambda d: d.update(schema_version="9.9")))
    with pytest.raises(DatasetError, match="schema_version"):
        load_dataset(root)


def test_record_without_snapshot_file_is_rejected(tmp_path: Path) -> None:
    def mutate(root: Path) -> None:
        (root / "pages" / "vacancy-linkedin.json").unlink()

    with pytest.raises(DatasetError, match="snapshot file does not exist"):
        load_dataset(build(tmp_path, mutate))


def test_page_without_record_is_rejected(tmp_path: Path) -> None:
    def mutate(root: Path) -> None:
        edit_expected(root, lambda d: d["records"].pop(0))

    with pytest.raises(DatasetError, match="no record"):
        load_dataset(build(tmp_path, mutate))


def test_dedup_group_needs_two_members(tmp_path: Path) -> None:
    def mutate(root: Path) -> None:
        edit_expected(root, lambda d: d["records"][0].update(dedup_group="g1"))

    with pytest.raises(DatasetError, match="at least 2"):
        load_dataset(build(tmp_path, mutate))


def test_unknown_enum_is_rejected_without_echoing_the_value(tmp_path: Path) -> None:
    def mutate(root: Path) -> None:
        edit_expected(root, lambda d: d["records"][0]["expected"].update(work_mode="SECRET-VALUE"))

    with pytest.raises(DatasetError) as info:
        load_dataset(build(tmp_path, mutate))
    assert "SECRET-VALUE" not in str(info.value)
    assert "work_mode" in str(info.value)


def test_n_a_becomes_none(tmp_path: Path) -> None:
    def mutate(root: Path) -> None:
        def change(d: dict[str, Any]) -> None:
            d["records"][0]["expected"]["seniority"] = "n/a"
            d["records"][0]["expected"]["salary"]["currency"] = "N/A"

        edit_expected(root, change)

    first = load_dataset(build(tmp_path, mutate)).records[0]
    assert isinstance(first, VacancyRecord)
    assert first.expected.seniority is None
    assert first.expected.salary.currency is None


def test_page_outside_pages_folder_is_rejected(tmp_path: Path) -> None:
    def mutate(root: Path) -> None:
        (root / "pages" / "vacancy-linkedin.json").rename(root / "vacancy-linkedin.json")

    with pytest.raises(DatasetError, match="outside pages/"):
        load_dataset(build(tmp_path, mutate))


def test_search_item_without_job_link_has_null_job_id(tmp_path: Path) -> None:
    """Rule 21: a LinkedIn card has no job link, so its job_id is null."""

    def mutate(root: Path) -> None:
        def edit(d: dict[str, Any]) -> None:
            search = next(r for r in d["records"] if r.get("kind") == "search")
            search["expected"]["items"][1]["job_id"] = None

        edit_expected(root, edit)

    root = build(tmp_path, mutate)
    searches = [r for r in load_dataset(root).records if isinstance(r, SearchRecord)]
    assert searches[0].expected.items[1].job_id is None
    schema = json.loads((REPO / "evals" / "schema" / "expected.schema.json").read_text("utf-8"))
    jsonschema.validate(json.loads((root / "expected.json").read_text("utf-8")), schema)


def test_rule_values_manager_and_email_are_accepted(tmp_path: Path) -> None:
    """Labeling rules v3: seniority `manager` (rule 11) and channel `email` (rule 14)."""

    def mutate(root: Path) -> None:
        edit_expected(
            root, lambda d: d["records"][0]["expected"].update(seniority="manager", channel="email")
        )

    root = build(tmp_path, mutate)
    first = load_dataset(root).records[0]
    assert isinstance(first, VacancyRecord)
    assert (first.expected.seniority, first.expected.channel) == ("manager", "email")
    schema = json.loads((REPO / "evals" / "schema" / "expected.schema.json").read_text("utf-8"))
    jsonschema.validate(json.loads((root / "expected.json").read_text("utf-8")), schema)


def test_cassette_pointing_at_a_missing_page_is_rejected(tmp_path: Path) -> None:
    def mutate(root: Path) -> None:
        path = root / "cassettes" / "search-linkedin-01.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        data["steps"][0]["page"] = "pages/nope.json"
        path.write_text(json.dumps(data), encoding="utf-8")

    with pytest.raises(DatasetError, match="its page does not exist"):
        load_dataset(build(tmp_path, mutate))


def test_page_text_is_not_echoed_when_a_page_is_invalid(tmp_path: Path) -> None:
    def mutate(root: Path) -> None:
        path = root / "pages" / "vacancy-linkedin.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        data["board"] = "PAGE-TEXT-MARKER"
        path.write_text(json.dumps(data), encoding="utf-8")

    with pytest.raises(DatasetError) as info:
        load_dataset(build(tmp_path, mutate))
    assert "PAGE-TEXT-MARKER" not in str(info.value)
