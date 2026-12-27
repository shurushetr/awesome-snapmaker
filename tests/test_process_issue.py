"""Unit, regression, and race-safety tests for `.github/scripts/process_issue.py`."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch

from ruamel.yaml import YAML

import issue_parser
import process_issue


def test_fetch_approved_issues_unblocks_pending_content_review_and_sets_limit_100():
    sample_issues = [
        {"number": 98, "title": "Issue 98", "body": "", "labels": [{"name": "approved"}, {"name": "pending-content-review"}]},
        {"number": 95, "title": "Issue 95", "body": "", "labels": [{"name": "approved"}, {"name": "new-submission"}]},
        {"number": 99, "title": "Unrelated", "body": "", "labels": [{"name": "approved"}]},
    ]
    with patch.object(process_issue, "gh_issue_list", return_value=sample_issues) as mock_list:
        eligible = process_issue.fetch_approved_issues()
        mock_list.assert_called_once_with(
            state="open",
            labels=["approved"],
            json_fields=("number", "title", "body", "labels"),
            limit=100,
        )
        assert [i["number"] for i in eligible] == [95, 98]


def test_process_issue_preserves_language_strips_tracking_and_defers_finalization(
    mini_repo: Path, tmp_path: Path, monkeypatch
):
    """Regression: preserve `language`, clean `?ref=`, write outside repo, defer label removal."""
    issue_parser.reset_reverse_maps()
    gh_env = tmp_path / "github_env"
    pr_body_file = tmp_path / "runner_temp" / "pr_body.txt"
    processed_json = tmp_path / "runner_temp" / "processed_issues.json"
    monkeypatch.setenv("GITHUB_ENV", str(gh_env))

    approved_issue = {
        "number": 95,
        "title": "[Resource]: Awesome German Calibration Guide",
        "labels": [{"name": "approved"}, {"name": "pending-content-review"}],
        "body": (
            "### Resource Description\nStep-by-step guide.\n\n"
            "### Author Name\nMax\n\n"
            "### Author Link\nhttps://github.com/max?utm_source=test\n\n"
            "### Content Link (Original URL)\nhttps://example.com/guide?id=7&ref=gh-awesome-snapmaker\n\n"
            "### Difficulty Level\nBEGINNER\n\n"
            "### Cost\nFREE\n\n"
            "### Language\nDE\n\n"
            "### Machine Type(s)\n- [x] J1/J1s\n\n"
            "### Machine Tool Type(s)\n- [x] FDM\n\n"
            "### Record Type(s)\n- [x] ARTICLE\n\n"
            "### Official Snapmaker Resource?\nNo\n"
        ),
    }

    with (
        patch.object(process_issue, "fetch_approved_issues", return_value=[approved_issue]),
        patch.object(process_issue, "gh_issue_comment") as mock_comment,
        patch.object(process_issue, "gh_issue_edit_labels") as mock_edit,
    ):
        result = process_issue.process_approved_issues(
            data_file=mini_repo / "data.yml",
            pr_body_path=pr_body_file,
            processed_issues_path=processed_json,
            existing_pr_body="Latest additions:\n\nCloses #90\n",
            base_dir=mini_repo,
        )

        # Must NOT touch labels or comment before PR creation succeeds!
        mock_comment.assert_not_called()
        mock_edit.assert_not_called()

    assert len(result["processed_issues"]) == 1
    assert not (mini_repo / "pr_body.txt").exists()
    assert pr_body_file.is_file()
    pr_text = pr_body_file.read_text(encoding="utf-8")
    assert "Closes #90" in pr_text
    assert "Closes #95" in pr_text

    updated = YAML(typ="safe").load((mini_repo / "data.yml").read_text(encoding="utf-8"))
    assert len(updated["records"]) == 2
    added = updated["records"][1]
    assert added["id"] == "awesome-german-calibration-guide-95"
    assert added["language"] == "DE"
    assert added["original_link"] == "https://example.com/guide?id=7"
    assert added["author_link"] == "https://github.com/max"
    assert "ISSUES_PROCESSED=true" in gh_env.read_text(encoding="utf-8")

    # Now run phase 2 (`--finalize-issues`) as happens strictly after PR succeeds.
    with (
        patch.object(process_issue, "gh_issue_comment") as mock_comment,
        patch.object(process_issue, "gh_issue_edit_labels") as mock_edit,
    ):
        finalized = process_issue.finalize_issues(processed_json)
        assert finalized == [95]
        mock_comment.assert_called_once()
        mock_edit.assert_called_once_with(
            95, remove_labels=["pending-content-review", "approved"]
        )

    payload = json.loads(processed_json.read_text(encoding="utf-8"))
    assert payload["processed_issues"][0]["number"] == 95


def test_process_issue_rejects_disallowed_tags_and_bad_urls(mini_repo: Path, tmp_path: Path):
    issue_parser.reset_reverse_maps()
    bad_issue = {
        "number": 105,
        "title": "Bad Submission",
        "labels": [{"name": "approved"}, {"name": "new-submission"}],
        "body": (
            "### Content Link (Original URL)\njavascript:alert(1)\n\n"
            "### Language\nKLINGON\n\n"
            "### Machine Type(s)\n- [x] FAKE_MACHINE\n"
        ),
    }

    before_text = (mini_repo / "data.yml").read_text(encoding="utf-8")
    with (
        patch.object(process_issue, "fetch_approved_issues", return_value=[bad_issue]),
        patch.object(process_issue, "gh_issue_comment") as mock_comment,
        patch.object(process_issue, "gh_issue_edit_labels") as mock_edit,
    ):
        res = process_issue.process_approved_issues(
            data_file=mini_repo / "data.yml",
            pr_body_path=tmp_path / "pr_body.txt",
            processed_issues_path=tmp_path / "processed.json",
            base_dir=mini_repo,
        )
        assert res["processed_issues"] == []
        mock_comment.assert_called_once()
        assert "validation error" in mock_comment.call_args[0][1].lower()
        mock_edit.assert_called_once_with(105, remove_labels=["approved"])

    assert (mini_repo / "data.yml").read_text(encoding="utf-8") == before_text


def test_write_validated_data_yml_preserves_zero_space_indent(tmp_path: Path):
    """Production data.yml uses 0-space sequence indent under `records:`."""
    data_path = tmp_path / "data.yml"
    initial = (
        "project_info:\n"
        "  title: Demo\n"
        "records:\n"
        "- id: first-1\n"
        "  title: First\n"
    )
    data_path.write_text(initial, encoding="utf-8")
    process_issue._write_validated_data_yml(
        data_path,
        initial,
        1,
        [{"id": "second-2", "title": "Second", "language": "EN"}],
    )
    parsed = YAML(typ="safe").load(data_path.read_text(encoding="utf-8"))
    assert [r["id"] for r in parsed["records"]] == ["first-1", "second-2"]
    assert parsed["records"][1]["language"] == "EN"
