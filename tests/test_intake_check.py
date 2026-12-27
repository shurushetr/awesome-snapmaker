"""Unit, regression, and security tests for `.github/scripts/intake_check.py`."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

import pytest

import intake_check
import issue_parser


def test_detects_non_english_submission_without_new_submission_label(mini_repo: Path):
    issue_parser.reset_reverse_maps()
    german_body = (
        "### Inhaltslink (Original-URL)\nhttps://example.com/new-de-mod\n\n"
        "### Autorenlink\nhttps://github.com/de-maker\n"
    )
    assert intake_check.is_submission_issue(german_body, "lang:de", base_dir=mini_repo) is True
    assert intake_check.is_submission_issue("Plain question", "", base_dir=mini_repo) is False


def test_unique_submission_auto_adds_both_new_submission_and_pending_review(mini_repo: Path, monkeypatch):
    """Regression for #95-#98: blank-issue submissions must receive BOTH labels."""
    issue_parser.reset_reverse_maps()
    monkeypatch.setenv("ISSUE_NUMBER", "95")
    monkeypatch.setenv(
        "ISSUE_BODY",
        "### Content Link (Original URL)\nhttps://example.com/fresh-resource\n\n"
        "### Author Link\nhttps://github.com/author\n",
    )
    monkeypatch.setenv("ISSUE_LABELS", "")

    with (
        patch.object(intake_check, "default_base_dir", return_value=mini_repo),
        patch.object(intake_check, "gh_issue_list", return_value=[]),
        patch.object(intake_check, "gh_issue_comment") as mock_comment,
        patch.object(intake_check, "gh_issue_edit_labels") as mock_edit,
        patch.object(intake_check, "gh_issue_close") as mock_close,
    ):
        intake_check.main()
        mock_comment.assert_called_once()
        mock_edit.assert_called_once_with(
            "95", add_labels=["new-submission", "pending-content-review"]
        )
        mock_close.assert_not_called()


def test_bilingual_duplicate_comment_formats_both_halves_with_placeholder(mini_repo: Path):
    msg = intake_check.get_translation(
        "bot_duplicate",
        lang="de",
        link="existing-mod-1",
        is_record_id=True,
        locales_dir=mini_repo / "locales",
    )
    assert "---" in msg
    en_part, de_part = msg.split("---")
    assert "https://awesome-sm-list.xyz/#existing-mod-1" in en_part
    assert "https://awesome-sm-list.xyz/#existing-mod-1" in de_part


def test_bilingual_duplicate_comment_legacy_fallback_without_placeholder(tmp_path: Path):
    loc_dir = tmp_path / "locales"
    loc_dir.mkdir()
    (loc_dir / "en.yml").write_text(
        'bot_duplicate: "Exists at https://awesome-sm-list.xyz/#"\n', encoding="utf-8"
    )
    (loc_dir / "de.yml").write_text(
        'bot_duplicate: "Vorhanden bei https://awesome-sm-list.xyz/#"\n', encoding="utf-8"
    )
    msg = intake_check.get_translation(
        "bot_duplicate",
        lang="de",
        link="existing-mod-1",
        is_record_id=True,
        locales_dir=loc_dir,
    )
    en_part, de_part = msg.split("---")
    assert "https://awesome-sm-list.xyz/#existing-mod-1" in en_part
    assert "https://awesome-sm-list.xyz/#existing-mod-1" in de_part


@pytest.mark.parametrize(
    "body_snippet",
    [
        "### Content Link (Original URL)\nhttps://example.com/tool.exe/\n",
        "### Content Link (Original URL)\nhttps://example.com/safe\n\n### Author Link\nhttps://example.com/setup.msi?dl=1\n",
        (
            "### Content Link (Original URL)\nhttps://example.com/safe\n\n"
            "### (Optional) Extra Button 1 - Label\nDownload\n\n"
            "### (Optional) Extra Button 1 - Link\nhttps://example.com/script.ps1\n"
        ),
    ],
)
def test_intake_rejects_executable_in_any_url_field(mini_repo: Path, monkeypatch, body_snippet):
    issue_parser.reset_reverse_maps()
    monkeypatch.setenv("ISSUE_NUMBER", "101")
    monkeypatch.setenv("ISSUE_BODY", body_snippet)
    monkeypatch.setenv("ISSUE_LABELS", "new-submission,lang:de")

    with (
        patch.object(intake_check, "default_base_dir", return_value=mini_repo),
        patch.object(intake_check, "gh_issue_comment") as mock_comment,
        patch.object(intake_check, "gh_issue_edit_labels") as mock_edit,
        patch.object(intake_check, "gh_issue_close") as mock_close,
    ):
        intake_check.main()
        mock_comment.assert_called_once()
        mock_edit.assert_called_once_with("101", add_labels=["rejected"])
        mock_close.assert_called_once_with("101")


@pytest.mark.parametrize(
    "bad_url",
    [
        "javascript:alert(1)",
        "https://127.0.0.1/ssrf",
        "https://user:pass@example.com/mod",
    ],
)
def test_intake_rejects_invalid_scheme_or_ssrf_url(mini_repo: Path, monkeypatch, bad_url):
    issue_parser.reset_reverse_maps()
    monkeypatch.setenv("ISSUE_NUMBER", "102")
    monkeypatch.setenv(
        "ISSUE_BODY",
        f"### Content Link (Original URL)\nhttps://example.com/ok\n\n### Author Link\n{bad_url}\n",
    )
    monkeypatch.setenv("ISSUE_LABELS", "new-submission")

    with (
        patch.object(intake_check, "default_base_dir", return_value=mini_repo),
        patch.object(intake_check, "gh_issue_comment") as mock_comment,
        patch.object(intake_check, "gh_issue_edit_labels") as mock_edit,
        patch.object(intake_check, "gh_issue_close") as mock_close,
    ):
        intake_check.main()
        mock_comment.assert_called_once()
        mock_edit.assert_called_once_with("102", add_labels=["rejected"])
        mock_close.assert_called_once_with("102")


def test_intake_fails_closed_on_corrupt_data_yml(mini_repo: Path):
    bad_file = mini_repo / "bad_data.yml"
    bad_file.write_text("records: [unclosed", encoding="utf-8")
    with pytest.raises(Exception):
        intake_check.check_for_duplicates("https://example.com/x", data_file=bad_file)


def test_intake_blocks_lang_label_path_traversal(mini_repo: Path):
    msg = intake_check.get_translation(
        "bot_unique",
        lang="../../data",
        locales_dir=mini_repo / "locales",
    )
    assert msg == "Thanks for submitting!"
