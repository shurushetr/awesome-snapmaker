"""Unit and security regression tests for `.github/scripts/issue_parser.py`."""

from __future__ import annotations

from pathlib import Path

import pytest

import issue_parser

REPO_ROOT = Path(__file__).resolve().parent.parent


def test_extra_button_1_link_parsed_for_all_13_repo_locales():
    """Regression: REVERSE_LABEL_MAP must index `issue_extra_btn1_link` across all locales."""
    from ruamel.yaml import YAML

    issue_parser.reset_reverse_maps()
    locales_dir = REPO_ROOT / "locales"
    yaml = YAML(typ="safe")

    checked = 0
    for loc_file in sorted(locales_dir.glob("*.yml")):
        dic = yaml.load(loc_file.read_text(encoding="utf-8"))
        body = (
            f"### {dic['issue_description_label']}\nGreat mod.\n\n"
            f"### {dic['issue_original_link_label']}\nhttps://example.com/mod\n\n"
            f"### {dic['issue_extra_btn1_label']}\nDownload STL\n\n"
            f"### {dic['issue_extra_btn1_link']}\nhttps://example.com/mod.stl\n"
        )
        parsed = issue_parser.parse_issue_body(body, base_dir=REPO_ROOT)
        assert parsed.get("extra_buttons") == [
            {"label": "Download STL", "link": "https://example.com/mod.stl"}
        ], f"Failed extra_buttons on {loc_file.name}: {parsed}"
        assert issue_parser.has_submission_headers(body, base_dir=REPO_ROOT) is True
        checked += 1

    assert checked == 13


def test_parse_source_web_issue_headings(mini_repo: Path):
    issue_parser.reset_reverse_maps()
    web_body = """### Resource Title
Web Submitted Mod

### Resource Description
A helpful guide for calibrating dual extruders.

### Content Link (Original URL)
https://example.com/dual-extruder

### Author Name
Jane Maker

### Author Link
https://github.com/janemaker

### Machine Model
- [x] J1/J1s
- [ ] RAY

### Machine Tool Type
- [x] FDM

### Category
- [x] MODS

### Resource Language
DE

### Difficulty Level
BEGINNER

### Cost / License
FREE

### Is Official Snapmaker Resource?
No

### Additional Free Tags
calibration, dual-extruder

### (Optional) Extra Button 1 - Label
PDF Guide

### (Optional) Extra Button 1 - Link
https://example.com/guide.pdf
"""
    assert issue_parser.has_submission_headers(web_body, base_dir=mini_repo) is True
    parsed = issue_parser.parse_issue_body(web_body, base_dir=mini_repo)
    assert parsed["title"] == "Web Submitted Mod"
    assert parsed["original_link"] == "https://example.com/dual-extruder"
    assert parsed["machine_type"] == ["J1/J1s"]
    assert parsed["machine_tool"] == ["FDM"]
    assert parsed["record_type"] == ["MODS"]
    assert parsed["language"] == "DE"
    assert parsed["difficulty"] == "BEGINNER"
    assert parsed["cost"] == "FREE"
    assert parsed["official_flag"] == ["UNOFFICIAL"]
    assert parsed["free_tags"] == ["calibration", "dual-extruder"]
    assert parsed["extra_buttons"] == [{"label": "PDF Guide", "link": "https://example.com/guide.pdf"}]


def test_strip_control_and_bidi_chars(mini_repo: Path):
    issue_parser.reset_reverse_maps()
    body = (
        "### Resource Description\nHello \u202eWorld\u2066\x00!\n\n"
        "### Author Name\nAlice\u200f\x07\nBob\n\n"
        "### Content Link (Original URL)\nhttps://example.com/clean\u202e\n"
    )
    parsed = issue_parser.parse_issue_body(body, base_dir=mini_repo)
    assert "\u202e" not in parsed["description"]
    assert "\x00" not in parsed["description"]
    assert parsed["author_name"] == "Alice Bob"
    assert parsed["original_link"] == "https://example.com/clean"


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("en", "en"),
        ("ZH-CN", "zh-cn"),
        ("en-pirate", "en-pirate"),
        ("../data", "en"),
        ("en/../../etc/passwd", "en"),
        ("english", "en"),
        ("zh_cn", "en"),
        ("", "en"),
        (None, "en"),
    ],
)
def test_sanitize_lang_code_enforces_allow_list(raw, expected):
    assert issue_parser.sanitize_lang_code(raw) == expected


def test_resolve_locale_path_blocks_traversal(mini_repo: Path):
    locales_dir = mini_repo / "locales"
    assert issue_parser.resolve_locale_path(locales_dir, "de") == (locales_dir / "de.yml").resolve()
    assert issue_parser.resolve_locale_path(locales_dir, "../data") is None
    assert issue_parser.resolve_locale_path(locales_dir, "zz") is None


def test_has_submission_headers_ignores_plain_bugs_and_modify_requests(mini_repo: Path):
    issue_parser.reset_reverse_maps()
    assert issue_parser.has_submission_headers("Just a bug report with no form.", base_dir=mini_repo) is False
    assert issue_parser.has_submission_headers("### Steps to reproduce\n1. Click", base_dir=mini_repo) is False
