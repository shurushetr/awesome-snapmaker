"""Unit and negative security tests for `.github/scripts/gh_utils.py`."""

from __future__ import annotations

import subprocess
from unittest.mock import MagicMock, patch

import pytest

import gh_utils


def test_validate_issue_number_accepts_positive_ints():
    assert gh_utils.validate_issue_number(95) == "95"
    assert gh_utils.validate_issue_number("123") == "123"


@pytest.mark.parametrize("bad", ["0", "-1", "--help", "12; rm -rf /", "", "abc", True, False])
def test_validate_issue_number_rejects_malicious_inputs(bad):
    with pytest.raises(ValueError):
        gh_utils.validate_issue_number(bad)


def test_run_gh_rejects_disallowed_subcommands():
    with pytest.raises(ValueError, match="Disallowed gh subcommand"):
        gh_utils.run_gh(["repo", "delete", "foo/bar"])
    with pytest.raises(ValueError, match="Disallowed gh subcommand"):
        gh_utils.run_gh(["api", "/user"])


def test_run_gh_fails_closed_when_binary_missing():
    with patch.object(gh_utils.shutil, "which", return_value=None):
        with pytest.raises(FileNotFoundError, match="gh"):
            gh_utils.run_gh(["issue", "list"])


def test_run_gh_enforces_check_true_and_shell_false():
    fake_proc = MagicMock(stdout='[{"number": 95}]')
    with (
        patch.object(gh_utils.shutil, "which", return_value="/usr/bin/gh"),
        patch.object(gh_utils.subprocess, "run", return_value=fake_proc) as mock_run,
    ):
        out = gh_utils.run_gh(["issue", "list", "--state", "open"])
        assert out == '[{"number": 95}]'
        mock_run.assert_called_once()
        args, kwargs = mock_run.call_args
        assert args[0] == ["/usr/bin/gh", "issue", "list", "--state", "open"]
        assert kwargs["check"] is True
        assert kwargs["shell"] is False


def test_run_gh_propagates_subprocess_error():
    err = subprocess.CalledProcessError(1, ["gh"], stderr="forbidden")
    with (
        patch.object(gh_utils.shutil, "which", return_value="/usr/bin/gh"),
        patch.object(gh_utils.subprocess, "run", side_effect=err),
    ):
        with pytest.raises(subprocess.CalledProcessError):
            gh_utils.gh_issue_close(95)


def test_edit_labels_rejects_flag_like_label():
    with pytest.raises(ValueError, match="Invalid GitHub label"):
        gh_utils.gh_issue_edit_labels(95, add_labels=["--repo=evil/repo"])
