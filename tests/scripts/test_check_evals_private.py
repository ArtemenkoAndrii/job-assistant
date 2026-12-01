"""Tests for scripts/check_evals_private.py: nothing under evals/private may be tracked."""
import pathlib
import subprocess
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

import check_evals_private  # noqa: E402


def git(root, *args):
    subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True)


class CheckEvalsPrivate(unittest.TestCase):
    def repo(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = pathlib.Path(tmp.name)
        git(root, "init", "-q")
        return root

    def write(self, root, rel):
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("{}", encoding="utf-8")

    def test_untracked_private_files_pass(self):
        root = self.repo()
        self.write(root, "evals/private/01.json")
        self.write(root, "evals/synthetic/a.json")
        git(root, "add", "evals/synthetic")
        self.assertEqual(check_evals_private.tracked(root), [])

    def test_tracked_private_file_fails(self):
        root = self.repo()
        self.write(root, "evals/private/01.json")
        git(root, "add", "-f", "evals/private/01.json")
        self.assertEqual(check_evals_private.tracked(root), ["evals/private/01.json"])


if __name__ == "__main__":
    unittest.main()
