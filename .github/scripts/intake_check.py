"""Automated intake triage for newly opened community submission issues.

Detects valid submissions across all 13 localized issue templates, blank-issue
template pastes, and `source:web` relay issues. Validates all submitted URLs
against executable extensions and public-URL rules, checks duplicates against
`data.yml` and open issues, and applies both `new-submission` and
`pending-content-review` labels on valid unique submissions.

Fails closed (non-zero exit) on YAML/parse or GitHub CLI failures.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

from ruamel.yaml import YAML

from gh_utils import (
    gh_issue_close,
    gh_issue_comment,
    gh_issue_edit_labels,
    gh_issue_list,
    validate_issue_number,
)
from issue_parser import (
    default_base_dir,
    has_submission_headers,
    parse_issue_body,
    resolve_locale_path,
    sanitize_lang_code,
)
from url_utils import is_executable_url, normalize_url, validate_public_url

SITE_BASE_URL = "https://awesome-sm-list.xyz"


def check_for_executable(url: str) -> bool:
    """Return True if the URL points directly to an executable or installer file."""
    return is_executable_url(url)


def check_for_duplicates(
    new_url: str, data_file: str | Path = "data.yml"
) -> tuple[bool, str | None]:
    """Check if normalized `new_url` already exists in `data.yml`.

    Fails closed by raising on missing or malformed YAML.
    """
    if not new_url:
        return False, None

    norm_new = normalize_url(new_url)
    if not norm_new:
        return False, None

    with open(data_file, encoding="utf-8") as f:
        data = YAML(typ="safe").load(f)
    if not isinstance(data, dict):
        raise ValueError(f"Invalid YAML root structure in {data_file}")

    records = data.get("records", [])
    if not isinstance(records, list):
        raise ValueError(f"Expected 'records' list in {data_file}")

    for record in records:
        if not isinstance(record, dict):
            continue
        existing_url = record.get("original_link", "")
        if not existing_url:
            continue
        if normalize_url(str(existing_url)) == norm_new:
            return True, str(record.get("id", ""))

    return False, None


def check_for_duplicate_issues(
    new_url: str,
    *,
    current_issue: str | int | None = None,
    base_dir: str | Path | None = None,
) -> tuple[bool, str | None]:
    """Check if an open issue already submits the same normalized URL.

    Fails closed by propagating `gh` CLI or JSON parse errors.
    """
    if not new_url:
        return False, None

    norm_new = normalize_url(new_url)
    if not norm_new:
        return False, None

    issues = gh_issue_list(state="open", json_fields=("number", "body"), limit=100)
    current_str = str(current_issue).strip() if current_issue is not None else os.environ.get(
        "ISSUE_NUMBER", ""
    ).strip()

    for issue in issues:
        issue_no = str(issue.get("number", "")).strip()
        if current_str and issue_no == current_str:
            continue
        parsed_issue = parse_issue_body(str(issue.get("body") or ""), base_dir=base_dir)
        issue_url = parsed_issue.get("original_link")
        if issue_url and normalize_url(str(issue_url)) == norm_new:
            return True, f"issue #{issue_no}"

    return False, None


def extract_lang_from_labels(labels_raw: str) -> str:
    """Extract and validate `lang:<code>` from a comma-separated label string."""
    for label in labels_raw.split(","):
        cleaned = label.strip()
        if cleaned.lower().startswith("lang:"):
            candidate = cleaned.split(":", 1)[1]
            return sanitize_lang_code(candidate, default="en")
    return "en"


def _format_link_template(template: str, link_value: str, *, is_record_id: bool) -> str:
    if not link_value:
        return template

    if "{link}" in template:
        if "#{link}" in template:
            replacement = link_value
        elif is_record_id and not link_value.startswith(("http://", "https://")):
            replacement = f"{SITE_BASE_URL}/#{link_value}"
        else:
            replacement = link_value
        return template.replace("{link}", replacement)

    # Fallback for legacy locale templates without a `{link}` placeholder.
    if is_record_id and template.rstrip().endswith("#"):
        return f"{template.rstrip()}{link_value}"
    if is_record_id and not link_value.startswith(("http://", "https://")):
        return f"{template}{SITE_BASE_URL}/#{link_value}"
    return f"{template}{link_value}"


def get_translation(
    key: str,
    default_en: str = "",
    *,
    lang: str | None = None,
    link: str = "",
    is_record_id: bool = False,
    locales_dir: str | Path | None = None,
) -> str:
    """Load English and optional localized bot comment, formatting `{link}` in BOTH halves."""
    resolved_lang = (
        sanitize_lang_code(lang, default="en")
        if lang is not None
        else extract_lang_from_labels(os.environ.get("ISSUE_LABELS", ""))
    )

    loc_root = Path(locales_dir) if locales_dir else default_base_dir() / "locales"
    en_path = resolve_locale_path(loc_root, "en")
    if en_path is None:
        raise FileNotFoundError(f"Base English locale file not found in {loc_root}")

    yaml = YAML(typ="safe")
    with open(en_path, encoding="utf-8") as f:
        en_data = yaml.load(f)
    if not isinstance(en_data, dict):
        raise ValueError(f"Invalid YAML mapping in {en_path}")

    en_template = str(en_data.get(key, default_en))
    en_rendered = _format_link_template(en_template, link, is_record_id=is_record_id)

    if resolved_lang == "en":
        return en_rendered

    lang_path = resolve_locale_path(loc_root, resolved_lang)
    if lang_path is None:
        return en_rendered

    with open(lang_path, encoding="utf-8") as f:
        lang_data = yaml.load(f)
    if not isinstance(lang_data, dict):
        raise ValueError(f"Invalid YAML mapping in {lang_path}")

    lang_template = str(lang_data.get(key, en_template))
    if lang_template == en_template:
        return en_rendered

    lang_rendered = _format_link_template(lang_template, link, is_record_id=is_record_id)
    return f"{en_rendered}\n\n---\n\n{lang_rendered}"


def collect_submitted_urls(parsed: dict) -> list[tuple[str, str]]:
    """Collect all non-empty URL fields from a parsed submission."""
    urls: list[tuple[str, str]] = []
    for field in ("original_link", "author_link"):
        val = parsed.get(field)
        if isinstance(val, str) and val.strip():
            urls.append((field, val.strip()))
    for idx, btn in enumerate(parsed.get("extra_buttons") or [], start=1):
        if isinstance(btn, dict):
            link = btn.get("link")
            if isinstance(link, str) and link.strip():
                urls.append((f"extra_button_{idx}_link", link.strip()))
    return urls


def process_action(
    issue_num: str | int,
    action_type: str,
    link: str = "",
    *,
    reason: str = "",
    lang: str | None = None,
    locales_dir: str | Path | None = None,
) -> None:
    """Execute the GitHub issue comment/label/close action for triage outcome."""
    valid_num = validate_issue_number(issue_num)

    if action_type == "DUPLICATE":
        body = get_translation(
            "bot_duplicate",
            "Duplicate found! See here: {link}",
            lang=lang,
            link=link,
            is_record_id=True,
            locales_dir=locales_dir,
        )
        gh_issue_comment(valid_num, body)
        gh_issue_edit_labels(valid_num, add_labels=["duplicate"])
        gh_issue_close(valid_num)

    elif action_type == "DUPLICATE_ISSUE":
        body = get_translation(
            "bot_duplicate_issue",
            "Duplicate pending issue found: {link}",
            lang=lang,
            link=link,
            is_record_id=False,
            locales_dir=locales_dir,
        )
        gh_issue_comment(valid_num, body)
        gh_issue_edit_labels(valid_num, add_labels=["duplicate"])
        gh_issue_close(valid_num)

    elif action_type == "REJECT_EXECUTABLE":
        body = get_translation(
            "bot_rejected",
            "Executable links are not accepted. Please link to the project homepage or repository.",
            lang=lang,
            locales_dir=locales_dir,
        )
        gh_issue_comment(valid_num, body)
        gh_issue_edit_labels(valid_num, add_labels=["rejected"])
        gh_issue_close(valid_num)

    elif action_type == "REJECT_INVALID_URL":
        detail = f"\n\nDetails: {reason}" if reason else ""
        body = (
            "Thanks for submitting! However, one or more submitted URLs failed safety "
            "validation. Only public `https://` or `http://` URLs (without embedded "
            f"credentials, IP addresses, local domains, or executable downloads) are accepted.{detail}"
        )
        gh_issue_comment(valid_num, body)
        gh_issue_edit_labels(valid_num, add_labels=["rejected"])
        gh_issue_close(valid_num)

    elif action_type == "UNIQUE":
        body = get_translation(
            "bot_unique",
            "Thanks for submitting! A maintainer will review your submission shortly.",
            lang=lang,
            locales_dir=locales_dir,
        )
        gh_issue_comment(valid_num, body)
        gh_issue_edit_labels(
            valid_num,
            add_labels=["new-submission", "pending-content-review"],
        )

    else:
        raise ValueError(f"Unknown intake action: {action_type!r}")


def is_submission_issue(issue_body: str, labels_raw: str, base_dir: str | Path | None = None) -> bool:
    """Return True if an issue carries `new-submission` or localized submission headings."""
    label_set = {lbl.strip().lower() for lbl in labels_raw.split(",") if lbl.strip()}
    if "new-submission" in label_set:
        return True
    return has_submission_headers(issue_body, base_dir=base_dir)


def main() -> None:
    issue_num = os.environ.get("ISSUE_NUMBER", "").strip()
    if not issue_num:
        print("Error: ISSUE_NUMBER environment variable is required.", file=sys.stderr)
        sys.exit(1)

    validate_issue_number(issue_num)
    issue_body = os.environ.get("ISSUE_BODY", "")
    labels_raw = os.environ.get("ISSUE_LABELS", "")
    base_dir = default_base_dir()
    data_file = base_dir / "data.yml"
    locales_dir = base_dir / "locales"

    if not is_submission_issue(issue_body, labels_raw, base_dir=base_dir):
        print(f"Issue #{issue_num} is not a resource submission; skipping intake check.")
        return

    parsed_submitted = parse_issue_body(issue_body, base_dir=base_dir)
    urls_to_check = collect_submitted_urls(parsed_submitted)

    # Check executable extensions across all URL fields first so executable rejections
    # receive the localized executable policy comment.
    for field_name, url_val in urls_to_check:
        if is_executable_url(url_val):
            print(f"Rejecting issue #{issue_num}: executable URL in {field_name}")
            process_action(issue_num, "REJECT_EXECUTABLE", locales_dir=locales_dir)
            return

    for field_name, url_val in urls_to_check:
        valid, err = validate_public_url(url_val)
        if not valid:
            print(f"Rejecting issue #{issue_num}: invalid URL in {field_name}: {err}")
            process_action(
                issue_num,
                "REJECT_INVALID_URL",
                reason=f"{field_name}: {err}",
                locales_dir=locales_dir,
            )
            return

    submitted_url = parsed_submitted.get("original_link")
    if not submitted_url:
        process_action(issue_num, "UNIQUE", locales_dir=locales_dir)
        return

    is_duplicate, existing_id = check_for_duplicates(submitted_url, data_file=data_file)
    if is_duplicate:
        process_action(
            issue_num, "DUPLICATE", existing_id or "", locales_dir=locales_dir
        )
        return

    is_dup_issue, issue_ref = check_for_duplicate_issues(
        submitted_url, current_issue=issue_num, base_dir=base_dir
    )
    if is_dup_issue:
        process_action(
            issue_num, "DUPLICATE_ISSUE", issue_ref or "", locales_dir=locales_dir
        )
        return

    process_action(issue_num, "UNIQUE", locales_dir=locales_dir)


if __name__ == "__main__":
    main()
