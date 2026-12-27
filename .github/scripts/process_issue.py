"""Process approved submission issues into `data.yml` and finalize issues post-PR.

Two-phase execution eliminates the PR overwrite race:
1. Default mode: queries open issues with `approved` AND (`new-submission` OR
   `pending-content-review`), validates URLs & tags against `data.yml`, appends
   validated records after full-file YAML parse verification, and writes the PR
   body + processed issue list into `$RUNNER_TEMP` (never repo root).
2. `--finalize-issues <json_path>`: runs ONLY after `create-pull-request`
   succeeds, posting the PR-created comment and removing `approved` /
   `pending-content-review` labels from finalized issues.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import tempfile
from datetime import datetime, timezone
from io import StringIO
from pathlib import Path
from typing import Any

from ruamel.yaml import YAML

from gh_utils import (
    gh_issue_close,
    gh_issue_comment,
    gh_issue_edit_labels,
    gh_issue_list,
    validate_issue_number,
)
from intake_check import check_for_duplicates
from issue_parser import parse_issue_body, strip_control_and_bidi
from url_utils import clean_tracking_params, normalize_url, validate_public_url

RECORD_ID_RE = re.compile(r"^[a-z0-9-]+$")
ELIGIBLE_SUBMISSION_LABELS = frozenset({"new-submission", "pending-content-review"})


def _extract_label_names(issue: dict[str, Any]) -> list[str]:
    labels = issue.get("labels", [])
    if not isinstance(labels, list):
        return []
    names: list[str] = []
    for item in labels:
        if isinstance(item, dict) and item.get("name"):
            names.append(str(item["name"]))
        elif isinstance(item, str) and item:
            names.append(item)
    return names


def fetch_approved_issues() -> list[dict[str, Any]]:
    """Fetch open issues carrying `approved` AND (`new-submission` OR `pending-content-review`)."""
    print("Fetching approved issues...")
    issues = gh_issue_list(
        state="open",
        labels=["approved"],
        json_fields=("number", "title", "body", "labels"),
        limit=100,
    )
    eligible = [
        issue
        for issue in issues
        if ELIGIBLE_SUBMISSION_LABELS.intersection(
            lbl.lower() for lbl in _extract_label_names(issue)
        )
    ]
    eligible.sort(key=lambda item: int(item["number"]))
    return eligible


def append_to_env_file(env_var_name: str, key: str, value: str) -> None:
    """Append a `KEY=VALUE` pair to the file named by `env_var_name` (e.g. `GITHUB_ENV`)."""
    path = os.environ.get(env_var_name)
    if path:
        with open(path, "a", encoding="utf-8") as f:
            f.write(f"{key}={value}\n")


def _load_data_yml(data_file: Path) -> tuple[str, dict[str, Any]]:
    raw_text = data_file.read_text(encoding="utf-8")
    data = YAML(typ="safe").load(raw_text)
    if not isinstance(data, dict) or not isinstance(data.get("records"), list):
        raise ValueError(f"Invalid data.yml structure in {data_file}")
    return raw_text, data


def _validate_record_against_schema(
    record: dict[str, Any],
    allowed_tags: dict[str, list[str]],
    existing_ids: set[str],
) -> list[str]:
    errors: list[str] = []

    rid = str(record.get("id", ""))
    if not RECORD_ID_RE.fullmatch(rid):
        errors.append(f"Generated record ID '{rid}' is invalid")
    elif rid in existing_ids:
        errors.append(f"Generated record ID '{rid}' already exists in data.yml")

    if not str(record.get("title", "")).strip():
        errors.append("Title is required")

    orig = record.get("original_link")
    if not isinstance(orig, str) or not orig.strip():
        errors.append("No Original URL provided")
    else:
        ok, msg = validate_public_url(orig)
        if not ok:
            errors.append(f"original_link invalid: {msg}")

    author_link = record.get("author_link")
    if author_link is not None and str(author_link).strip():
        ok, msg = validate_public_url(str(author_link))
        if not ok:
            errors.append(f"author_link invalid: {msg}")

    for idx, btn in enumerate(record.get("extra_buttons") or [], start=1):
        btn_link = btn.get("link", "")
        ok, msg = validate_public_url(str(btn_link))
        if not ok:
            errors.append(f"extra_button_{idx}_link invalid: {msg}")

    for scalar_field in ("difficulty", "cost", "language"):
        val = record.get(scalar_field)
        if val is not None:
            allowed = set(allowed_tags.get(scalar_field, []))
            if allowed and val not in allowed:
                errors.append(f"Invalid {scalar_field} value '{val}'")

    tags = record.get("tags", {})
    for tag_field in ("machine_type", "machine_tool_type", "record_type", "official_flag"):
        vals = tags.get(tag_field)
        if vals is not None:
            allowed = set(allowed_tags.get(tag_field, []))
            if allowed:
                bad = [v for v in vals if v not in allowed]
                if bad:
                    errors.append(f"Invalid {tag_field} tag(s): {', '.join(bad)}")

    return errors


def build_pr_body(new_issue_numbers: list[int], existing_pr_body: str = "") -> str:
    """Build deterministic PR body preserving any prior `Closes #N` entries."""
    existing_nums = {
        int(m) for m in re.findall(r"Closes\s+#(\d+)", existing_pr_body, re.IGNORECASE)
    }
    all_nums = sorted(existing_nums.union(new_issue_numbers))
    closes_lines = "\n".join(f"Closes #{n}" for n in all_nums)
    return (
        "This PR automatically accumulates approved records to avoid merge conflicts.\n"
        "When you merge this, all pending records will be added to `data.yml`.\n\n"
        f"Latest additions:\n\n{closes_lines}\n"
    )


def _detect_records_indent(existing_text: str) -> str:
    """Detect the leading indentation used by `- id:` entries under `records:`."""
    matches = re.findall(r"(?m)^([ \t]*)-\s+id:", existing_text)
    return matches[-1] if matches else ""


def _write_validated_data_yml(
    data_file: Path,
    existing_text: str,
    existing_count: int,
    new_records: list[dict[str, Any]],
) -> None:
    yaml_rt = YAML()
    yaml_rt.preserve_quotes = True
    yaml_rt.explicit_start = False

    buf = StringIO()
    yaml_rt.dump(new_records, buf)
    yaml_string = buf.getvalue()

    indent = _detect_records_indent(existing_text)
    if indent:
        yaml_string = "\n".join(
            f"{indent}{line}" if line else line for line in yaml_string.splitlines()
        ) + "\n"

    separator = "\n" if existing_text and not existing_text.endswith("\n") else ""
    candidate_text = f"{existing_text}{separator}{yaml_string}"

    # Verify the full resulting YAML parses cleanly before touching disk.
    parsed_full = YAML(typ="safe").load(candidate_text)
    if not isinstance(parsed_full, dict) or not isinstance(parsed_full.get("records"), list):
        raise ValueError("Refusing to write data.yml: post-append YAML structure invalid")
    if len(parsed_full["records"]) != existing_count + len(new_records):
        raise ValueError(
            f"Refusing to write data.yml: expected {existing_count + len(new_records)} records, "
            f"parsed {len(parsed_full['records'])}"
        )

    tmp_fd, tmp_path = tempfile.mkstemp(dir=str(data_file.parent), prefix=".data_yml_", suffix=".tmp")
    try:
        with os.fdopen(tmp_fd, "w", encoding="utf-8") as tmp_f:
            tmp_f.write(candidate_text)
        os.replace(tmp_path, data_file)
    except Exception:
        if os.path.exists(tmp_path):
            os.unlink(tmp_path)
        raise


def process_approved_issues(
    *,
    data_file: Path | str = "data.yml",
    pr_body_path: Path | str | None = None,
    processed_issues_path: Path | str | None = None,
    existing_pr_body: str = "",
    base_dir: Path | str | None = None,
) -> dict[str, Any]:
    """Process open approved issues into `data.yml` without mutating PR-bound issue labels."""
    data_path = Path(data_file)
    runner_temp = os.environ.get("RUNNER_TEMP", tempfile.gettempdir())
    resolved_pr_body = Path(
        pr_body_path
        if pr_body_path is not None
        else os.environ.get("PR_BODY_PATH", os.path.join(runner_temp, "pr_body.txt"))
    )
    resolved_processed_json = Path(
        processed_issues_path
        if processed_issues_path is not None
        else os.environ.get(
            "PROCESSED_ISSUES_PATH", os.path.join(runner_temp, "processed_issues.json")
        )
    )

    issues = fetch_approved_issues()
    if not issues:
        print("No approved issues found to process.")
        append_to_env_file("GITHUB_ENV", "ISSUES_PROCESSED", "false")
        return {"processed_issues": [], "pr_body_path": str(resolved_pr_body)}

    existing_text, data = _load_data_yml(data_path)
    existing_records: list[dict[str, Any]] = data.get("records", [])
    existing_ids = {str(r.get("id", "")) for r in existing_records if isinstance(r, dict)}
    allowed_tags: dict[str, list[str]] = data.get("allowed_tags") or {}

    new_records: list[dict[str, Any]] = []
    processed_issues: list[dict[str, Any]] = []
    processed_urls: set[str] = set()
    today_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")

    for issue in issues:
        issue_number = int(validate_issue_number(issue["number"]))
        label_names = _extract_label_names(issue)
        raw_title = str(issue.get("title") or f"Resource from Issue #{issue_number}")
        issue_body = str(issue.get("body") or "")

        print(f"\n--- Processing Issue #{issue_number}: {raw_title} ---")

        if raw_title.startswith("[Resource]:"):
            raw_title = raw_title.replace("[Resource]:", "", 1).strip()
        issue_title = strip_control_and_bidi(raw_title, allow_newlines=False).strip()

        parsed = parse_issue_body(issue_body, base_dir=base_dir)
        if not issue_title and parsed.get("title"):
            issue_title = str(parsed["title"]).strip()

        id_slug = re.sub(r"[^a-z0-9]+", "-", issue_title.lower()).strip("-") or "resource"
        final_id = f"{id_slug}-{issue_number}"

        original_link = parsed.get("original_link")
        if isinstance(original_link, str) and original_link.strip():
            original_link = clean_tracking_params(original_link.strip())

        author_link = parsed.get("author_link")
        if isinstance(author_link, str) and author_link.strip():
            author_link = clean_tracking_params(author_link.strip())

        new_record: dict[str, Any] = {
            "id": final_id,
            "title": issue_title,
            "description": parsed.get("description", ""),
            "author_name": parsed.get("author_name"),
            "author_link": author_link,
            "original_link": original_link,
            "date_added": today_str,
        }

        if parsed.get("difficulty"):
            new_record["difficulty"] = parsed["difficulty"]
        if parsed.get("cost"):
            new_record["cost"] = parsed["cost"]
        if parsed.get("language"):
            new_record["language"] = parsed["language"]

        tags: dict[str, list[str]] = {}
        if parsed.get("machine_type"):
            tags["machine_type"] = parsed["machine_type"]
        if parsed.get("machine_tool"):
            tags["machine_tool_type"] = parsed["machine_tool"]
        if parsed.get("record_type"):
            tags["record_type"] = parsed["record_type"]
        if parsed.get("official_flag"):
            tags["official_flag"] = parsed["official_flag"]
        else:
            tags["official_flag"] = ["UNOFFICIAL"]
        if parsed.get("free_tags"):
            tags["free_tags"] = parsed["free_tags"]
        new_record["tags"] = tags

        if parsed.get("extra_buttons"):
            cleaned_btns = []
            for btn in parsed["extra_buttons"]:
                cleaned_btns.append(
                    {
                        "label": btn["label"],
                        "link": clean_tracking_params(btn["link"]),
                    }
                )
            new_record["extra_buttons"] = cleaned_btns

        validation_errors = _validate_record_against_schema(
            new_record, allowed_tags, existing_ids
        )
        if validation_errors:
            err_msg = "; ".join(validation_errors)
            print(f"Validation failed for issue #{issue_number}: {err_msg}")
            gh_issue_comment(
                issue_number,
                f"Failed to process submission due to validation error(s): {err_msg}",
            )
            gh_issue_edit_labels(issue_number, remove_labels=["approved"])
            continue

        if not isinstance(original_link, str):
            continue
        is_duplicate, _ = check_for_duplicates(original_link, data_file=data_path)
        norm_link = normalize_url(original_link)

        if is_duplicate or (norm_link and norm_link in processed_urls):
            print(f"Duplicate found for {original_link}.")
            gh_issue_comment(
                issue_number,
                "This resource has already been submitted and exists in the database. "
                "Closing as duplicate.",
            )
            remove_lbls = [
                lbl for lbl in ("pending-content-review", "approved") if lbl in label_names
            ]
            gh_issue_edit_labels(
                issue_number, add_labels=["duplicate"], remove_labels=remove_lbls
            )
            gh_issue_close(issue_number)
            continue

        if norm_link:
            processed_urls.add(norm_link)
        existing_ids.add(final_id)
        new_records.append(new_record)
        processed_issues.append({"number": issue_number, "labels": label_names})

    if new_records:
        _write_validated_data_yml(data_path, existing_text, len(existing_records), new_records)

        resolved_pr_body.parent.mkdir(parents=True, exist_ok=True)
        pr_body_text = build_pr_body(
            [item["number"] for item in processed_issues],
            existing_pr_body=existing_pr_body,
        )
        resolved_pr_body.write_text(pr_body_text, encoding="utf-8")

        resolved_processed_json.parent.mkdir(parents=True, exist_ok=True)
        resolved_processed_json.write_text(
            json.dumps({"processed_issues": processed_issues}, indent=2) + "\n",
            encoding="utf-8",
        )

        print(f"Successfully appended {len(new_records)} approved issue(s) to {data_path}.")
        append_to_env_file("GITHUB_ENV", "ISSUES_PROCESSED", "true")
    else:
        print("No valid, unique issues were processed.")
        append_to_env_file("GITHUB_ENV", "ISSUES_PROCESSED", "false")

    return {
        "processed_issues": processed_issues,
        "pr_body_path": str(resolved_pr_body),
        "processed_issues_path": str(resolved_processed_json),
    }


def finalize_issues(json_path: Path | str) -> list[int]:
    """Post PR-created comments and remove approval labels AFTER PR creation succeeds."""
    payload = json.loads(Path(json_path).read_text(encoding="utf-8"))
    entries = payload.get("processed_issues", [])
    if not isinstance(entries, list):
        raise ValueError(f"Expected 'processed_issues' list in {json_path}")

    finalized: list[int] = []
    for entry in entries:
        if isinstance(entry, dict):
            issue_num = int(validate_issue_number(entry["number"]))
            labels = set(entry.get("labels") or [])
        else:
            issue_num = int(validate_issue_number(entry))
            labels = {"approved", "pending-content-review"}

        gh_issue_comment(
            issue_num,
            "Thanks for your submission! A Pull Request has been automatically created "
            "to add your resource into the database.",
        )
        remove_lbls = [lbl for lbl in ("pending-content-review", "approved") if lbl in labels]
        if not remove_lbls:
            remove_lbls = ["approved"]
        gh_issue_edit_labels(issue_num, remove_labels=remove_lbls)
        finalized.append(issue_num)
        print(f"Finalized issue #{issue_num}")

    return finalized


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Process approved Awesome Snapmaker submissions.")
    parser.add_argument(
        "--finalize-issues",
        metavar="JSON_PATH",
        help="Finalize issues listed in JSON_PATH after create-pull-request succeeds.",
    )
    args = parser.parse_args(argv)

    if args.finalize_issues:
        finalize_issues(args.finalize_issues)
        return

    process_approved_issues(
        existing_pr_body=os.environ.get("EXISTING_PR_BODY", ""),
    )


if __name__ == "__main__":
    main()
