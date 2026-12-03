#!/usr/bin/env python3
"""Shared rule for the guard hooks: only the owner accepts intent, spec and plan.

`docs/changes/<issue>-<slug>/{intent,spec,plan}.md` carry a `| **Status** | ... |` row. Claude
may write Draft (or Done on a plan), but never Accepted, Approved or Rejected: the owner sets
those in the editor and commits them, so the commit records who accepted (issue #96). Hooks
apply only to Claude's tool calls, not to the owner's own edits.
"""
import pathlib
import re

OWNER_STATUSES = ("Accepted", "Approved", "Rejected")
CHANGE_DOC = re.compile(r"(^|/)docs/changes/[^/]+/(intent|spec|plan)\.md$")
STATUS_ROW = re.compile(r"^\|\s*\*\*Status\*\*\s*\|\s*([A-Za-z]+)", re.MULTILINE)
REASON = (
    "only the owner accepts intent, spec and plan (CLAUDE.md, #96). Keep Status: Draft, "
    "tell the owner the document is ready for acceptance, and stop; the owner sets "
    "Accepted or Approved in the editor and commits it."
)


def is_change_doc(path):
    return bool(CHANGE_DOC.search(path.replace("\\", "/")))


def status(text):
    match = STATUS_ROW.search(text or "")
    return match.group(1) if match else None


def becomes_owner_status(before, after):
    """True when the write turns the Status into an owner-only value it did not have."""
    new = status(after)
    return new in OWNER_STATUSES and new != status(before)


def read(path):
    try:
        return pathlib.Path(path).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return ""


def apply_edit(text, old, new, replace_all=False):
    if not old:
        return text
    return text.replace(old, new) if replace_all else text.replace(old, new, 1)


def check_write(tool_input):
    """Reason if a Write/Edit/MultiEdit would set an owner-only Status, else None."""
    path = tool_input.get("file_path") or ""
    if not is_change_doc(path):
        return None
    before = read(path)
    if "content" in tool_input:
        after = tool_input.get("content") or ""
    else:
        after = before
        edits = tool_input.get("edits")
        if edits is None:
            edits = [tool_input]
        for edit in edits:
            after = apply_edit(after, edit.get("old_string") or "", edit.get("new_string") or "",
                               bool(edit.get("replace_all")))
    if becomes_owner_status(before, after):
        return f"{path}: {REASON}"
    return None


BASH_DOC = re.compile(r"docs/changes/\S*?(intent|spec|plan)\.md|\b(intent|spec|plan)\.md\b")
BASH_WORD = re.compile(r"\b(" + "|".join(OWNER_STATUSES) + r")\b")
BASH_WRITES = re.compile(r"\bsed\b[^|;&]*\s-[a-zA-Z]*i|\bperl\b[^|;&]*\s-[a-zA-Z]*i|"
                         r"\btee\b|>\s*\S*\.md\b|\bpython3?\b|\bawk\b")


def check_bash(command):
    """Reason if a shell command looks like it writes an owner-only Status into a change doc."""
    if BASH_DOC.search(command) and BASH_WORD.search(command) and BASH_WRITES.search(command):
        return REASON
    return None
