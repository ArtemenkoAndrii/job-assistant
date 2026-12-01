#!/usr/bin/env python3
"""Fails if any file under evals/private/ is tracked by git.

evals/private/ holds real job-board recordings and the owner's labels (#24, NFR-P7). It is
gitignored; this check catches a forced add or a missing ignore rule. It prints paths only.
"""
import pathlib
import subprocess
import sys


def tracked(root):
    out = subprocess.check_output(["git", "-C", str(root), "ls-files", "evals/private"], text=True)
    return [line for line in out.splitlines() if line]


def main():
    root = pathlib.Path(subprocess.check_output(["git", "rev-parse", "--show-toplevel"], text=True).strip())
    files = tracked(root)
    for path in files:
        print(f"{path}: tracked, but evals/private/ must never be committed (NFR-P7)")
    if not files:
        print("evals/private not tracked: ok")
    return 1 if files else 0


if __name__ == "__main__":
    sys.exit(main())
