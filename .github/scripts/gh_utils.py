"""Audited GitHub CLI (`gh`) subprocess wrapper.

Centralizes all `gh` CLI invocations behind strict executable resolution
(`shutil.which`), subcommand allow-listing, positive-integer issue ID checks,
`shell=False`, `check=True`, and explicit timeouts.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from collections.abc import Sequence

ALLOWED_SUBCOMMANDS: frozenset[tuple[str, str]] = frozenset(
    {
        ("issue", "list"),
        ("issue", "view"),
        ("issue", "comment"),
        ("issue", "edit"),
        ("issue", "close"),
    }
)

_ISSUE_NUM_RE = re.compile(r"^[1-9][0-9]*$")
_LABEL_RE = re.compile(r"^[A-Za-z0-9:._ -]{1,50}$")


def validate_issue_number(issue_num: int | str) -> str:
    """Validate and return a canonical positive integer issue number string."""
    if isinstance(issue_num, bool):
        raise ValueError(f"Invalid issue number: {issue_num!r}")
    raw = str(issue_num).strip()
    if not _ISSUE_NUM_RE.fullmatch(raw):
        raise ValueError(f"Invalid issue number: {issue_num!r}")
    return raw


def _validate_label(label: str) -> str:
    cleaned = label.strip()
    if not cleaned or cleaned.startswith("-") or not _LABEL_RE.fullmatch(cleaned):
        raise ValueError(f"Invalid GitHub label: {label!r}")
    return cleaned


def run_gh(args: Sequence[str], *, timeout: int = 60) -> str:
    """Execute an allow-listed `gh` subcommand with `check=True` and `shell=False`."""
    argv = list(args)
    if len(argv) < 2 or (argv[0], argv[1]) not in ALLOWED_SUBCOMMANDS:
        raise ValueError(f"Disallowed gh subcommand: {argv[:2]!r}")

    gh_bin = shutil.which("gh")
    if not gh_bin:
        raise FileNotFoundError("GitHub CLI ('gh') executable not found in PATH")

    result = subprocess.run(
        [gh_bin, *argv],
        capture_output=True,
        text=True,
        check=True,
        shell=False,
        timeout=timeout,
    )
    return result.stdout.strip()


def gh_issue_list(
    *,
    state: str = "open",
    labels: Sequence[str] = (),
    json_fields: Sequence[str] = ("number", "title", "body"),
    limit: int = 100,
) -> list[dict]:
    """List GitHub issues as parsed JSON objects."""
    if state not in ("open", "closed", "all"):
        raise ValueError(f"Invalid issue state: {state!r}")
    if not isinstance(limit, int) or isinstance(limit, bool) or limit < 1 or limit > 1000:
        raise ValueError(f"Invalid issue list limit: {limit!r}")

    cmd = ["issue", "list", "--state", state, "--limit", str(limit)]
    for label in labels:
        cmd.extend(["--label", _validate_label(label)])
    cmd.extend(["--json", ",".join(json_fields)])

    raw = run_gh(cmd)
    if not raw:
        return []
    parsed = json.loads(raw)
    if not isinstance(parsed, list):
        raise ValueError("Unexpected non-list JSON response from gh issue list")
    return parsed


def gh_issue_view_labels(issue_num: int | str) -> list[str]:
    """Return label names currently applied to a GitHub issue."""
    num = validate_issue_number(issue_num)
    raw = run_gh(["issue", "view", num, "--json", "labels"])
    parsed = json.loads(raw or "{}")
    labels = parsed.get("labels", [])
    if not isinstance(labels, list):
        return []
    return [str(lbl.get("name", "")) for lbl in labels if isinstance(lbl, dict) and lbl.get("name")]


def gh_issue_comment(issue_num: int | str, body: str) -> None:
    """Post a comment on a GitHub issue."""
    num = validate_issue_number(issue_num)
    run_gh(["issue", "comment", num, "--body", body])


def gh_issue_edit_labels(
    issue_num: int | str,
    *,
    add_labels: Sequence[str] = (),
    remove_labels: Sequence[str] = (),
) -> None:
    """Add and/or remove labels on a GitHub issue."""
    num = validate_issue_number(issue_num)
    cmd = ["issue", "edit", num]
    for label in add_labels:
        cmd.extend(["--add-label", _validate_label(label)])
    for label in remove_labels:
        cmd.extend(["--remove-label", _validate_label(label)])
    if len(cmd) == 3:
        return
    run_gh(cmd)


def gh_issue_close(issue_num: int | str) -> None:
    """Close a GitHub issue."""
    num = validate_issue_number(issue_num)
    run_gh(["issue", "close", num])
