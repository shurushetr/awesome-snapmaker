"""Unit and security tests for `.github/scripts/on_pr_merged.py`."""

from __future__ import annotations

import subprocess
from pathlib import Path
from unittest.mock import patch

import pytest

import on_pr_merged


def test_handle_merged_pr_posts_bilingual_comment_and_closes(mini_repo: Path):
    pr_body = "Latest additions:\n\nCloses #95\ncloses #96\nCloses #95\n"

    def fake_labels(issue_num):
        return ["lang:de", "new-submission"] if issue_num == "95" else ["lang:en"]

    with (
        patch.object(on_pr_merged, "gh_issue_view_labels", side_effect=fake_labels),
        patch.object(on_pr_merged, "gh_issue_comment") as mock_comment,
        patch.object(on_pr_merged, "gh_issue_close") as mock_close,
    ):
        closed = on_pr_merged.handle_merged_pr(pr_body, locales_dir=mini_repo / "locales")
        assert closed == [95, 96]
        assert mock_comment.call_count == 2
        assert "In das Verzeichnis aufgenommen!" in mock_comment.call_args_list[0][0][1]
        assert "---" not in mock_comment.call_args_list[1][0][1]
        mock_close.assert_any_call("95")
        mock_close.assert_any_call("96")


def test_get_translation_blocks_path_traversal(mini_repo: Path):
    msg = on_pr_merged.get_translation(
        "../../data",
        "bot_merged",
        locales_dir=mini_repo / "locales",
    )
    assert msg == "Merged into the directory!"


def test_handle_merged_pr_fails_closed_on_gh_error(mini_repo: Path):
    err = subprocess.CalledProcessError(1, ["gh"], stderr="API failure")
    with (
        patch.object(on_pr_merged, "gh_issue_view_labels", return_value=["lang:en"]),
        patch.object(on_pr_merged, "gh_issue_comment", side_effect=err),
    ):
        with pytest.raises(subprocess.CalledProcessError):
            on_pr_merged.handle_merged_pr("Closes #95", locales_dir=mini_repo / "locales")
